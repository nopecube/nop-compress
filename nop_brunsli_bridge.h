// SPDX-License-Identifier: GPL-3.0-only
#pragma once

#include <cstddef>
#include <cstdint>

extern "C" {
int nr_encode(const uint8_t* data, size_t size, size_t max_output,
              uint8_t** output, size_t* output_size) noexcept;
int nr_encode_auto(const uint8_t* data, size_t size, size_t max_output, unsigned workers,
                   uint8_t** output, size_t* output_size) noexcept;
int nr_decode_strips(const uint8_t* data, size_t size, size_t expected_size,
                     size_t max_peak, uint8_t** output, size_t* output_size) noexcept;
// As nr_encode_dct, including the method and little-endian size in both
// the limit and returned length. POSIX callers may free the record directly.
int nr_encode_dct_record(const uint8_t* data, size_t size, size_t max_output,
                         unsigned workers, uint8_t** output, size_t* output_size) noexcept;
int nr_encode_dct(const uint8_t* data, size_t size, size_t max_output, unsigned workers,
                   uint8_t** output, size_t* output_size) noexcept;
int nr_decode_dct(const uint8_t* data, size_t size, size_t expected_size,
                     size_t max_peak, uint8_t** output, size_t* output_size) noexcept;
int nr_decode(const uint8_t* data, size_t size, size_t expected_size,
              size_t max_input, size_t max_peak, uint8_t** output,
              size_t* output_size) noexcept;
size_t nr_estimate(const uint8_t* data, size_t size) noexcept;
void nr_free(void* data) noexcept;
}
