# SPDX-License-Identifier: GPL-3.0-only
"""Reorder ICU Common Data payloads into a compression friendly layout.

This is an optional, reversible preconditioner for little-endian ``CmnD``
packages. It preserves the original header, names, resources, and padding bytes;
only resource order and the corresponding TOC data offsets change. The caller
must keep the frame type outside this module so ordinary files never enter the
ICU decoder accidentally.
"""
from __future__ import annotations

import struct


_COMMON_MAGIC = b"CmnD"
_DATA_MAGIC = b"\xda\x27"
_TOC_COUNT_LIMIT = 25_000
_NAME_BYTES_LIMIT = 1 << 10
_NAME_BYTES_TOTAL_LIMIT = 4 << 20
_HEADER_SIZE = struct.Struct("<H")
_COUNT = struct.Struct("<I")
_TOC_ENTRY = struct.Struct("<II")
_OFFSET = struct.Struct("<I")
_SIZE_BUCKET_BYTES = 16 << 10


class _Package:
    __slots__ = ("header_size", "first_payload", "entries", "records")

    def __init__(self, header_size, first_payload, entries, records):
        self.header_size = header_size
        self.first_payload = first_payload
        self.entries = entries
        self.records = records


def _parse(data: bytes | bytearray | memoryview, *, require_canonical: bool = False) -> _Package | None:
    """Parse a bounded, little-endian ICU CmnD package, or return None."""
    source = bytes(data)
    view = memoryview(source)
    if len(view) < 16:
        return None
    header_size = _HEADER_SIZE.unpack_from(view)[0]
    if (header_size < 16 or header_size > len(view) - 4 or
            bytes(view[2:4]) != _DATA_MAGIC or bytes(view[12:16]) != _COMMON_MAGIC):
        return None
    # ICU UDataInfo: isBigEndian is byte 8. Package TOC integers use that byte
    # order as well. This filter currently implements little endian only.
    if view[8] != 0:
        return None
    count = _COUNT.unpack_from(view, header_size)[0]
    toc_start = header_size + _COUNT.size
    toc_end = toc_start + count * _TOC_ENTRY.size
    if not 1 <= count <= _TOC_COUNT_LIMIT or toc_end > len(view):
        return None

    # ICU offsets are relative to the first byte after the outer data header.
    base = header_size
    entries = []
    records_by_offset = {}
    names_seen = set()
    name_ends = []
    total_name_bytes = 0
    for index in range(count):
        name_offset, data_offset = _TOC_ENTRY.unpack_from(view, toc_start + index * 8)
        name_pos = base + name_offset
        data_pos = base + data_offset
        if name_pos < toc_end or name_pos >= len(view) or data_pos < toc_end or data_pos >= len(view):
            return None
        name_end = source.find(b"\0", name_pos, min(len(view), name_pos + _NAME_BYTES_LIMIT + 1))
        if name_end <= name_pos:
            return None
        name_size = name_end - name_pos
        total_name_bytes += name_size
        if total_name_bytes > _NAME_BYTES_TOTAL_LIMIT:
            return None
        try:
            name = bytes(view[name_pos:name_end]).decode("ascii")
        except UnicodeDecodeError:
            return None
        # Requiring unique names prevents ambiguous offset rewriting.
        if name in names_seen:
            return None
        names_seen.add(name)
        name_ends.append(name_end)
        entries.append((index, name, data_pos))
        records_by_offset.setdefault(data_pos, []).append(name)

    offsets = sorted(records_by_offset)
    first_payload = offsets[0]
    records = []
    for index, start in enumerate(offsets):
        end = offsets[index + 1] if index + 1 < len(offsets) else len(view)
        if end <= start:
            return None
        aliases = tuple(sorted(records_by_offset[start]))
        item = view[start:end]
        # Each ICU resource has its own 4-byte data format identifier at the
        # standard UDataInfo offset. Unknown resource types remain a valid key.
        if (len(item) >= 16 and item[2:4] == _DATA_MAGIC and item[12:16] != b"\0\0\0\0"):
            resource_type = bytes(item[12:16])
        else:
            resource_type = b"????"
        records.append((start, item, aliases, resource_type))

    # CmnD names precede every item. The physical data layout is sorted by
    # name; TOC entry order itself may vary. Unsorted physical layouts safely
    # fall back because a reversible permutation would need extra metadata.
    if first_payload <= toc_end or max(name_ends) >= first_payload:
        return None
    if any(start % 16 for start in records_by_offset):
        return None
    named_starts = [start for _, _, start in sorted(entries, key=lambda entry: entry[1])]
    if require_canonical and named_starts != sorted(named_starts):
        return None
    return _Package(header_size, first_payload, entries, records)


def _rewrite(data: bytes, *, grouped: bool) -> bytes | None:
    package = _parse(data, require_canonical=grouped)
    if package is None:
        return None

    if grouped:
        records = sorted(
            package.records,
            key=lambda record: (record[3], len(record[1]) // _SIZE_BUCKET_BYTES, record[2][0]),
        )
    else:
        # CmnD builders store resources in item-name order. Sorting this way
        # restores that canonical byte layout after the grouped representation.
        records = sorted(package.records, key=lambda record: record[2][0])

    output = bytearray(len(data))
    output[:package.first_payload] = data[:package.first_payload]
    destination = memoryview(output)
    new_offsets = {}
    position = package.first_payload
    for old_start, payload, _aliases, _resource_type in records:
        if position % 16:
            return None
        new_offsets[old_start] = position
        destination[position:position + len(payload)] = payload
        position += len(payload)

    toc_start = package.header_size + _COUNT.size
    for index, _name, old_start in package.entries:
        new_start = new_offsets[old_start]
        relative_offset = new_start - package.header_size
        if relative_offset > 0xFFFFFFFF:
            return None
        _OFFSET.pack_into(output, toc_start + index * _TOC_ENTRY.size + 4, relative_offset)
    return bytes(output)


def transform(data: bytes | bytearray | memoryview) -> bytes | None:
    """Return a grouped ICU representation, or None for unsupported data."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("data must be bytes-like")
    raw = bytes(data)
    return _rewrite(raw, grouped=True)


def restore(data: bytes | bytearray | memoryview) -> bytes:
    """Restore the canonical name-sorted ICU package exactly."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("data must be bytes-like")
    restored = _rewrite(bytes(data), grouped=False)
    if restored is None:
        raise ValueError("invalid or unsupported ICU Common Data package")
    return restored
