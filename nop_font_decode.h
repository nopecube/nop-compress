// SPDX-License-Identifier: GPL-3.0-only
#ifndef NOP_FONT_DECODE_H
#define NOP_FONT_DECODE_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Decode a method-16 payload into an independent, expected-byte buffer.
   On failure the caller must discard the buffer. The full reader handles
   files over the native decoder's 32 MiB workspace threshold. */
int nop_font_decode(const uint8_t *data, size_t stored, uint8_t *dst, size_t expected);

#ifdef __cplusplus
}
#endif
#endif
