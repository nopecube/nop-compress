// SPDX-License-Identifier: GPL-3.0-only
#ifndef NOP_LANES_H
#define NOP_LANES_H
#include <stddef.h>
#include <stdint.h>

/* A strong, narrow peak in the byte agreement histogram suggests
   fixed-width records. Ignore ties from integer multiples of a stride. */
static inline unsigned nop_record_width(const uint8_t *data, size_t size) {
    if (size < 4096) return 0;
    unsigned best = 0, score = 0, second = 0;
    for (unsigned w = 1; w <= 64; ++w) {
        unsigned hits = 0;
        for (unsigned i = 64; i < 4096; ++i) hits += data[i] == data[i-w];
        if (hits > score && (!best || w % best || hits > score + 100)) {
            second = score;
            score = hits;
            best = w;
        } else if (best && w % best && hits > second) {
            second = hits;
        }
    }
    return best >= 2 && score >= 560 && score > second + 240 ? best : 0;
}

#ifdef __cplusplus
extern "C" {
#endif
/* Caller provides exactly size bytes of destination storage for encode,
   or expected bytes for decode. The two buffers may not overlap. */
size_t nop_lanes_encode(const uint8_t *src, size_t size, uint8_t *dst);
size_t nop_lanes_speed(const uint8_t *src, size_t size, uint8_t *dst,
                       unsigned workers, int hybrid);
size_t nop_lanes_quick(const uint8_t *src, size_t size, uint8_t *dst);
size_t nop_lanes_hybrid(const uint8_t *src, size_t size, uint8_t *dst);
int nop_lanes_decode(const uint8_t *src, size_t size, uint8_t *dst, size_t expected);
#ifdef __cplusplus
}
#endif
#endif
