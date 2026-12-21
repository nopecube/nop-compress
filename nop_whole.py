# SPDX-License-Identifier: GPL-3.0-only
"""Independent whole-file frames. Ordinary block history never crosses into these payloads."""

XOR = 13
STREAM = 14
JPEG = 15
FONT = 16
KINDS = (XOR, STREAM, JPEG, FONT)
LIMIT = 64 << 20


def dimensions(kind, size, stored):
    if kind == XOR:
        from nop_xor import MAX_PAYLOAD
        return 0 < stored <= min(size, MAX_PAYLOAD)
    return kind in (STREAM, JPEG, FONT) and 0 < stored <= size <= LIMIT


def encoder(first, size, mode="balanced"):
    if size < 65536 or size > LIMIT:
        return None
    if first.startswith(b"\xff\xd8\xff"):
        import nop_repack
        if mode == "balanced" and nop_repack.prefer_literal(first, size):
            return None
        if nop_repack.candidate(first, size):
            return JPEG, nop_repack.encode
        return None
    if first.startswith(b"\x00\x01\x00\x00"):
        import nop_font
        if nop_font.candidate(first, size):
            return FONT, nop_font.encode
    import nop_streamcodec
    if nop_streamcodec.candidate(first, size):
        return STREAM, nop_streamcodec.encode
    return None


def expand(kind, payload, size, block_size):
    if not dimensions(kind, size, len(payload)):
        raise ValueError("Invalid whole-file frame dimensions")
    if kind == XOR:
        from nop_xor import expand as grammar
        yield from grammar(payload, size)
        return
    data = decode_independent(kind, payload, size)
    for offset in range(0, size, block_size):
        yield data[offset:offset + block_size]


def decode_independent(kind, payload, size):
    if kind == STREAM:
        from nop_streamcodec import decode
    elif kind == JPEG:
        from nop_repack import decode
    elif kind == FONT:
        from nop_font import decode
    else:
        raise ValueError("Unknown independent codec")
    if not dimensions(kind, size, len(payload)):
        raise ValueError("Invalid whole-file frame dimensions")
    data = decode(payload, size)
    if len(data) != size:
        raise ValueError("Whole-file expansion length mismatch")
    return data
