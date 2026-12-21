// SPDX-License-Identifier: GPL-3.0-only
#ifndef NOP_JPEG_MODE_H
#define NOP_JPEG_MODE_H

#include <stddef.h>
#include <stdint.h>

/* Progressive scans share refinement state. Balanced can restore their
   original entropy-coded bytes directly instead of decoding coefficients. */
static inline int nop_large_progressive_jpeg(const uint8_t *data, size_t available,
                                             size_t file_size) {
    if (!data || file_size < (1u << 20) || available < 4 ||
        data[0] != 255 || data[1] != 216) return 0;
    size_t limit = available < 65536 ? available : 65536;
    for (size_t offset = 2; offset + 4 <= limit;) {
        if (data[offset] != 255) return 0;
        unsigned marker = data[offset + 1];
        unsigned length = ((unsigned)data[offset + 2] << 8) | data[offset + 3];
        if (length < 2 || length > limit - offset - 2) return 0;
        if (marker == 0xc2) return length >= 11;
        if (marker == 0xc0 || marker == 0xda || marker == 0xd9) return 0;
        offset += 2 + length;
    }
    return 0;
}
#endif
