// SPDX-License-Identifier: GPL-3.0-only
#ifndef NOP_ICU_PLANES_H
#define NOP_ICU_PLANES_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif

/* The caller owns distinct, full-length input and output buffers. */
size_t nop_planes_encode(const uint8_t *src, size_t size, uint8_t *dst, unsigned workers);
size_t nop_planes_quick(const uint8_t *src, size_t size, uint8_t *dst, unsigned workers);
size_t nop_planes_hybrid(const uint8_t *src, size_t size, uint8_t *dst, unsigned workers);
int nop_planes_decode(const uint8_t *src, size_t stored, uint8_t *dst, size_t size);

#ifdef __cplusplus
}
#endif
#endif
