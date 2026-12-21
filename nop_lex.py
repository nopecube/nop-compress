# SPDX-License-Identifier: GPL-3.0-only
"""Separate the spelling of decimal and hexadecimal tokens from surrounding text."""
import binascii
import lzma
import re
import struct

_MAX = 1 << 20
_TOKEN = re.compile(rb"[0-9a-f]{64}|[0-9a-f]{40}|[0-9a-f]{32}|[0-9]{4,20}")
_MARKER = re.compile(rb"[\x00-\x02\x0e-\x1e]")
_HEX = (64, 32, 40)
_WIDTHS = range(4, 21)
_FILTERS = [{"id": lzma.FILTER_LZMA2, "dict_size": _MAX, "lc": 2, "pb": 0}]


def encode_lex(data):
    size = len(data)
    if not 512 <= size <= _MAX:
        return None
    # Use content, not a filename or an assumed character encoding. Sample
    # the middle as well because metadata can dominate the start of a file.
    sample = data if size <= 4096 else data[:2048] + data[size // 2:size // 2 + 2048]
    if (_MARKER.search(sample)
            or sum(len(t) for t in _TOKEN.findall(sample) if len(t) >= 5) < len(sample) // 12
            or _MARKER.search(data)):
        return None

    hashes = bytearray()
    digits = {w: bytearray() for w in _WIDTHS}

    def replace(match):
        token = match[0]
        width = len(token)
        if width >= 32:
            hashes.extend(binascii.unhexlify(token))
            return bytes([_HEX.index(width)])
        digits[width].extend(token)
        return bytes([10 + width])

    skeleton = _TOKEN.sub(replace, data)
    if len(skeleton) > size - size // 16:
        return None
    # Group decimal runs by width, then significance. This puts leading
    # digits next to leading digits and keeps all trailing zeroes together.
    body = bytearray(skeleton)
    for width, group in digits.items():
        for col in range(width):
            body.extend(group[col::width])
    body.extend(hashes)
    payload = struct.pack("<I", len(skeleton)) + lzma.compress(
        body, format=lzma.FORMAT_RAW, filters=_FILTERS)
    return payload if len(payload) < size else None


def decode_lex(payload, raw_size):
    if not 0 < raw_size <= _MAX or not 5 <= len(payload) <= _MAX:
        raise ValueError("invalid lexical block size")
    stop, = struct.unpack_from("<I", payload)
    if not 0 < stop < raw_size:
        raise ValueError("invalid lexical skeleton")
    # Each decimal of at least four bytes adds one marker. Hex fields
    # always shrink. Bound decompression before allocating any columns.
    bound = raw_size + raw_size // 4
    try:
        stream = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=_FILTERS)
        body = stream.decompress(payload[4:], max_length=bound + 1)
    except lzma.LZMAError as error:
        raise ValueError("invalid lexical stream") from error
    if not stream.eof or stream.unused_data or not stop <= len(body) <= bound:
        raise ValueError("invalid lexical stream length")
    skeleton = body[:stop]
    counts = [0] * 31
    for m in _MARKER.finditer(skeleton):
        counts[m[0][0]] += 1
    decimal = sum(w * counts[10 + w] for w in _WIDTHS)
    hex_chars = sum(w * counts[i] for i, w in enumerate(_HEX))
    if (len(body) != stop + decimal + hex_chars // 2
            or raw_size != stop - sum(counts) + decimal + hex_chars):
        raise ValueError("lexical size mismatch")
    if decimal and not body[stop:stop + decimal].isdigit():
        raise ValueError("invalid decimal digits")
    groups = {}
    pos = stop
    for w in _WIDTHS:
        n = counts[10 + w]
        if n:
            group = bytearray(w * n)
            for col in range(w):
                group[col::w] = body[pos:pos + n]
                pos += n
            groups[w] = group

    out = bytearray()
    used = [0] * 21
    start = 0
    for m in _MARKER.finditer(skeleton):
        out.extend(skeleton[start:m.start()])
        tag = m[0][0]
        if tag < 3:
            n = _HEX[tag] // 2
            out.extend(binascii.hexlify(body[pos:pos+n]))
            pos += n
        else:
            w = tag - 10
            out.extend(groups[w][used[w]:used[w]+w])
            used[w] += w
        start = m.end()
    out.extend(skeleton[start:])
    return bytes(out)
