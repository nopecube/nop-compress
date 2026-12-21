# SPDX-License-Identifier: GPL-3.0-only
"""Optional seek index for NOP. Building verifies all logical data.

A NOPI v1 sidecar starts with MAGIC_INDEX and a uint64 archive size. It
mirrors the archive tree, substituting (kind, stored size, dependency mask,
SHA-256 of payload) for each block. Each file ends with its logical SHA-256.
The archive trailer and the SHA-256 of the preceding sidecar bytes follow.
The sidecar is a local checksum record, not an authenticated manifest.
Indexed reads verify the selected file, its path and the blocks it depends on.
"""

from array import array
import hashlib
import hmac
import os
from pathlib import Path
import struct
import tempfile

import nop_whole

from nop_archive import (
    BLOCK, BLOCK_HEADER, DEFAULT_MAX_BYTES, DEFAULT_MAX_ENTRIES, FILE_SIZE,
    MAGIC, _Reader, _checked_name, _destination, _open_archive, _publish, _read,
    _sync, _write_block, _cancel_check, SOLID_FILE, SOLID_HEADER,
    _solid_header, _read_solid,
)
from nop_codec import RAW, _RANK, decode_block
from nop_delta import BlockHistory, PATCH, REFERENCE, SLOTS


MAGIC_INDEX = b"NOPI\x1a\x01"
MAX_INDEX_BYTES = 64 << 20
MAX_INDEX_BLOCKS = 1_000_000
_RECORD = struct.Struct("<BII32s")
# In-memory records add absolute offset, raw size and destination history slot.
_SEEK = struct.Struct("<QQIBBI32s")
_LENGTH = struct.Struct("<H")


class _TrackedSlots(list):
    """Record actual reads by all history decoders, including dictionaries."""

    mask = 0

    def __getitem__(self, slot):
        self.mask |= 1 << slot
        return super().__getitem__(slot)


class _Capture(_Reader):
    def __init__(self, source, dest, max_bytes, max_entries):
        super().__init__(source, max_bytes, max_entries, on_block=self.block)
        self.dest = dest
        self.index_hash = hashlib.sha256()
        self.history.blocks = _TrackedSlots(self.history.blocks)
        self.count = 0
        self.index_size = 0

    def write(self, data):
        self.index_size += len(data)
        if self.index_size > MAX_INDEX_BYTES:
            raise ValueError("Index exceeds the size limit")
        self.index_hash.update(data)
        self.dest.write(data)

    def metadata(self, size):
        data = super().metadata(size)
        self.write(data)
        return data

    def file(self, path, name):
        if self.solid_data is not None:
            return super().file(path, name)
        self.file_hash = hashlib.sha256()
        self.whole_frames = 0
        super().file(path, name)
        self.write(self.file_hash.digest())

    def whole_frame(self, kind, payload, size):
        """Index one physical frame for all logical chunks of this file."""
        if self.whole_frames or not nop_whole.dimensions(kind, size, len(payload)):
            raise ValueError("Invalid indexed whole-file frame")
        self.whole_frames += 1
        self.count += 1
        if self.count > MAX_INDEX_BLOCKS:
            raise ValueError("Too many blocks for this index")
        self.write(_RECORD.pack(kind, len(payload), 0,
                                hashlib.sha256(payload).digest()))

    def block(self, kind, payload, data):
        if self.solid_data is not None:
            return
        if kind in nop_whole.KINDS:
            # whole_frame() records the physical frame once. The Reader's
            # block callback supplies only the logical chunks for file hashing.
            self.file_hash.update(data)
            return
        self.count += 1
        if self.count > MAX_INDEX_BLOCKS:
            raise ValueError("Too many blocks for this index")
        self.write(_RECORD.pack(kind, len(payload), self.history.blocks.mask,
                                hashlib.sha256(payload).digest()))
        self.history.blocks.mask = 0
        self.file_hash.update(data)

    def entry_kind(self):
        kind = super().entry_kind()
        self.write(kind)
        return kind

    def solid(self):
        header, payload, members = _read_solid(self.stream, self.remaining_entries, self.remaining_bytes)
        self.count += 1
        if self.count > MAX_INDEX_BLOCKS:
            raise ValueError("Too many blocks for this index")
        self.write(header + hashlib.sha256(payload).digest())
        for name, data in members:
            self.write(bytes([len(name)]) + name + _LENGTH.pack(len(data)))
        return members


def build_index(src, dst, *, max_bytes=DEFAULT_MAX_BYTES, max_entries=DEFAULT_MAX_ENTRIES,
                expected_sha256=None):
    """Publish a new local index after verifying the complete NOP archive."""
    dst = _destination(dst)
    with tempfile.TemporaryDirectory(prefix=".nop-", dir=dst.parent) as stage:
        staged = Path(stage) / "index"
        with _open_archive(src) as source, staged.open("xb") as dest:
            initial = os.fstat(source.fileno())
            reader = _Capture(source, dest, max_bytes, max_entries)
            try:
                reader.write(MAGIC_INDEX + FILE_SIZE.pack(initial.st_size))
                reader.archive(None, expected_sha256=expected_sha256)
            finally:
                reader.on_block = None  # Release the history without waiting for cyclic GC.
            reader.write(reader.digest.digest())
            reader.write(reader.index_hash.digest())
            _sync(dest)
        _publish(staged, dst)
    return {"blocks_total": reader.count, "entries": max_entries - reader.remaining_entries,
            "archive_bytes": initial.st_size, "index_bytes": reader.index_size}


class _Catalog(_Reader):
    """Reuse the archive tree parser and its directory, order and depth limits."""

    def __init__(self, stream, member, max_bytes, max_entries):
        super().__init__(stream, max_bytes, max_entries, on_entry=self.directory_name)
        self.member = member
        self.offset = 0
        self.count = self.writes = 0
        self.records = bytearray()
        self.checks = []
        self.file_hash = None
        self.selected_frame = None

    def entry_kind(self):
        return self.metadata(1)

    def solid(self):
        offset = self.offset - 1
        header = self.metadata(SOLID_HEADER.size)
        _, count, decoded, stored = _solid_header(header, self.remaining_entries, self.remaining_bytes)
        self.offset += stored
        self.count += 1
        if self.count > MAX_INDEX_BLOCKS:
            raise ValueError("Too many blocks for this index")
        # Descriptors occupy space in the sidecar only.
        read = super().metadata
        self.frame = (offset, header, read(32))
        members = []
        for _ in range(count):
            name = read(read(1)[0])
            size, = _LENGTH.unpack(read(2))
            if size > SOLID_FILE or not name:
                raise ValueError("Invalid indexed group member")
            decoded -= 3 + len(name) + size
            members.append((name, size))
        if decoded:
            raise ValueError("Incorrect indexed group length")
        return members

    def metadata(self, size):
        self.offset += size
        return super().metadata(size)

    def check_name(self, kind, name):
        if name != ".":
            leaf = name.rsplit("/", 1)[-1].encode("utf-8")
            entry = kind + bytes((len(leaf),)) + leaf
            self.checks.append((self.offset - len(entry), entry))

    def directory_name(self, name, size):
        if name == self.member:
            raise ValueError("Indexed extraction requires a file, not a directory")
        if self.member.startswith(name + "/"):
            self.check_name(b"D", name)

    def file(self, path, name):
        selected = (name or ".") == self.member
        if self.solid_data is not None:
            size = self.solid_data
            if size > self.remaining_bytes:
                raise ValueError("Archive exceeds the selected output byte limit")
            self.remaining_bytes -= size
            if selected:
                self.file_bytes = size
                self.selected_frame = self.frame
                self.records.clear()
                self.file_hash = self.frame[2]
            return
        if selected:
            self.check_name(b"F", name or ".")
            self.first = len(self.records) // _SEEK.size
        encoded_size = self.metadata(FILE_SIZE.size)
        size, = FILE_SIZE.unpack(encoded_size)
        if size > self.remaining_bytes:
            raise ValueError("Archive exceeds the selected output byte limit")
        self.remaining_bytes -= size
        if selected:
            self.checks.append((self.offset - FILE_SIZE.size, encoded_size))
            self.file_bytes = size
        if size:
            record = _RECORD.unpack(super().metadata(_RECORD.size))
            kind, stored, mask, digest = record
            if kind in nop_whole.KINDS:
                if not nop_whole.dimensions(kind, size, stored) or mask:
                    raise ValueError("Invalid indexed whole-file dimensions")
                if selected:
                    self.records.extend(_SEEK.pack(self.offset, size, stored, kind, 0, 0, digest))
                self.offset += BLOCK_HEADER.size + stored
                self.count += 1
                if self.count > MAX_INDEX_BLOCKS:
                    raise ValueError("Too many blocks for this index")
                size = 0
            else:
                # The first ordinary record is already read; process it and
                # the remaining block records with their original history slots.
                raw_size = min(BLOCK, size)
                self._record_block(kind, stored, mask, digest, raw_size)
                size -= raw_size
        while size:
            raw_size = min(BLOCK, size)
            kind, stored, mask, digest = _RECORD.unpack(super().metadata(_RECORD.size))
            self._record_block(kind, stored, mask, digest, raw_size)
            size -= raw_size
        digest = super().metadata(32)
        if selected:
            self.file_hash = digest

    def _record_block(self, kind, stored, mask, digest, raw_size):
        if not 0 < stored <= raw_size or mask >> min(self.writes, SLOTS):
            raise ValueError("Invalid index block dimensions")
        if kind < 252 and kind not in _RANK:
            raise ValueError("Unknown indexed block method")
        if (kind == RAW and stored != raw_size) or (kind == REFERENCE and stored != 1):
            raise ValueError("Invalid indexed payload length")
        if (kind >= 252) != bool(mask) or (kind in (PATCH, REFERENCE) and mask.bit_count() != 1):
            raise ValueError("Invalid index dependency mask")
        if self.file_hash is None:
            self.records.extend(_SEEK.pack(self.offset, raw_size, stored, kind,
                                          self.writes % SLOTS, mask, digest))
        self.offset += BLOCK_HEADER.size + stored
        self.count += 1
        if self.count > MAX_INDEX_BLOCKS:
            raise ValueError("Too many blocks for this index")
        self.writes += kind != REFERENCE

    def parse(self, archive_size):
        if super().metadata(len(MAGIC_INDEX)) != MAGIC_INDEX:
            raise ValueError("Unknown NOP index version")
        if FILE_SIZE.unpack(super().metadata(FILE_SIZE.size))[0] != archive_size:
            raise ValueError("Archive size differs from index")
        root = self.metadata(len(MAGIC) + 1)
        self.checks.append((0, root))
        if root == MAGIC + b"F":
            self.file(None, "")
        elif root == MAGIC + b"D":
            self.directory(None, 0, "")
        else:
            raise ValueError("Invalid indexed archive root")
        if self.offset + 32 != archive_size:
            raise ValueError("Incorrect indexed archive length")
        self.checks.append((self.offset, super().metadata(32)))
        if not hmac.compare_digest(_read(self.stream, 32), self.digest.digest()) or self.stream.read(1):
            raise ValueError("Index checksum mismatch or unexpected trailing bytes")
        if self.file_hash is None:
            raise ValueError(f"File not found in index: {self.member}")

    def needed(self):
        """Walk backward so each live slot resolves to its most recent writer."""
        count = len(self.records) // _SEEK.size
        required = array("I")
        live = 0
        for i in range(count - 1, -1, -1):
            if i < self.first and not live:
                break
            _, _, _, kind, slot, mask, _ = _SEEK.unpack_from(self.records, i * _SEEK.size)
            writes = 0 if (kind == REFERENCE or kind in nop_whole.KINDS) else 1 << slot
            if i >= self.first or writes & live:
                required.append(i)
                # A patch may consume the very slot that it replaces.
                live = (live & ~writes) | mask
        if live:
            raise ValueError("Unresolved index dependency")
        return required

    def restore(self, source, dest):
        consumed = 0
        for offset, expected in self.checks:
            source.seek(offset)
            if _read(source, len(expected)) != expected:
                raise ValueError("Archive metadata or trailer differs from index")
            consumed += len(expected)
        if self.selected_frame is not None:
            offset, header, checksum = self.selected_frame
            source.seek(offset)
            if _read(source, 1) != b"S":
                raise ValueError("Archive group header differs from index")
            _, count, decoded, stored = SOLID_HEADER.unpack(header)
            actual, payload, members = _read_solid(source, count, decoded)
            if actual != header or not hmac.compare_digest(hashlib.sha256(payload).digest(), checksum):
                raise ValueError("Indexed group checksum mismatch")
            leaf = self.member.rsplit("/", 1)[-1].encode("utf-8")
            hits = [data for name, data in members if name == leaf]
            if len(hits) != 1 or len(hits[0]) != self.file_bytes:
                raise ValueError("Indexed group member mismatch")
            dest.write(hits[0])
            return {"blocks_read": 1, "blocks_total": self.count, "file_bytes": self.file_bytes,
                    "source_bytes_read": consumed + 1 + len(header) + stored}
        history = BlockHistory()
        history.blocks = _TrackedSlots(history.blocks)
        digest = hashlib.sha256()
        required = self.needed()
        sparse = None
        for i in reversed(required):
            offset, raw_size, stored, kind, slot, mask, checksum = _SEEK.unpack_from(
                self.records, i * _SEEK.size)
            source.seek(offset)
            if _read(source, BLOCK_HEADER.size) != BLOCK_HEADER.pack(kind, stored):
                raise ValueError("Archive block header differs from index")
            payload = _read(source, stored)
            consumed += BLOCK_HEADER.size + stored
            if not hmac.compare_digest(hashlib.sha256(payload).digest(), checksum):
                raise ValueError("Indexed payload checksum mismatch")
            if kind in nop_whole.KINDS:
                produced = 0
                for part in nop_whole.expand(kind, payload, raw_size, BLOCK):
                    if check := _cancel_check.get():
                        check()
                    if not isinstance(part, bytes) or not part or len(part) > BLOCK:
                        raise ValueError("Invalid Whole-file expansion chunk")
                    produced += len(part)
                    if produced > raw_size:
                        raise ValueError("Whole-file expansion exceeds indexed file size")
                    digest.update(part)
                    sparse = _write_block(dest, part, sparse, last=produced == raw_size)
                if produced != raw_size:
                    raise ValueError("Whole-file expansion size differs from indexed file size")
                continue
            history.next_slot = slot
            history.blocks.mask = 0
            data = history.decode(kind, payload, raw_size, decode_block)
            if history.blocks.mask != mask or len(data) != raw_size:
                raise ValueError("Incorrect indexed dependencies or block size")
            if i >= self.first:
                digest.update(data)
                sparse = _write_block(dest, data, sparse, last=i == required[0])
        if not hmac.compare_digest(digest.digest(), self.file_hash):
            raise ValueError("Indexed file checksum mismatch")
        return {"blocks_read": len(required), "blocks_total": self.count,
                "source_bytes_read": consumed, "file_bytes": self.file_bytes}


def extract_indexed(src, dst, *, index, only, max_bytes=DEFAULT_MAX_BYTES,
                    max_entries=DEFAULT_MAX_ENTRIES):
    """Restore one file using an index built locally after a full verification."""
    if only is None:
        raise ValueError("Choose one indexed file")
    member = os.fspath(only).replace("\\", "/").removesuffix("/")
    if member != ".":
        for component in member.split("/"):
            _checked_name(component)
    dst = _destination(dst)
    with tempfile.TemporaryDirectory(prefix=".nop-", dir=dst.parent) as stage:
        staged = Path(stage) / "result"
        with _open_archive(src, buffering=0) as source, _open_archive(index) as sidecar:
            initial, info = os.fstat(source.fileno()), os.fstat(sidecar.fileno())
            if info.st_size > MAX_INDEX_BYTES:
                raise ValueError("Index exceeds the size limit")
            catalog = _Catalog(sidecar, member, max_bytes, max_entries)
            try:
                catalog.parse(initial.st_size)
            finally:
                catalog.on_entry = None
            with staged.open("xb") as target:
                stats = catalog.restore(source, target)
        _publish(staged, dst)
    return {**stats, "archive_bytes": initial.st_size, "index_bytes_read": info.st_size}
