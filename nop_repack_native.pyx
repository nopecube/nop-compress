# SPDX-License-Identifier: GPL-3.0-only
# cython: language_level=3
# distutils: language = c++

from cpython.bytes cimport PyBytes_FromStringAndSize
from libc.stdint cimport uint8_t
from libc.stddef cimport size_t
from libcpp.vector cimport vector

cdef extern from "nop_jpeg_fast.h" nogil:
    size_t nop_jpeg_fast_deflate(const uint8_t*, size_t, uint8_t*) noexcept
    size_t nop_jpeg_escape_pack(const uint8_t*, size_t, uint8_t*) noexcept


def encode_jpeg_escapes(bytes data):
    """Return an NJE1 block only if its exception map pays for itself."""
    cdef size_t size = len(data), stored
    if size < 4096 or size > (1 << 20):
        return None
    cdef bytes out = PyBytes_FromStringAndSize(NULL, size)
    cdef uint8_t* dst = <uint8_t*><char*>out
    cdef const uint8_t* src = data
    with nogil:
        stored = nop_jpeg_escape_pack(src, size, dst)
    return out[:stored] if 0 < stored < size else None


def encode_jpeg_runs(bytes data):
    """Try a bounded zlib block for repeated bytes inside a JPEG scan."""
    cdef size_t size = len(data), stored
    if not size or size > (1 << 20):
        return None
    cdef bytes out = PyBytes_FromStringAndSize(NULL, size)
    cdef uint8_t* dst = <uint8_t*><char*>out
    cdef const uint8_t* src = data
    with nogil:
        stored = nop_jpeg_fast_deflate(src, size, dst)
    return out[:stored] if 0 < stored < size else None


cdef extern from "nop_brunsli_bridge.h" nogil:
    int nr_encode_auto(const uint8_t* data, size_t size, size_t max_output, unsigned workers,
                  uint8_t** output, size_t* output_size) noexcept
    int nr_encode_dct(const uint8_t* data, size_t size, size_t max_output, unsigned workers,
                  uint8_t** output, size_t* output_size) noexcept
    int nr_decode(const uint8_t* data, size_t size, size_t expected_size,
                  size_t max_input, size_t max_peak, uint8_t** output,
                  size_t* output_size) noexcept
    size_t nr_estimate(const uint8_t* data, size_t size) noexcept
    void nr_free(void* data) noexcept


def encode(bytes data, size_t max_output, unsigned workers=4):
    return _pack_jpeg(data, max_output, workers, False)


def encode_dct(bytes data, size_t max_output, unsigned workers=6):
    return _pack_jpeg(data, max_output, workers, True)


cdef _pack_jpeg(bytes data, size_t max_output, unsigned workers, bint dct):
    cdef uint8_t* output = NULL
    cdef size_t output_size = 0
    cdef bytes result
    cdef int ok
    if not data or max_output == 0:
        return None
    cdef const uint8_t* source = data
    cdef size_t size = len(data)
    with nogil:
        if dct:
            ok = nr_encode_dct(source, size, max_output, workers, &output, &output_size)
        else:
            ok = nr_encode_auto(source, size, max_output, workers, &output, &output_size)
    if not ok or output == NULL:
        return None
    try:
        result = PyBytes_FromStringAndSize(<const char*>output, output_size)
    finally:
        nr_free(output)
    return result


def decode(bytes data, size_t expected_size, size_t max_peak):
    cdef uint8_t* output = NULL
    cdef size_t output_size = 0
    cdef bytes result
    cdef int ok
    if not data or expected_size == 0 or max_peak == 0:
        raise ValueError("invalid JPEG decode limits")
    cdef const uint8_t* source = data
    cdef size_t size = len(data)
    with nogil:
        ok = nr_decode(source, size, expected_size, 64 << 20, max_peak, &output, &output_size)
    if not ok or output == NULL:
        raise ValueError("invalid or oversized JPEG payload")
    try:
        result = PyBytes_FromStringAndSize(<const char*>output, output_size)
    finally:
        nr_free(output)
    return result


def estimate(bytes data):
    return nr_estimate(<const uint8_t*>data, len(data))


cdef extern from "brotli/encode.h" nogil:
    ctypedef enum BrotliEncoderMode:
        BROTLI_MODE_GENERIC
    int BrotliEncoderCompress(int quality, int lgwin, BrotliEncoderMode mode,
                              size_t input_size, const uint8_t* input_buffer,
                              size_t* encoded_size, uint8_t* encoded_buffer) noexcept


cdef extern from "brotli/decode.h" nogil:
    ctypedef struct BrotliDecoderState:
        pass
    ctypedef enum BrotliDecoderResult:
        BROTLI_DECODER_RESULT_SUCCESS
    BrotliDecoderState* BrotliDecoderCreateInstance(void*, void*, void*) noexcept
    void BrotliDecoderDestroyInstance(BrotliDecoderState*) noexcept
    BrotliDecoderResult BrotliDecoderDecompressStream(
        BrotliDecoderState*, size_t*, const uint8_t**, size_t*, uint8_t**, size_t*) noexcept


def encode_lane(bytes data, bint coordinates=False):
    """Give large coordinate planes a longer match window. Discard expansions."""
    cdef int quality = 6 if coordinates else 4
    cdef int lgwin = 22 if coordinates else 20
    cdef size_t size = len(data), stored = size
    if not size or size > 64 << 20:
        return None
    cdef bytes scratch = PyBytes_FromStringAndSize(NULL, size)
    cdef uint8_t* output = <uint8_t*><char*>scratch
    cdef const uint8_t* source = data
    cdef int ok
    with nogil:
        ok = BrotliEncoderCompress(quality, lgwin, BROTLI_MODE_GENERIC, size, source, &stored, output)
    return scratch[:stored] if ok and stored < size else None


def decode_lane(bytes payload, size_t size):
    if not (0 < size <= 64 << 20) or not payload or len(payload) > 64 << 20:
        raise ValueError("Invalid Brotli lane dimensions")
    cdef bytes output = PyBytes_FromStringAndSize(NULL, size)
    cdef const uint8_t* source = payload
    cdef uint8_t* target = <uint8_t*><char*>output
    cdef size_t available_in = len(payload), available_out = size
    cdef BrotliDecoderState* state = BrotliDecoderCreateInstance(NULL, NULL, NULL)
    cdef BrotliDecoderResult status
    if state == NULL:
        raise MemoryError()
    with nogil:
        status = BrotliDecoderDecompressStream(state, &available_in, &source,
                                               &available_out, &target, NULL)
        BrotliDecoderDestroyInstance(state)
    if status != BROTLI_DECODER_RESULT_SUCCESS or available_in or available_out:
        raise ValueError("Invalid Brotli lane length or terminator")
    return output

cdef extern from "nop_jpeg_mode.h":
    int nop_large_progressive_jpeg(const uint8_t*, size_t, size_t) noexcept


def large_progressive(bytes prefix, size_t size):
    return bool(nop_large_progressive_jpeg(<const uint8_t*>prefix, len(prefix), size))


cdef extern from "nop_lanes.h" nogil:
    size_t nop_lanes_encode(const uint8_t*, size_t, uint8_t*) noexcept
    size_t nop_lanes_speed(const uint8_t*, size_t, uint8_t*, unsigned, int) noexcept
    int nop_lanes_decode(const uint8_t*, size_t, uint8_t*, size_t) noexcept


def encode_stream(bytes data):
    cdef size_t size = len(data), stored
    if not (512 << 10) <= size <= (8 << 20):
        return None
    cdef bytes out = PyBytes_FromStringAndSize(NULL, size)
    cdef const uint8_t* src = data
    cdef uint8_t* dst = <uint8_t*><char*>out
    with nogil:
        stored = nop_lanes_encode(src, size, dst)
    return out[:stored] if stored else None


def decode_stream(bytes payload, size_t expected):
    cdef size_t size = len(payload)
    if not 9 < size <= expected <= (8 << 20):
        raise ValueError("Invalid byte-lane dimensions")
    cdef bytes out = PyBytes_FromStringAndSize(NULL, expected)
    cdef const uint8_t* src = payload
    cdef uint8_t* dst = <uint8_t*><char*>out
    cdef int ok
    with nogil:
        ok = nop_lanes_decode(src, size, dst, expected)
    if not ok:
        raise ValueError("Invalid byte-lane data or terminator")
    return out

# The optional direct decoder uses the system liblzma on Darwin. Other
# platforms continue to decode the same lanes through the portable reader.
cdef extern from * nogil:
    """
    #include <vector>
    #if defined(__APPLE__)
    #include "nop_font_decode.h"
    #else
    static int nop_font_decode(const uint8_t*, size_t, uint8_t*, size_t) { return 0; }
    static size_t nop_font_quick(const uint8_t*, size_t, uint8_t*, unsigned) { return 0; }
    static size_t nop_font_hybrid(const uint8_t*, size_t, uint8_t*, unsigned) { return 0; }
    static bool nop_font_split(const uint8_t*, size_t, size_t, size_t,
                               std::vector<uint8_t>*) { return false; }
    #endif
    """
    int nop_font_decode(const uint8_t*, size_t, uint8_t*, size_t) noexcept
    size_t nop_font_quick(const uint8_t*, size_t, uint8_t*, unsigned) noexcept
    size_t nop_font_hybrid(const uint8_t*, size_t, uint8_t*, unsigned) noexcept
    bint nop_font_split(const uint8_t*, size_t, size_t, size_t,
                        vector[uint8_t]*) except +


def split_font(bytes data, size_t start, size_t length):
    """Split glyph and PUSH fields outside the GIL into the method-16 lanes."""
    cdef size_t size = len(data)
    cdef const uint8_t* src = data
    cdef vector[uint8_t] lanes[14]
    cdef bint ok
    cdef unsigned i
    with nogil:
        ok = nop_font_split(src, size, start, length, lanes)
    if not ok:
        return None
    return [PyBytes_FromStringAndSize(<const char*>lanes[i].data(), lanes[i].size())
            for i in range(14)]


def encode_font_fast(bytes data, unsigned workers):
    return _speed_font(data, workers, False)


def encode_font_hybrid(bytes data, unsigned workers):
    return _speed_font(data, workers, True)


cdef object _speed_font(bytes data, unsigned workers, bint hybrid):
    """Return an ordinary method-16 payload or decline the native fast path."""
    cdef size_t size = len(data), stored
    if not (256 << 10) <= size <= (32 << 20) or not workers:
        return None
    cdef bytes out = PyBytes_FromStringAndSize(NULL, size)
    cdef uint8_t* dst = <uint8_t*><char*>out
    cdef const uint8_t* src = data
    with nogil:
        stored = nop_font_hybrid(src, size, dst, workers) if hybrid else nop_font_quick(src, size, dst, workers)
    return out[:stored] if 0 < stored < size else None


def decode_font(bytes data, size_t size):
    cdef size_t stored = len(data)
    cdef int ok
    if not 120 <= stored <= size <= (32 << 20):
        return None
    cdef bytes out = PyBytes_FromStringAndSize(NULL, size)
    cdef uint8_t* dst = <uint8_t*><char*>out
    cdef const uint8_t* src = data
    with nogil:
        ok = nop_font_decode(src, stored, dst, size)
    return out if ok else None


cdef extern from "nop_icu_planes.h" nogil:
    size_t nop_planes_encode(const uint8_t*, size_t, uint8_t*, unsigned) noexcept
    size_t nop_planes_quick(const uint8_t*, size_t, uint8_t*, unsigned) noexcept
    size_t nop_planes_hybrid(const uint8_t*, size_t, uint8_t*, unsigned) noexcept
    int nop_planes_decode(const uint8_t*, size_t, uint8_t*, size_t) noexcept


def encode_stream_fast(bytes data, unsigned workers):
    return _speed_stream(data, workers, False)


def encode_stream_hybrid(bytes data, unsigned workers):
    return _speed_stream(data, workers, True)


cdef object _speed_stream(bytes data, unsigned workers, bint hybrid):
    cdef size_t size = len(data), stored
    if not workers or not ((512 << 10) <= size <= (8 << 20) or
                           (16 << 20) <= size <= (64 << 20)):
        return None
    cdef bytes out = PyBytes_FromStringAndSize(NULL, size)
    cdef const uint8_t* src = data
    cdef uint8_t* dst = <uint8_t*><char*>out
    with nogil:
        if size <= (8 << 20):
            stored = nop_lanes_speed(src, size, dst, workers, hybrid)
        elif hybrid:
            stored = nop_planes_hybrid(src, size, dst, workers)
        else:
            stored = nop_planes_quick(src, size, dst, workers)
    return out[:stored] if stored else None


def encode_planes(bytes data, unsigned workers):
    cdef size_t size = len(data), stored
    if not (16 << 20) <= size <= (64 << 20) or not workers:
        return None
    cdef bytes out = PyBytes_FromStringAndSize(NULL, size)
    cdef const uint8_t* src = data
    cdef uint8_t* dst = <uint8_t*><char*>out
    with nogil:
        stored = nop_planes_encode(src, size, dst, workers)
    return out[:stored] if stored else None


def decode_planes(bytes payload, size_t expected):
    cdef size_t size = len(payload)
    if not (16 << 20) <= expected <= (64 << 20) or not 12 <= size < expected:
        raise ValueError("Invalid resource plane dimensions")
    cdef bytes out = PyBytes_FromStringAndSize(NULL, expected)
    cdef const uint8_t* src = payload
    cdef uint8_t* dst = <uint8_t*><char*>out
    cdef int ok
    with nogil:
        ok = nop_planes_decode(src, size, dst, expected)
    if not ok:
        raise ValueError("Invalid resource plane offsets, lengths or data")
    return out
