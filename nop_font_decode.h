// SPDX-License-Identifier: GPL-3.0-only
#ifndef NOP_FONT_DECODE_H
#define NOP_FONT_DECODE_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
#include <vector>

// The caller supplies fourteen empty lanes. Failure leaves them unspecified.
bool nop_font_split(const uint8_t* data, size_t size, size_t start, size_t length,
                    std::vector<uint8_t>* lanes);

extern "C" {
#endif

/* Decode a method-16 payload into an independent, expected-byte buffer.
   On failure the caller must discard the buffer. The full reader handles
   files over the native decoder's 32 MiB workspace threshold. */
int nop_font_decode(const uint8_t *data, size_t stored, uint8_t *dst, size_t expected);

/* dst has size bytes and does not overlap data. Zero means use the fallback. */
size_t nop_font_quick(const uint8_t *data, size_t size, uint8_t *dst, unsigned workers);
size_t nop_font_hybrid(const uint8_t *data, size_t size, uint8_t *dst, unsigned workers);

#ifdef __cplusplus
}
#endif
#endif
