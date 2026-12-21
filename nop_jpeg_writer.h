// SPDX-License-Identifier: GPL-3.0-only
// Included inside the validated Brunsli JPEG writer translation unit on
// little-endian arm64. Keep its original bit writer, stuffing, restart,
// padding and extra-zero-run semantics. Only sequential blocks use this path.
#ifndef NOP_JPEG_WRITER_H
#define NOP_JPEG_WRITER_H

// Pack the 63 AC occupancy flags in zigzag order. Saturating 16-bit to
// 8-bit narrows only the zero test. Magnitudes still use the original DCT.
static inline uint64_t NopAcMask(const coeff_t* coeffs) {
  uint8x16x4_t packed;
  for (int i = 0; i < 4; ++i) {
    const coeff_t* pair = coeffs + 16 * i;
    const int8x16_t values = vqmovn_high_s16(vqmovn_s16(vld1q_s16(pair)),
                                             vld1q_s16(pair + 8));
    packed.val[i] = vmvnq_u8(vceqzq_s8(values));
  }
  alignas(16) static constexpr uint8_t order[] = {
      0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5,
      12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
      35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51,
      58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63,
  };
  const uint8x16_t weights = {1, 2, 4, 8, 16, 32, 64, 128,
                             1, 2, 4, 8, 16, 32, 64, 128};
  uint8x16_t m[4];
  for (int i = 0; i < 4; ++i)
    m[i] = vandq_u8(weights, vqtbl4q_u8(packed, vld1q_u8(order + 16 * i)));
  const auto a = vpaddq_u8(m[0], m[1]);
  const auto b = vpaddq_u8(m[2], m[3]);
  const auto s = vpaddq_u8(a, b);
  return vgetq_lane_u64(vreinterpretq_u64_u8(vpaddq_u8(s, s)), 0) & ~uint64_t(1);
}

// Fuse the Huffman symbol and amplitude when both fit in the reservoir.
// A missing Huffman entry must fail even when the amplitude is non-empty.
static inline bool NopWriteCoeff(BitWriter* bw, const HuffmanCodeTable& table,
                                 unsigned run, int value) {
  const unsigned n = value ? Log2FloorNonZero(std::abs(value)) + 1 : 0;
  const unsigned symbol = run * 16 + n;
  if (symbol >= 256 || !table.depth[symbol]) return false;
  const uint32_t magnitude = uint32_t(value - (value < 0)) & ((1u << n) - 1);
  const int bits = table.depth[symbol] + n;
  if (bits <= bw->put_bits) {
    WriteBits(bw, bits, (uint64_t(table.code[symbol]) << n) | magnitude);
  } else {
    WriteBits(bw, table.depth[symbol], table.code[symbol]);
    WriteBits(bw, n, magnitude);
  }
  return true;
}

static inline bool NopDCTBlock(const coeff_t* coeffs, const HuffmanCodeTable& dc,
                              const HuffmanCodeTable& ac, int extra,
                              coeff_t* last, BitWriter* bw) {
  uint64_t mask = NopAcMask(coeffs);
  if (!NopWriteCoeff(bw, dc, 0, coeffs[0] - *last)) return false;
  *last = coeffs[0];
  unsigned position = 0;
  while (mask) {
    const unsigned k = __builtin_ctzll(mask);
    unsigned zeros = k - position - 1;
    while (zeros > 15) {
      if (!NopWriteCoeff(bw, ac, 15, 0)) return false;
      zeros -= 16;
    }
    if (!NopWriteCoeff(bw, ac, zeros, coeffs[kJPEGNaturalOrder[k]]))
      return false;
    position = k;
    mask &= mask - 1;
  }
  for (int i = 0; i < extra; ++i) {
    if (!NopWriteCoeff(bw, ac, 15, 0)) return false;
    position += 16;
  }
  return position >= 63 || NopWriteCoeff(bw, ac, 0, 0);
}
#endif
