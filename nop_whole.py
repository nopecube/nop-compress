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


def _hybrid_jpeg(data, mode, workers):
    from nop_repack import _native
    return _native.encode_dct(data, len(data), min(6, workers))


def _fast_font(data, mode, workers):
    from nop_repack import _native
    if mode == "hybrid" and hasattr(_native, "encode_font_hybrid"):
        return _native.encode_font_hybrid(data, workers)
    return _native.encode_font_fast(data, workers)


def _fast_stream(data, mode, workers):
    from nop_repack import _native
    if mode == "hybrid" and hasattr(_native, "encode_stream_hybrid"):
        return _native.encode_stream_hybrid(data, workers)
    return _native.encode_stream_fast(data, workers)


def encoder(first, size, mode="balanced"):
    if size < 65536 or size > LIMIT:
        return None
    if mode in ("fast", "hybrid"):
        if mode == "hybrid" and 256 << 10 <= size <= 8 << 20 and first.startswith(b"\xff\xd8\xff"):
            import nop_repack
            if hasattr(nop_repack._native, "encode_dct") and not nop_repack.prefer_literal(first, size):
                return JPEG, _hybrid_jpeg
            return None
        if first.startswith(b"\0\1\0\0") and 256 << 10 <= size <= 32 << 20:
            from nop_repack import _native
            return (FONT, _fast_font) if hasattr(_native, "encode_font_fast") else None
        if (512 << 10 <= size <= 8 << 20 or
                size >= 16 << 20 and first[12:16] == b"CmnD"):
            from nop_repack import _native
            import nop_streamcodec
            if hasattr(_native, "encode_stream_fast") and nop_streamcodec.candidate(first, size):
                return STREAM, _fast_stream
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
