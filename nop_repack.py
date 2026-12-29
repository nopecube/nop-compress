# SPDX-License-Identifier: GPL-3.0-only
"""Optional byte-exact JPEG repacking through the bundled native codecs.

The archive writer may treat ``None`` from :func:`encode` as a normal fallback
to its existing codec. The native module is optional so archives created on a
machine without native support remain readable by that machine's fallback
path. The archive reader must reject an encoded JPEG member when the native module is
unavailable.
"""

from __future__ import annotations

try:
    import nop_repack_native as _native
except ImportError:  # source-only use and builds without the optional codec
    _native = None

MAX_INPUT = 64 << 20
MAX_PAYLOAD = 64 << 20
MAX_DECODE_PEAK = 256 << 20
JPEG_PREFIX = b"\xff\xd8\xff"
BRUNSLI_PREFIX = b"\x0a\x04\x42\xd2\xd5\x4e"


def candidate(first: bytes, size: int) -> bool:
    """Cheap bounded JPEG gate; actual parsing remains the native encoder's job."""
    return (
        isinstance(first, bytes)
        and isinstance(size, int)
        and not isinstance(size, bool)
        and len(first) >= len(JPEG_PREFIX)
        and first.startswith(JPEG_PREFIX)
        and 512 <= size <= MAX_INPUT
    )


def prefer_literal(prefix: bytes, size: int) -> bool:
    return _native is not None and _native.large_progressive(prefix, size)


def encode(data: bytes, mode: str, workers: int) -> bytes | None:
    """Return Brunsli bytes only when encoding is valid and strictly smaller.

    Eligible sequential scans use four or six independent Brunsli strips. ``mode`` and ``workers`` are
    accepted to match the archive codec protocol; mode does not change the
    wire data.
    """
    if mode not in ("balanced", "max"):
        raise ValueError("mode must be 'balanced' or 'max'")
    if not isinstance(workers, int) or isinstance(workers, bool) or workers < 1:
        raise ValueError("workers must be a positive integer")
    if not isinstance(data, bytes) or not candidate(data[:3], len(data)):
        return None
    if _native is None:
        return None
    payload = _native.encode(data, MAX_PAYLOAD, min(6, workers))
    if payload is None or len(payload) + 32 >= len(data):
        return None
    return payload


def decode(payload: bytes, size: int) -> bytes:
    """Decode a bounded JPEG member to exactly ``size`` source bytes."""
    if _native is None:
        raise ValueError("JPEG decoder is unavailable")
    if not isinstance(payload, bytes) or len(payload) < len(BRUNSLI_PREFIX):
        raise ValueError("invalid JPEG payload")
    if not payload.startswith((BRUNSLI_PREFIX, b"NJS1", b"NJS2", b"NJD1", b"NJD2", b"NJD3", b"NJD4", b"NJP1")):
        raise ValueError("invalid JPEG signature")
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("JPEG payload exceeds the configured limit")
    if not isinstance(size, int) or isinstance(size, bool) or not (0 <= size <= MAX_INPUT):
        raise ValueError("decoded JPEG size exceeds the configured limit")
    return _native.decode(payload, size, MAX_DECODE_PEAK)
