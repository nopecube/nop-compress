# SPDX-License-Identifier: GPL-3.0-only
"""NOP's reversible column transform for little-endian TLV16 record streams.

Kind 9 is a single bzip2 stream. The inflated header is <HIII (shape count,
record count, prefix length, suffix length). Each dictionary entry contains
the four original type/length bytes. Then come the unmodified prefix and
suffix, one shape ID per record, and the payloads grouped in dictionary order.
Groups with widths through 256 bytes are transposed into byte-position planes.
Wider groups stay in row order. The type value is opaque.
"""

import bz2
from collections import Counter
import struct


_HEADER = struct.Struct("<HIII")
_MAX_BLOCK = 1 << 20
_MAX_SHAPES = 256
_PLANE_LIMIT = 256


def _start(data):
    """Check at most 33 alignments and 24 headers before buffering payloads."""
    for start in range(33):
        pos = start
        shapes = set()
        positive = 0
        for _ in range(24):
            if pos + 4 > len(data):
                break
            header = data[pos:pos + 4]
            size = header[2] | (header[3] << 8)
            if size > 4096 or pos + 4 + size > len(data):
                break
            shapes.add(header)
            positive += bool(size)
            pos += 4 + size
        else:
            if len(shapes) <= 12 and positive >= 8:
                return start
    return None


def encode_records(data: bytes, mode: str = "max") -> bytes | None:
    """Return a candidate only for a substantially covered record stream."""
    if mode != "max" or not 2048 <= len(data) <= _MAX_BLOCK:
        return None
    start = _start(data)
    if start is None:
        return None
    shape_ids = {}
    pools = []
    ids = bytearray()
    pos = start
    while pos + 4 <= len(data):
        header = data[pos:pos + 4]
        size = header[2] | (header[3] << 8)
        end = pos + 4 + size
        if end > len(data):
            break
        index = shape_ids.get(header)
        if index is None:
            index = len(pools)
            if index >= _MAX_SHAPES:
                return None
            shape_ids[header] = index
            pools.append(bytearray())
        ids.append(index)
        pools[index].extend(data[pos + 4:end])
        pos = end
    if pos - start < len(data) * 3 // 4 or len(ids) < 4 * len(pools):
        return None
    body = bytearray(_HEADER.pack(len(pools), len(ids), start, len(data) - pos))
    body.extend(b"".join(shape_ids))
    body.extend(data[:start])
    body.extend(data[pos:])
    body.extend(ids)
    for header, pool in zip(shape_ids, pools):
        size = header[2] | (header[3] << 8)
        if 1 < size <= _PLANE_LIMIT and len(pool) > size:
            for byte_position in range(size):
                body.extend(pool[byte_position::size])
        else:
            body.extend(pool)
    packed = bz2.compress(body)
    return packed if len(packed) < len(data) else None


def decode_records(payload: bytes, raw_size: int) -> bytes:
    """Validate sizes and shape populations before reconstructing any records."""
    if not 0 <= raw_size <= _MAX_BLOCK or len(payload) > _MAX_BLOCK:
        raise ValueError("invalid TLV block size")
    # Replacing each record header by its ID saves three bytes; the dictionary
    # and the fixed header are the only possible sources of expansion.
    limit = raw_size + _HEADER.size + 4 * _MAX_SHAPES
    stream = bz2.BZ2Decompressor()
    try:
        body = stream.decompress(payload, max_length=limit + 1)
    except OSError as exc:
        raise ValueError("invalid TLV compression stream") from exc
    if len(body) > limit or not stream.eof or stream.unused_data or len(body) < _HEADER.size:
        raise ValueError("incorrect TLV compression frame")
    n_shapes, n_records, pre, post = _HEADER.unpack_from(body)
    if not 1 <= n_shapes <= _MAX_SHAPES or not n_shapes <= n_records <= raw_size // 4:
        raise ValueError("invalid TLV dimensions")
    if pre + post + n_records * 4 > raw_size:
        raise ValueError("invalid TLV literal sizes")
    if len(body) != _HEADER.size + 4 * n_shapes + raw_size - 3 * n_records:
        raise ValueError("incorrect transformed TLV length")
    pos = _HEADER.size
    headers = [body[i:i + 4] for i in range(pos, pos + n_shapes * 4, 4)]
    if len(set(headers)) != n_shapes:
        raise ValueError("duplicate TLV shapes")
    sizes = [h[2] | (h[3] << 8) for h in headers]
    pos += 4 * n_shapes
    prefix = body[pos:pos + pre]
    pos += pre
    suffix = body[pos:pos + post]
    pos += post
    ids = body[pos:pos + n_records]
    pos += n_records
    counts = Counter(ids)
    if len(counts) != n_shapes or max(counts) >= n_shapes:
        raise ValueError("incorrect TLV shape IDs")
    if pos + sum(size * counts[i] for i, size in enumerate(sizes)) != len(body):
        raise ValueError("incorrect TLV shape sizes")
    pools = []
    for i, size in enumerate(sizes):
        count = counts[i]
        total = count * size
        if 1 < size <= _PLANE_LIMIT and count > 1:
            pool = bytearray(total)
            for byte_position in range(size):
                pool[byte_position::size] = body[pos:pos + count]
                pos += count
        else:
            pool = body[pos:pos + total]
            pos += total
        pools.append(pool)
    restored = bytearray(prefix)
    cursors = [0] * n_shapes
    for i in ids:
        restored.extend(headers[i])
        offset = cursors[i]
        end = offset + sizes[i]
        restored.extend(pools[i][offset:end])
        cursors[i] = end
    restored.extend(suffix)
    return bytes(restored)
