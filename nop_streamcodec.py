# SPDX-License-Identifier: GPL-3.0-only
"""Bounded whole-file streams.

NSL2 and NSI1 use standard raw LZMA2. NSI2 and NSB1 apply reversible filters
and Brotli via the same pinned native module as the TrueType codec.
"""
from __future__ import annotations

import ctypes
import lzma
import os
from pathlib import Path
import sys
from threading import Lock
import zlib


MAGIC = b"NSL2"
ICU_MAGIC = b"NSI1"
LANE_MAGIC = b"NSB1"
PLANE_MAGIC = b"NSI2"
HEADER_SIZE = len(MAGIC) + 1
MIN_INPUT = 512 << 10
MAX_INPUT = 64 << 20
DICT_SIZE = 16 << 20
MAX_DICT_SIZE = 16 << 20
SAMPLE_SIZE = 64 << 10
SAMPLE_MIN_RATIO = 0.92
SAMPLE_MAX_RATIO = 0.08
_COMPRESSED_PREFIXES = (
    b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a",
    b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08", b"\x1f\x8b",
    b"\xfd7zXZ\x00", b"BZh", b"\x28\xb5\x2f\xfd", b"Rar!\x1a\x07",
    b"7z\xbc\xaf\x27\x1c", b"\x04\x22\x4d\x18", b"PAR1", b"wOF2",
)
_MODE_LEVELS = {"fast": 1, "balanced": 2, "smart": 3, "max": 6}

_lib_lock = Lock()
_lib_attempted = False
_lib = None


def _bind_library(lib):
    size = ctypes.c_size_t
    uint = ctypes.c_uint
    integer = ctypes.c_int
    pointer = ctypes.c_void_p
    signatures = {
        "FL2_compressBound": ([size], size),
        "FL2_isError": ([size], uint),
        "FL2_getErrorName": ([size], ctypes.c_char_p),
        "FL2_createCCtxMt": ([uint], pointer),
        "FL2_freeCCtx": ([pointer], None),
        "FL2_CCtx_setParameter": ([pointer, integer, size], size),
        "FL2_compressCCtx": ([pointer, pointer, size, pointer, size, integer], size),
        "FL2_getCCtxDictProp": ([pointer], ctypes.c_ubyte),
    }
    for name, (args, result) in signatures.items():
        fn = getattr(lib, name)
        fn.argtypes = args
        fn.restype = result
    return lib


def _library_candidates():
    module_path = Path(__file__).resolve()
    is_source = (module_path.suffix == ".py" and
                 not getattr(sys, "frozen", False) and
                 not hasattr(sys, "_MEIPASS"))
    root = Path(getattr(sys, "_MEIPASS", module_path.parent))
    if sys.platform == "win32":
        names = ("libfast-lzma2.dll", "fast-lzma2.dll")
    elif sys.platform == "darwin":
        names = ("libfast-lzma2.1.dylib", "libfast-lzma2.dylib")
    else:
        names = ("libfast-lzma2.so.1", "libfast-lzma2.so")
    # Embedded and frozen builds use only the pinned package-relative copy.
    # A developer override is accepted only while importing a real .py file.
    if is_source:
        explicit = os.environ.get("NOP_FAST_LZMA2_LIBRARY")
        if explicit and Path(explicit).is_absolute():
            yield explicit
    if not hasattr(sys, "_MEIPASS") and module_path.suffix.lower() in (".so", ".pyd", ".dylib"):
        for name in names:
            yield str(module_path.parent / name)
    for name in names:
        yield str(root / "native" / name)
    if is_source:
        for name in names:
            yield str(root / name)


def _get_library():
    global _lib, _lib_attempted
    if _lib_attempted:
        return _lib
    with _lib_lock:
        if _lib_attempted:
            return _lib
        seen = set()
        for candidate in _library_candidates():
            if candidate in seen:
                continue
            seen.add(candidate)
            try:
                _lib = _bind_library(ctypes.CDLL(candidate))
                break
            except (OSError, AttributeError):
                continue
        _lib_attempted = True
        return _lib


def available() -> bool:
    """Return whether the optional native encoder is loadable."""
    return _get_library() is not None


def candidate(first: bytes, size: int) -> bool:
    """Cheap, content-only gate for a large LZMA2 candidate.

    The sample is capped at 64 KiB and uses DEFLATE level 1. It does not
    inspect names, paths, extensions, or known content hashes. The archive
    writer should still compare the returned frame with its ordinary result.
    """
    if (not isinstance(first, (bytes, bytearray, memoryview)) or
            type(size) is not int or not MIN_INPUT <= size <= MAX_INPUT):
        return False
    sample = memoryview(first)[:SAMPLE_SIZE]
    if len(sample) < 4096:
        return False
    sample_bytes = bytes(sample)
    if any(sample_bytes.startswith(signature) for signature in _COMPRESSED_PREFIXES):
        return False
    packed = zlib.compress(sample, 1)
    ratio = len(packed) / len(sample)
    # A very small sample is usually a literal/short-period stream. Existing
    # period/history codecs represent those more compactly without a full frame.
    return SAMPLE_MAX_RATIO <= ratio <= SAMPLE_MIN_RATIO


def _fl2(raw: bytes, workers: int, level: int, dictionary: int, tuning=(), *,
         reset_interval=1) -> bytes | None:
    """Return a dictionary property byte followed by a standard raw LZMA2 stream."""
    if not (0 < len(raw) <= MAX_INPUT and 1 <= workers <= 32 and
            0 < dictionary <= MAX_DICT_SIZE):
        return None
    lib = _get_library()
    if lib is None:
        return None

    # c_char_p pins the immutable bytes object for this call and avoids
    # another raw-sized ctypes buffer; `raw` remains live through compression.
    source = ctypes.c_char_p(raw)
    capacity = lib.FL2_compressBound(len(raw))
    if not capacity or capacity > MAX_INPUT + (1 << 20):
        return None
    destination = ctypes.create_string_buffer(capacity)
    context = lib.FL2_createCCtxMt(workers)
    if not context:
        return None
    try:
        # Fast-LZMA2 parameters: level, dictionary size, reset interval,
        # include the LZMA2 property byte, and disable the optional FL2 xxHash
        # trailer so the stream remains standard liblzma LZMA2.
        parameters = (
            (0, level),
            (3, dictionary),
            (5, reset_interval),
            (16, 0),
            (17, 0),
        )
        for parameter, value in parameters + tuning:
            result = lib.FL2_CCtx_setParameter(context, parameter, value)
            if lib.FL2_isError(result):
                return None
        encoded_size = lib.FL2_compressCCtx(
            context, destination, capacity, source, len(raw), 0)
        if lib.FL2_isError(encoded_size) or not 2 <= encoded_size <= capacity:
            return None
        encoded = ctypes.string_at(destination, encoded_size)
        if encoded[0] > 40 or _dictionary_size(encoded[0]) > dictionary:
            return None
        return encoded
    finally:
        lib.FL2_freeCCtx(context)


def _encode_fast(data: bytes, mode: str, workers: int, *, grouped=False) -> bytes | None:
    """Compress one frame. Grouped ICU records use alternating byte contexts."""
    if not candidate(data, len(data)):
        return None
    level = 1 if mode == "balanced" and len(data) > DICT_SIZE else _MODE_LEVELS[mode]
    dictionary = 2 << 20 if mode == "balanced" and len(data) >= 32 << 20 else DICT_SIZE
    reset_interval = 1
    tuning = ()
    if len(data) >= 16 << 20 and (grouped or (
            mode == "balanced" and data[2:4] == b"\xda\x27" and data[12:16] == b"CmnD")):
        # UTF-16 and aligned indexes have different low and high byte statistics.
        # Keep the full match window for Maximum, and shorter resets in Balanced.
        tuning = ((13, 2), (14, 1), (15, 1))
        if mode == "balanced":
            dictionary = 6 << 20
            tuning = ((9, 8),) + tuning
        elif len(data) > dictionary:
            # Keep related resources across block boundaries. A half-window
            # overlap and deeper search trade parallel restore for density
            # without increasing the decoder's 16 MiB dictionary.
            reset_interval = 0
            tuning += ((4, 8), (9, 96))
    encoded = _fl2(bytes(data), workers, level, dictionary, tuning,
                   reset_interval=reset_interval)
    if encoded is None or len(MAGIC) + len(encoded) >= len(data):
        return None
    return (ICU_MAGIC if grouped else MAGIC) + encoded


def encode(data: bytes, mode: str, workers: int) -> bytes | None:
    """Select a bounded whole-file representation without changing the decoder."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("data must be bytes-like")
    if mode not in _MODE_LEVELS:
        raise ValueError("unsupported compression mode")
    if type(workers) is not int or not 1 <= workers <= 32:
        raise ValueError("workers must be an integer between 1 and 32")

    if not MIN_INPUT <= len(data) <= MAX_INPUT:
        return None
    raw = bytes(data)
    if mode not in ("balanced", "max"):
        return _encode_fast(raw, mode, workers)
    if raw[2:4] == b"\xda\x27" and raw[12:16] == b"CmnD":
        # The quick signature check avoids any ICU parsing for ordinary files.
        # The transform itself validates the complete bounded TOC before use.
        if mode == "balanced" and len(raw) >= 16 << 20:
            from nop_repack import _native
            if hasattr(_native, "encode_planes"):
                packed = _native.encode_planes(raw, workers)
                if packed is not None:
                    return packed
        import nop_icu
        grouped = nop_icu.transform(raw)
        if grouped is not None:
            encoded = _encode_fast(grouped, mode, workers, grouped=True)
            if encoded is not None:
                return encoded
    elif len(raw) <= 8 << 20:
        # Front coding can beat a full LZMA2 dictionary on sorted strings.
        # Only LF-terminated, NUL-free ASCII prefixes need this trial in Max.
        try_lanes = mode == "balanced" or (
            raw.endswith(b"\n") and raw[:4096].isascii() and b"\0" not in raw[:4096])
        if try_lanes and candidate(raw, len(raw)):
            from nop_repack import _native
            if _native is not None:
                lanes = _native.encode_stream(raw)
                if lanes is not None:
                    if mode == "balanced":
                        return lanes
                    plain = _encode_fast(raw, mode, workers)
                    return plain if plain is not None and len(plain) <= len(lanes) else lanes
    return _encode_fast(raw, mode, workers)


def _dictionary_size(property_byte: int) -> int:
    if not 0 <= property_byte <= 40:
        raise ValueError("invalid LZMA2 dictionary property")
    return (2 | (property_byte & 1)) << (property_byte // 2 + 11)


def _decode_part(compressed, size, dictionary_size):
    decoder = lzma.LZMADecompressor(
        format=lzma.FORMAT_RAW,
        filters=[{"id": lzma.FILTER_LZMA2, "dict_size": dictionary_size}],
    )
    try:
        output = decoder.decompress(compressed, max_length=size + 1)
    except (lzma.LZMAError, ValueError) as exc:
        raise ValueError("invalid Fast-LZMA2 data") from exc
    if len(output) != size or not decoder.eof or decoder.unused_data:
        raise ValueError("Fast-LZMA2 frame size, terminator, or trailing data is invalid")
    return output


def _partitions(frame, size):
    """Locate full dictionary/state resets in a large raw LZMA2 frame."""
    start = pos = HEADER_SIZE
    raw = group_raw = 0
    parts = []
    # Keep aggregate dictionary memory within the original 64 MiB bound.
    limit = min(8, (64 << 20) // _dictionary_size(frame[len(MAGIC)]))
    for _ in range(4096):
        if pos >= len(frame):
            break
        control = frame[pos]
        if control == 0:
            if pos + 1 != len(frame) or raw != size:
                break
            return [*parts, (start, pos, group_raw)]
        if pos + 3 > len(frame):
            break
        if (control >= 224 and group_raw >= max(1 << 20, size // limit)
                and len(parts) + 1 < limit):
            parts.append((start, pos, group_raw))
            start, group_raw = pos, 0
        unpacked = (frame[pos+1] << 8) + frame[pos+2] + 1
        if control in (1, 2):
            pos += 3 + unpacked
        elif control >= 128 and pos + 5 <= len(frame):
            unpacked += (control & 31) << 16
            stored = (frame[pos+3] << 8) + frame[pos+4] + 1
            pos += 5 + int(control >= 192) + stored
        else:
            break
        raw += unpacked
        group_raw += unpacked
        if raw > size:
            break
    # The sequential decoder also handles valid streams with many tiny chunks.
    return []


def decode(payload: bytes, size: int) -> bytes:
    """Decode exactly one frame, bounded by the caller's declared raw size."""
    if not isinstance(payload, (bytes, bytearray, memoryview)):
        raise TypeError("payload must be bytes-like")
    if type(size) is not int or not 0 <= size <= MAX_INPUT:
        raise ValueError("invalid raw size")
    frame = bytes(payload)
    if frame.startswith(PLANE_MAGIC):
        from nop_repack import _native
        if not hasattr(_native, "decode_planes"):
            raise ValueError("Resource plane decoder is unavailable")
        return _native.decode_planes(frame, size)
    if frame.startswith(LANE_MAGIC):
        from nop_repack import _native
        if _native is None:
            raise ValueError("Byte-lane decoder is unavailable")
        return _native.decode_stream(frame, size)
    icu_frame = frame.startswith(ICU_MAGIC)
    if (len(frame) <= HEADER_SIZE or len(frame) > size or
            not (icu_frame or frame.startswith(MAGIC))):
        raise ValueError("invalid Fast-LZMA2 frame")
    property_byte = frame[len(MAGIC)]
    dictionary_size = _dictionary_size(property_byte)
    if dictionary_size > MAX_DICT_SIZE:
        raise ValueError("LZMA2 dictionary exceeds the decoder limit")
    if size >= 8 << 20:
        parts = _partitions(frame, size)
        if len(parts) > 1:
            from concurrent.futures import ThreadPoolExecutor
            def expand(part):
                start, end, raw = part
                return _decode_part(frame[start:end] + b"\x00", raw, dictionary_size)
            with ThreadPoolExecutor(max_workers=len(parts)) as pool:
                decoded = b"".join(pool.map(expand, parts))
        else:
            decoded = _decode_part(memoryview(frame)[HEADER_SIZE:], size, dictionary_size)
    else:
        decoded = _decode_part(memoryview(frame)[HEADER_SIZE:], size, dictionary_size)
    if icu_frame:
        import nop_icu
        return nop_icu.restore(decoded)
    return decoded
