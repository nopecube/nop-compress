# SPDX-License-Identifier: GPL-3.0-only
"""Transfer an exact .nop using matching bytes from a previous .nop."""

import hashlib
import os
from pathlib import Path
import re
import struct
import tempfile

from nop_archive import (
    BLOCK, DEFAULT_MAX_BYTES, DEFAULT_MAX_ENTRIES, FILE_SIZE, _WireReader,
    _check_wire_size, _destination, _open_archive, _publish, _read, _sync,
)


_MAGIC = b"NOPD\x1a\x01"
_HEADER = struct.Struct("<6sQ32sQ")
_COMMAND = struct.Struct("<BI")
_MIN_COPY = 64
_KEYS = 131072


class _Catalog:
    def __init__(self, base_size):
        self.blocks = {}
        self.pieces = {}
        self.position = 0
        # Fit fine-grained matches on smaller transfers. On larger ones
        # space anchors farther apart so the catalog covers more of the base.
        self.spacing = max(128, base_size // _KEYS)
        if self.spacing <= 256:
            self.marker = re.compile(rb"\xa5")
        elif self.spacing <= 8192:
            self.marker = re.compile(rb"\xa5[\x00-\x0f]")
        else:
            self.marker = re.compile(rb"\xa5\x00")

    def split(self, data):
        # Content-defined boundaries can resynchronize after an insertion.
        view = memoryview(data)
        start = 0
        while found := self.marker.search(data, start + self.spacing):
            end = found.start()
            yield start, view[start:end]
            start = end
        if start:
            yield start, view[start:]

    def add(self, data, payload):
        if payload and len(data) >= _MIN_COPY:
            if len(self.blocks) < _KEYS:
                self.blocks.setdefault(hashlib.sha256(data).digest(), self.position)
            if len(self.pieces) < _KEYS:
                for start, piece in self.split(data):
                    if len(piece) >= _MIN_COPY:
                        self.pieces.setdefault(hashlib.sha256(piece).digest(), self.position + start)
                        if len(self.pieces) == _KEYS:
                            break
        self.position += len(data)


class _Builder:
    def __init__(self, base, catalog, patch):
        self.base = base
        self.catalog = catalog
        self.patch = patch
        self.digest = hashlib.sha256()
        self.literal = bytearray()
        self.offset = self.length = 0

    def write(self, data):
        self.patch.write(data)
        self.digest.update(data)

    def flush(self):
        if self.length:
            self.write(_COMMAND.pack(1, self.length))
            self.write(FILE_SIZE.pack(self.offset))
            self.length = 0
        if self.literal:
            self.write(_COMMAND.pack(0, len(self.literal)))
            self.write(self.literal)
            self.literal.clear()

    def add(self, data):
        space = BLOCK - len(self.literal)
        if len(data) < space:
            self.literal.extend(data)
        else:
            self.literal.extend(data[:space])
            self.flush()
            self.literal.extend(data[space:])

    def copy(self, offset, size):
        # Adjacent matching payloads often have identical tree entries
        # between them. Include those bytes only after comparing them.
        gap = len(self.literal)
        combined = self.length + gap + size
        if self.length and self.offset + self.length + gap == offset and combined <= BLOCK:
            if gap:
                self.base.seek(offset - gap)
            if not gap or _read(self.base, gap) == self.literal:
                self.literal.clear()
                self.length = combined
                return
        self.flush()
        self.offset, self.length = offset, size

    def accept(self, data, payload):
        if payload and len(data) >= _MIN_COPY:
            offset = self.catalog.blocks.get(hashlib.sha256(data).digest())
            if offset is not None:
                self.copy(offset, len(data))
                return
            if self.catalog.pieces:
                split = False
                for _, piece in self.catalog.split(data):
                    split = True
                    offset = self.catalog.pieces.get(hashlib.sha256(piece).digest())
                    if offset is None:
                        self.add(piece)
                    else:
                        self.copy(offset, len(piece))
                if split:
                    return
        self.add(data)


def _replay(base, patch, base_hash, max_bytes, max_entries, dest=None):
    digest = hashlib.sha256()
    output = hashlib.sha256()

    def read(size):
        data = _read(patch, size)
        digest.update(data)
        return data

    magic, base_size, expected, size = _HEADER.unpack(read(_HEADER.size))
    if magic != _MAGIC:
        raise ValueError("Unknown NOP update format")
    if base_size != os.fstat(base.fileno()).st_size or expected != base_hash:
        raise ValueError("This update needs a different base archive")
    _check_wire_size(size, max_bytes, max_entries)
    remaining = size
    copied = 0
    short_literal = False
    while remaining:
        kind, length = _COMMAND.unpack(read(_COMMAND.size))
        if not 1 <= length <= min(BLOCK, remaining):
            raise ValueError("Invalid update length")
        if kind == 1:
            offset, = FILE_SIZE.unpack(read(FILE_SIZE.size))
            if length < _MIN_COPY or offset + length > base_size:
                raise ValueError("Invalid update copy range")
            base.seek(offset)
            data = _read(base, length)
            copied += length
        elif kind == 0 and not short_literal:
            data = read(length)
        else:
            raise ValueError("Invalid update command")
        short_literal = kind == 0 and length < BLOCK
        remaining -= length
        output.update(data)
        if dest is not None:
            dest.write(data)
    if read(32) != output.digest() or _read(patch, 32) != digest.digest() or patch.read(1):
        raise ValueError("Update checksum, output checksum or length mismatch")
    return output.digest(), {"archive_bytes": size, "patch_bytes": patch.tell(), "reused_bytes": copied}


def create_patch(base, src, dst, *, max_bytes=DEFAULT_MAX_BYTES, max_entries=DEFAULT_MAX_ENTRIES,
                 expected_sha256=None):
    """Verify both archives and publish a replay-checked .nopd."""
    dst = _destination(dst)
    with tempfile.TemporaryDirectory(prefix=".nop-", dir=dst.parent) as stage:
        staged = Path(stage) / "update"
        with _open_archive(base) as original, _open_archive(src) as source:
            size = os.fstat(source.fileno()).st_size
            _check_wire_size(size, max_bytes, max_entries)
            catalog = _Catalog(os.fstat(original.fileno()).st_size)
            base_hash, _ = _WireReader(original, max_bytes, max_entries, catalog.add).scan()
            with staged.open("xb") as patch:
                builder = _Builder(original, catalog, patch)
                builder.write(_HEADER.pack(_MAGIC, catalog.position, base_hash, size))
                target, logical = _WireReader(source, max_bytes, max_entries, builder.accept).scan(expected_sha256)
                builder.flush()
                builder.write(target)
                patch.write(builder.digest.digest())
                _sync(patch)
            del builder, catalog
            with _open_archive(staged) as patch:
                actual, stats = _replay(original, patch, base_hash, max_bytes, max_entries)
                if actual != target:
                    raise ValueError("Update differs from target archive")
        _publish(staged, dst)
    return {**stats, "sha256": logical}


def apply_patch(base, src, dst, *, max_bytes=DEFAULT_MAX_BYTES, max_entries=DEFAULT_MAX_ENTRIES,
                expected_sha256=None):
    """Create an independent .nop and validate its physical and logical size and hashes."""
    dst = _destination(dst)
    with tempfile.TemporaryDirectory(prefix=".nop-", dir=dst.parent) as stage:
        staged = Path(stage) / "archive"
        with _open_archive(base) as original, _open_archive(src) as patch:
            base_hash, _ = _WireReader(original, max_bytes, max_entries).scan()
            with staged.open("xb") as dest:
                target, stats = _replay(original, patch, base_hash, max_bytes, max_entries, dest)
                _sync(dest)
            with _open_archive(staged) as source:
                actual, logical = _WireReader(source, max_bytes, max_entries).scan(expected_sha256)
                if actual != target:
                    raise ValueError("Updated archive checksum mismatch")
        _publish(staged, dst)
    return {**stats, "sha256": logical}
