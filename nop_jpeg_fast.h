// SPDX-License-Identifier: GPL-3.0-only
#ifndef NOP_JPEG_FAST_H
#define NOP_JPEG_FAST_H

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#if defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
#endif

/* Repeated MCU patterns in flat regions can survive JPEG entropy coding.
 * Probe sparsely for short periods. Ordinary entropy data becomes stored
 * DEFLATE blocks, so the exact input needs no JPEG parsing or transcoding. */
static inline int nop_jpeg_probe(const uint8_t *p) {
#if defined(__aarch64__) && defined(__ARM_NEON)
    uint8x16_t v = vdupq_n_u8(*p);
    uint8x16_t w = vdupq_n_u8(p[1]);
    uint8x16_t lo = vandq_u8(vceqq_u8(vld1q_u8(p - 32), v), vceqq_u8(vld1q_u8(p - 31), w));
    uint8x16_t hi = vandq_u8(vceqq_u8(vld1q_u8(p - 16), v), vceqq_u8(vld1q_u8(p - 15), w));
    return vmaxvq_u8(vorrq_u8(lo, hi));
#else
    return memchr(p - 32, *p, 32) != NULL;
#endif
}

static inline unsigned nop_jpeg_flip(unsigned x, unsigned bits) {
    x = ((x & 0x55u) << 1) | ((x >> 1) & 0x55u);
    x = ((x & 0x33u) << 2) | ((x >> 2) & 0x33u);
    return (((x & 15u) << 4) | (x >> 4)) >> (8 - bits);
}

/* Encode a single run as fixed Huffman matches. End the block and
 * leave the following stored-block header packed into the same byte. */
static inline size_t nop_jpeg_matches(uint8_t *out, size_t cap, size_t len,
                                      unsigned distance) {
    static const unsigned base[] = {3,4,5,6,7,8,9,10,11,13,15,17,19,23,27,31,
                                    35,43,51,59,67,83,99,115,131,163,195,227,258};
    static const unsigned db[] = {1,2,3,4,5,7,9,13,17,25};
    unsigned d = 9;
    while (db[d] > distance) --d;
    unsigned extra = d < 4 ? 0 : d / 2 - 1;
    unsigned dc = nop_jpeg_flip(d, 5) | ((distance - db[d]) << 5);
    size_t used = 0;
    unsigned acc = 2, count = 3;
    while (len) {
        unsigned take = len > 258 ? (len < 261 ? 255 : 258) : (unsigned)len;
        len -= take;
        unsigned c = 28;
        while (base[c] > take) --c;
        unsigned bits = c < 8 || c == 28 ? 0 : c / 4 - 1;
        unsigned width = c < 23 ? 7 : 8;
        unsigned lc = nop_jpeg_flip(c < 23 ? 1 + c : 169 + c, width);
        acc |= lc << count;
        count += width;
        acc |= (take - base[c]) << count;
        count += bits;
        acc |= dc << count;
        count += 5 + extra;
        while (count >= 8) {
            if (used == cap) return 0;
            out[used++] = (uint8_t)acc;
            count -= 8;
            acc >>= 8;
        }
    }
    for (unsigned k = 0; k < count + 10; k += 8) {
        if (used == cap) return 0;
        out[used++] = (uint8_t)(acc >> k);
    }
    return used;
}

/* Independent partial sums keep the checksum vectorizable. Reduce at most
 * every 5504 bytes so neither accumulator can overflow a uint32_t. */
static inline uint32_t nop_jpeg_adler(const uint8_t *p, size_t n) {
    uint32_t a = 1, b = 0;
    while (n) {
        size_t run = n < 5504 ? n : 5504;
        n -= run;
#if defined(__aarch64__) && defined(__ARM_NEON) && defined(__ARM_FEATURE_DOTPROD)
        /* For each 64-byte group, sum the bytes and their contributions
         * to b. Keep the running sums in lanes until the modulus step. */
        const uint8x16_t w = {16,15,14,13,12,11,10,9,8,7,6,5,4,3,2,1};
        const uint8x16_t ones = vdupq_n_u8(1);
        uint32x4_t sums = vdupq_n_u32(0), weighted = vdupq_n_u32(0);
        uint32x4_t prior = vdupq_n_u32(0);
        b += (uint32_t)(run & ~(size_t)63) * a;
        while (run >= 64) {
            prior = vaddq_u32(prior, sums);
            for (unsigned i = 0; i < 64; i += 16) {
                const uint8x16_t block = vld1q_u8(p + i);
                sums = vdotq_u32(sums, block, ones);
                weighted = vdotq_u32(weighted, block, vaddq_u8(w, vdupq_n_u8(48 - i)));
            }
            p += 64;
            run -= 64;
        }
        b += vaddvq_u32(vaddq_u32(weighted, vshlq_n_u32(prior, 6)));
        a += vaddvq_u32(sums);
#else
        while (run >= 64) {
            uint32_t sum = 0, weighted = 0;
            for (unsigned i = 0; i < 64; ++i) {
                sum += p[i];
                weighted += (64 - i) * p[i];
            }
            b += 64 * a + weighted;
            a += sum;
            p += 64;
            run -= 64;
        }
#endif
        while (run--) { a += *p++; b += a; }
        a %= 65521; b %= 65521;
    }
    return b << 16 | a;
}

#if defined(__APPLE__)
#include <zlib.h>

/* Bit frequencies can be skewed even where the JPEG
 * encoder left no short repeating period. Sample a bounded prefix and
 * hand only the skewed part to the system DEFLATE encoder. */
static inline size_t nop_jpeg_skew(const uint8_t *p, size_t n) {
    size_t size = 0;
    while (size < (64u << 10) && n - size >= 32768) {
        unsigned ones = 0;
        for (size_t i = 0; i < 32768; i += 1024) {
            const uint8_t *q = p + size + i;
#if defined(__aarch64__) && defined(__ARM_NEON)
            ones += vaddlvq_u8(vaddq_u8(vcntq_u8(vld1q_u8(q)), vcntq_u8(vld1q_u8(q + 16))));
#else
            for (unsigned j = 0; j < 32; ++j)
                ones += (unsigned)__builtin_popcount(q[j]);
#endif
        }
        /* Leave nearly constant data to the short-period search. */
        const unsigned bits = 1024 * 8;
        if (ones < bits / 5 || ones > bits * 4 / 5 ||
            (ones >= bits * 2 / 5 && ones <= bits * 3 / 5)) break;
        size += 32768;
    }
    return size;
}

static inline size_t nop_jpeg_prefix(const uint8_t *data, size_t size, uint8_t *dst) {
    z_stream z;
    memset(&z, 0, sizeof(z));
    if (deflateInit2(&z, Z_BEST_SPEED, Z_DEFLATED, -15, 8, Z_DEFAULT_STRATEGY) != Z_OK)
        return 0;
    /* Leave room for block headers and checksums. A sync flush emits an
     * empty stored block and byte-aligns the next raw DEFLATE block. */
    z.next_in = (Bytef *)data;
    z.avail_in = (uInt)size;
    z.next_out = dst;
    z.avail_out = (uInt)size - 512;
    size_t stored = 0;
    if (deflate(&z, Z_SYNC_FLUSH) == Z_OK && !z.avail_in && z.avail_out)
        stored = z.total_out;
    deflateEnd(&z);
    return stored;
}
#endif

/* 'out' is a distinct n-byte buffer. Return zero to keep the raw frame. */
static inline size_t nop_jpeg_deflate_runs(const uint8_t *data, size_t n, uint8_t *out,
                                            size_t markers) {
    if (!data || !out || n < 256 || n > (1u << 20)) return 0;
    size_t pos = 0, used = 2, probe = 32;
    int header = 0;
    out[0] = 0x78; out[1] = 1;
#if defined(__APPLE__)
    size_t prefix = nop_jpeg_skew(data, n);
    /* A scan with frequent restart markers may have compactible tables and
     * a skewed first scan even when the full-block sample is inconclusive. */
    if (markers >= 32 && n >= 65536) prefix = 65536;
    if (prefix) {
        size_t stored = nop_jpeg_prefix(data, prefix, out + used);
        if (stored) {
            used += stored;
            pos = prefix;
            probe = pos + 8;
        }
    }
#else
    (void)markers; /* Only the Darwin prefix encoder uses the marker count. */
#endif
    for (;;) {
        size_t start = n, end = n;
        unsigned distance = 0;
        /* Flat regions often contain several short repetitions in a row.
         * Tighten the spacing for the next 64 KiB after a match and spend
         * fewer probes on the noisy parts of the scan. */
        for (; probe + 8 <= n; probe += (pos && probe - pos < 65536 ? 12 : 64)) {
            const uint8_t *p = data + probe;
            if (!nop_jpeg_probe(p)) continue;
            for (unsigned d = 1; d <= 32; ++d) {
                if (memcmp(p - d, p, 8)) continue;
                size_t lo = probe, hi = probe + 8;
                while (lo > pos && lo > d && data[lo-1] == data[lo-d-1]) --lo;
                while (hi < n && data[hi] == data[hi-d]) ++hi;
                if (hi - lo >= 16) { start = lo; end = hi; distance = d; break; }
            }
            if (distance) break;
        }
        if (!distance && !pos) return 0;
        do {
            size_t k = start - pos;
            if (k > 65535) k = 65535;
            if (used + 5 + k > n) return 0;
            if (!header) out[used++] = 0;
            header = 0;
            out[used++] = (uint8_t)k; out[used++] = (uint8_t)(k >> 8);
            out[used++] = (uint8_t)~k; out[used++] = (uint8_t)(~k >> 8);
            memcpy(out + used, data + pos, k);
            used += k;
            pos += k;
        } while (pos < start);
        if (!distance) break;
        size_t k = nop_jpeg_matches(out + used, n - used, end - start,
                                    distance);
        if (!k) return 0;
        header = 1;
        used += k;
        pos = end;
        probe = end + 8;
    }
    if (n - used < 137) return 0;
    /* Finish with an empty final stored block. */
    out[used++] = 1; out[used++] = 0; out[used++] = 0;
    out[used++] = 255; out[used++] = 255;
    uint32_t ad = nop_jpeg_adler(data, n);
    for (int k = 24; k >= 0; k -= 8) out[used++] = (uint8_t)(ad >> k);
    return used;
}

static inline size_t nop_jpeg_fast_deflate(const uint8_t *data, size_t n, uint8_t *out) {
    return nop_jpeg_deflate_runs(data, n, out, 0);
}

static inline void nop_jpeg_put32(uint8_t *dst, size_t value) {
    for (unsigned i = 0; i < 4; ++i) dst[i] = (uint8_t)(value >> (8 * i));
}

/* Copy the bytes before the next FF. When the buffers overlap, dst must
 * precede src. Load each full vector group before storing any of it. */
static inline size_t nop_jpeg_copy_span(uint8_t *dst, const uint8_t *src, size_t n) {
    size_t i = 0;
#if defined(__aarch64__) && defined(__ARM_NEON)
    while (n - i >= 64) {
        uint8x16x4_t group = vld1q_u8_x4(src + i);
        uint8x16_t lo = vmaxq_u8(group.val[0], group.val[1]);
        uint8x16_t hi = vmaxq_u8(group.val[2], group.val[3]);
        if (vmaxvq_u8(vmaxq_u8(lo, hi)) == 255) break;
        vst1q_u8_x4(dst + i, group);
        i += 64;
    }
#endif
    if (i < n) {
        const uint8_t *ff = (const uint8_t *)memchr(src + i, 255, n - i);
        size_t end = ff ? (size_t)(ff - src) : n;
        memmove(dst + i, src + i, end - i);
        i = end;
    }
    return i;
}

/* NJE1 operates on independent blocks. Omit a zero after FF, and record the
 * compacted offsets of exceptions (markers, metadata and a trailing FF).
 * The model never needs to interpret a JPEG scan or even trust its header.
 * A common run can now span stuffing, e.g. if its period changes on the wire.
 * out is n bytes, disjoint from data. Zero selects the old block encoder. */
static inline size_t nop_jpeg_escape_pack(const uint8_t *data, size_t n, uint8_t *out) {
    if (!data || !out || n < 4096 || n > (1u << 20)) return 0;
    uint8_t *plain = (uint8_t *)malloc(n);
    if (!plain) return 0;
    size_t src = 0, used = 0, count = 0, result = 0;
    while (src < n) {
        size_t span = nop_jpeg_copy_span(plain + used, data + src, n - src);
        used += span;
        src += span;
        if (src == n) break;
        ++src;
        plain[used++] = 255;
        if (src < n && !data[src]) {
            ++src;
        } else {
            if (count == 1024 || 14 + 4 * count > n) goto done;
            nop_jpeg_put32(out + 10 + 4 * count++, used - 1);
        }
    }
    {
        size_t header = 10 + 4 * count;
        /* Also reserves the full worst-case write capacity for DEFLATE. */
        if (n - used < header + 128) goto done;
        memcpy(out, "NJE1", 4);
        nop_jpeg_put32(out + 4, used);
        out[8] = (uint8_t)count;
        out[9] = (uint8_t)(count >> 8);
        size_t packed = nop_jpeg_deflate_runs(plain, used, out + header, count);
        if (!packed) memcpy(out + header, plain, used);
        result = header + (packed ? packed : used);
    }
done:
    free(plain);
    return result;
}
#endif
