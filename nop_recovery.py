# SPDX-License-Identifier: GPL-3.0-only
"""Byte-exact archive recovery using interleaved, SHA-256 checked XOR columns."""

import hashlib
import math
import os
from pathlib import Path
import struct
import tempfile

from nop_archive import (
    BLOCK, DEFAULT_MAX_BYTES, DEFAULT_MAX_ENTRIES, _WireReader, _check_wire_size,
    _destination, _open_archive, _publish, _read, _sync,
)


_MAGIC = b"NOPR\x1a\x01"
_HEADER = struct.Struct("<6sQ32s")
_TILE = 128


class _Layout:
    def __init__(self, size, max_bytes, max_entries):
        if max_bytes < 0:
            raise ValueError("Negative byte limit")
        # Allow the fixed envelope and tags. Logical limits still apply at scan.
        overhead = 37 + 16 * (1 + size // BLOCK)
        _check_wire_size(size, max_bytes + overhead, max_entries)
        self.size = size
        # At least two columns. On small archives balance their byte cost
        # against 32 digest bytes per chunk. Larger archives use 32 rows.
        self.columns = max(2, (size + (2 << 20) - 1) // (2 << 20))
        cells = 32 * self.columns
        self.chunk = (size + cells - 1) // cells
        if size < 65536:
            self.chunk = max(self.chunk, min((size + 3) // 4, math.isqrt(16 * size)))
        self.count = (size + self.chunk - 1) // self.chunk
        self.tail = size - (self.count - self.columns) * self.chunk
        self.stored = _HEADER.size + 32 * self.count + self.columns * self.chunk + 32

    def tiles(self):
        for start in range(0, self.columns, _TILE):
            yield start, min(_TILE, self.columns - start)

    def cells(self, start, width):
        for row in range(start, self.count, self.columns):
            for col in range(min(width, self.count - row)):
                offset = (row + col) * self.chunk
                yield col, offset, min(self.chunk, self.size - offset)

    def stats(self, physical, logical):
        return {
            "archive_bytes": self.size, "recovery_bytes": self.stored,
            "chunk_bytes": self.chunk, "chunks": self.count, "columns": self.columns,
            "burst_bytes": (self.columns - 1) * self.chunk + 1, "tail_bytes": self.tail,
            "archive_sha256": physical.hex(), "sha256": logical,
        }


def _parities(source, layout):
    for start, width in layout.tiles():
        parity = [0] * width
        for col, offset, size in layout.cells(start, width):
            if col == 0:
                source.seek(offset)
            data = _read(source, size)
            parity[col] ^= int.from_bytes(data, "little")
            yield hashlib.sha256(data).digest()
        for value in parity:
            yield value.to_bytes(layout.chunk, "little")


def _check_sidecar(stream, layout):
    if os.fstat(stream.fileno()).st_size != layout.stored:
        raise ValueError("Invalid NOP recovery file length")
    stream.seek(0)
    digest = hashlib.sha256()
    for pos in range(0, layout.stored - 32, BLOCK):
        digest.update(_read(stream, min(BLOCK, layout.stored - 32 - pos)))
    if _read(stream, 32) != digest.digest():
        raise ValueError("NOP recovery file checksum mismatch")
    stream.seek(_HEADER.size)
    return digest.digest()


def _scan(source, max_bytes, max_entries, expected_sha256, password):
    from nop_crypto import reader
    plain = reader(source, password)
    if source is plain:
        return _WireReader(source, max_bytes, max_entries).scan(expected_sha256)
    from nop_archive import _Reader
    inner = _Reader(plain, max_bytes, max_entries)
    inner.archive(None, expected_sha256=expected_sha256)
    physical = hashlib.sha256()
    source.seek(0)
    left = os.fstat(source.fileno()).st_size
    while left:
        n = min(BLOCK, left)
        physical.update(_read(source, n))
        left -= n
    return physical.digest(), inner.digest.hexdigest()


def protect(src, dst, *, max_bytes=DEFAULT_MAX_BYTES, max_entries=DEFAULT_MAX_ENTRIES,
            expected_sha256=None, password=None):
    """Write a recovery sidecar for an intact NOP archive."""
    dst = _destination(dst)
    with tempfile.TemporaryDirectory(prefix=".nop-", dir=dst.parent) as stage:
        staged = Path(stage) / "recovery"
        with _open_archive(src) as source:
            layout = _Layout(os.fstat(source.fileno()).st_size, max_bytes, max_entries)
            physical, logical = _scan(source, max_bytes, max_entries, expected_sha256, password)
            header = _HEADER.pack(_MAGIC, layout.size, physical)
            with staged.open("xb") as output:
                output.write(header)
                digest = hashlib.sha256(header)
                for record in _parities(source, layout):
                    output.write(record)
                    digest.update(record)
                output.write(digest.digest())
                _sync(output)
            with _open_archive(staged) as stream:
                if _check_sidecar(stream, layout) != digest.digest():
                    raise ValueError("Staged recovery file differs from source")
        _publish(staged, dst)
    return layout.stats(physical, logical)


def _reconstruct(source, sidecar, output, layout):
    repaired = 0
    for start, width in layout.tiles():
        parity = [0] * width
        missing = {}
        for col, offset, size in layout.cells(start, width):
            if col == 0:
                source.seek(offset)
                output.seek(offset)
            data = source.read(size)
            expected = _read(sidecar, 32)
            if len(data) == size and hashlib.sha256(data).digest() == expected:
                output.write(data)
                parity[col] ^= int.from_bytes(data, "little")
            else:
                if col in missing:
                    raise ValueError("Multiple damaged chunks in one recovery column")
                missing[col] = (offset, size, expected)
                output.seek(size, os.SEEK_CUR)
        for col in range(width):
            residual = parity[col] ^ int.from_bytes(_read(sidecar, layout.chunk), "little")
            if col not in missing:
                if residual:
                    raise ValueError("Incorrect recovery parity")
                continue
            offset, size, expected = missing[col]
            if residual.bit_length() > size * 8:
                raise ValueError("Invalid recovery padding")
            data = residual.to_bytes(size, "little")
            if hashlib.sha256(data).digest() != expected:
                raise ValueError("Recovered chunk checksum mismatch")
            output.seek(offset)
            output.write(data)
            repaired += 1
    return repaired


def repair(src, dst, *, recovery, max_bytes=DEFAULT_MAX_BYTES, max_entries=DEFAULT_MAX_ENTRIES,
           expected_sha256=None, password=None):
    """Repair substitutions or a missing suffix into a separate verified .nop."""
    dst = _destination(dst)
    with tempfile.TemporaryDirectory(prefix=".nop-", dir=dst.parent) as stage:
        staged = Path(stage) / "archive"
        with _open_archive(src) as source, _open_archive(recovery) as sidecar:
            magic, size, physical = _HEADER.unpack(_read(sidecar, _HEADER.size))
            if magic != _MAGIC:
                raise ValueError("Unknown NOP recovery format or version")
            layout = _Layout(size, max_bytes, max_entries)
            if not size - layout.tail <= os.fstat(source.fileno()).st_size <= size:
                raise ValueError("Damaged archive length outside recovery capacity")
            _check_sidecar(sidecar, layout)
            with staged.open("xb") as output:
                count = _reconstruct(source, sidecar, output, layout)
                _sync(output)
            with _open_archive(staged) as stream:
                actual, logical = _scan(stream, max_bytes, max_entries, expected_sha256, password)
                if actual != physical:
                    raise ValueError("Recovered archive checksum mismatch")
        _publish(staged, dst)
    return {**layout.stats(physical, logical), "repaired_chunks": count}
