// SPDX-License-Identifier: GPL-3.0-only
/* Reversible byte lanes and line-prefix coding for independent NOP streams. */
#include "nop_lanes.h"
#include <brotli/decode.h>
#include <brotli/encode.h>
#include <stdlib.h>
#include <string.h>

#define MAX_BYTES (8u << 20)
#define HEADER 9u
#define LINES 128u

#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__ && defined(__GNUC__)
/* One high bit per byte that can end a valid ASCII run. The first marked
   byte is exact even when subtraction propagates a borrow to later bytes. */
static inline unsigned ascii_span(const uint8_t *p) {
    uint64_t x;
    memcpy(&x, p, 8);
    const uint64_t ones = UINT64_C(0x0101010101010101);
    uint64_t lf = x ^ (ones * 10u);
    uint64_t end = (x | ((x - ones) & ~x) | ((lf - ones) & ~lf)) & (ones << 7);
    return end ? (unsigned)__builtin_ctzll(end) >> 3 : 8;
}
#define NOP_WORD_SCAN 1
#endif

/* Replace each LF by a marker before the line's uncopied suffix. A marker
   records how many bytes of the preceding line are repeated. Only ASCII
   with a final LF qualifies, so suffix bytes never look like markers. */
static size_t prefix_lines(const uint8_t *src, size_t n, uint8_t *dst) {
    if (src[n-1] != '\n') return 0;
    size_t prev = 0, length = 0, pos = 0, out = 0;
    while (pos < n) {
        size_t start = pos, same = 0;
#ifdef NOP_WORD_SCAN
        while (n - pos >= 8) {
            unsigned step = ascii_span(src + pos);
            pos += step;
            if (step != 8) break;
        }
#endif
        while (src[pos] != '\n') {
            if (src[pos] >= 128 || !src[pos]) return 0;
            ++pos;
        }
#ifdef NOP_WORD_SCAN
        if (n - start >= 8) {
            uint64_t a, b;
            memcpy(&a, src + prev, 8);
            memcpy(&b, src + start, 8);
            same = a == b ? 8 : (size_t)__builtin_ctzll(a ^ b) >> 3;
            if (same > length) same = length;
            if (same > pos - start) same = pos - start;
        }
#endif
        while (same < length && same < pos-start && same < 127 &&
               src[prev+same] == src[start+same]) ++same;
        length = pos-start;
        prev = start;
        dst[out++] = (uint8_t)(LINES + same);
#ifdef NOP_WORD_SCAN
        /* The next record overwrites any bytes beyond the actual suffix. */
        if (length-same <= 8 && n - start - same >= 8 && n - out >= 8)
            memcpy(dst+out, src+start+same, 8);
        else
#endif
            memcpy(dst+out, src+start+same, length-same);
        out += length-same;
        ++pos;
        if (pos >= 32768 && out > pos - pos/8) return 0;
    }
    return out;
}

static int restore_lines(const uint8_t *src, size_t n, uint8_t *dst, size_t expected) {
    size_t prev = 0, length = 0, pos = 0, out = 0;
    while (pos < n) {
        if (src[pos] < LINES) return 0;
        unsigned same = src[pos++] - LINES;
        size_t start = pos;
#ifdef NOP_WORD_SCAN
        while (n - pos >= 8) {
            unsigned step = ascii_span(src + pos);
            pos += step;
            if (step != 8) break;
        }
#endif
        while (pos < n && src[pos] < LINES) {
            if (src[pos] == '\n' || !src[pos]) return 0;
            ++pos;
        }
        size_t suffix = pos-start;
        if (same > length || same >= expected-out || suffix >= expected-out-same) return 0;
        memcpy(dst+out, dst+prev, same);
#ifdef NOP_WORD_SCAN
        /* Short suffixes can use a single load. Extra copied bytes are
           overwritten by the line ending and subsequent output. */
        if (suffix <= 8 && n - start >= 8 && expected - out - same >= 8)
            memcpy(dst+out+same, src+start, 8);
        else
#endif
            memcpy(dst+out+same, src+start, suffix);
        prev = out;
        length = same+suffix;
        out += length;
        dst[out++] = '\n';
    }
    return out == expected;
}

static int lane_inflate(const uint8_t *src, size_t size, uint8_t *data, size_t used) {
    if (!size || ((src[0] & 1) && ((src[0] >> 1) & 7) > 5)) return 0;
    BrotliDecoderState *state = BrotliDecoderCreateInstance(NULL, NULL, NULL);
    const uint8_t *input = src;
    size_t left = size, space = used;
    uint8_t *output = data;
    int ok = state && BrotliDecoderDecompressStream(state, &left, &input, &space, &output, NULL)
                     == BROTLI_DECODER_RESULT_SUCCESS && !space && !left;
    if (state) BrotliDecoderDestroyInstance(state);
    return ok;
}

#include "nop_slices.h"

static size_t encode_lanes(const uint8_t *src, size_t size, uint8_t *dst, int effort,
                           unsigned workers) {
    if (!src || !dst || size < (512u << 10) || size > MAX_BYTES) return 0;
    unsigned width = 0;
    size_t used = size;
    uint8_t *work = NULL;
    int tar = !memcmp(src+257, "ustar", 5);
    int universal = !memcmp(src, "\xca\xfe\xba\xbe", 4) &&
                    !src[4] && !src[5] && !src[6] && src[7] >= 2 && src[7] <= 32;
    if (universal) {
        size_t bytes = 0;
#if defined(__APPLE__)
        if (effort == 2)
            bytes = paired_streams(src, size - HEADER - 1, dst+HEADER, size, 0, workers);
#endif
        unsigned kind = bytes ? PAIRED_SLICES : SLICES;
        if (!bytes) bytes = slice_streams(src, size - HEADER - 1, dst+HEADER, size, 0,
                                     effort == 2 ? 4 : effort ? 1 : 6, workers);
        if (bytes) {
            memcpy(dst, "NSB1", 4);
            dst[4] = (uint8_t)kind;
            for (unsigned i=0; i<4; ++i) dst[5+i] = (uint8_t)(size >> (8*i));
            return HEADER+bytes;
        }
    }
    if (tar || universal) {
        width = 1;
    } else {
        work = (uint8_t *)malloc(size);
        if (!work) return 0;
        used = prefix_lines(src, size, work);
        if (used) {
            width = LINES;
        } else {
            width = nop_record_width(src, size);
            if (!width) { free(work); return 0; }
            used = 0;
            for (unsigned j = 0; j < width; ++j)
                for (size_t i = j; i < size; i += width) work[used++] = src[i];
        }
    }
    size_t stored = size - HEADER - 1;
    int quality = effort ? 2 : (width == 1 || width == LINES) ? 6 : 4;
    const uint8_t *input = work ? work : src;
    int ok = 0;
#if defined(__APPLE__)
    /* Large streams can pay for a deeper search with independent encoders.
       Keep the existing single-stream layout and retry normally if a
       segment would exceed its share of the destination buffer. */
    if (effort == 2 && used >= (1u << 20)) {
        /* A narrow, high-entropy column should not displace its
           neighbors from the match table. Search shorter chunks of
           prefix-coded text more thoroughly in parallel. */
        size_t parts = width == LINES ? 8 : 4;
        if (width > 8 && width <= 64 && used / width >= (32u << 10))
            parts = width;
        size_t group = (used + parts - 1) / parts;
        const size_t bytes = encode_segments(input, used, dst + HEADER, stored,
                                             group, parts, workers, 0, (unsigned)group,
                                             tar || width == LINES ? 5 : 4);
        if (bytes) { stored = bytes; ok = 1; }
    }
#endif
    if (!ok) ok = BrotliEncoderCompress(quality, 22, BROTLI_MODE_GENERIC, used,
                                       input, &stored, dst + HEADER);
    free(work);
    if (!ok || !stored || stored >= size - HEADER) return 0;
    memcpy(dst, "NSB1", 4);
    dst[4] = (uint8_t)width;
    for (unsigned i = 0; i < 4; ++i) dst[5+i] = (uint8_t)(used >> (8*i));
    return HEADER + stored;
}

size_t nop_lanes_encode(const uint8_t *src, size_t size, uint8_t *dst) {
    return encode_lanes(src, size, dst, 0, 2);
}

size_t nop_lanes_speed(const uint8_t *src, size_t size, uint8_t *dst,
                       unsigned workers, int hybrid) {
    return workers ? encode_lanes(src, size, dst, hybrid ? 2 : 1, workers) : 0;
}

size_t nop_lanes_quick(const uint8_t *src, size_t size, uint8_t *dst) {
    return nop_lanes_speed(src, size, dst, 2, 0);
}

/* A longer search on interleaved executable slices recovers shared code
   across subtypes. Keep the short search on independent record lanes. */
size_t nop_lanes_hybrid(const uint8_t *src, size_t size, uint8_t *dst) {
    return nop_lanes_speed(src, size, dst, 8, 1);
}

int nop_lanes_decode(const uint8_t *src, size_t size, uint8_t *dst, size_t expected) {
    if (!src || !dst || size <= HEADER || size > expected ||
        expected > MAX_BYTES || memcmp(src, "NSB1", 4)) return 0;
    unsigned width = src[4];
    size_t used = 0;
    for (unsigned i = 0; i < 4; ++i) used |= (size_t)src[5+i] << (8*i);
    if (width == PAIRED_SLICES)
        return used == expected && paired_streams(src+HEADER, size-HEADER, dst, expected, 1, 8) == expected;
    if (width == SLICES)
        return used == expected && slice_streams(src+HEADER, size-HEADER, dst, expected, 1, 0, 2) == expected;
    if (!used || used > expected || (width != LINES &&
        (!width || width > 64 || used != expected))) return 0;
    uint8_t *data = width == 1 ? dst : (uint8_t *)malloc(used);
    if (!data) return 0;
    int ok = lane_inflate(src + HEADER, size - HEADER, data, used);
    if (ok && width == LINES) {
        ok = restore_lines(data, used, dst, expected);
    } else if (ok && width > 1) {
        size_t pos = 0;
        for (unsigned j = 0; j < width; ++j)
            for (size_t i = j; i < expected; i += width) dst[i] = data[pos++];
    }
    if (data != dst) free(data);
    return ok;
}
