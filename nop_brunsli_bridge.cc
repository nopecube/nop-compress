// SPDX-License-Identifier: GPL-3.0-only
#include "nop_brunsli_bridge.h"

#include <brunsli/brunsli_decode.h>
#include <brunsli/brunsli_encode.h>
#include <brunsli/jpeg_data.h>
#include <brunsli/jpeg_data_reader.h>
#include <brunsli/jpeg_data_writer.h>
#include <brunsli/status.h>

#include <cstdlib>
#include <cstring>
#include <algorithm>
#include <limits>
#include <new>
#include <memory>

namespace {
constexpr size_t kMaxInput = 64u << 20;
constexpr size_t kMaxPeak = 256u << 20;
constexpr size_t kMaxTotalBlocks = 1000000;
constexpr uint8_t kJpegPrefix[] = {0xff, 0xd8, 0xff};
constexpr uint8_t kBrunsliPrefix[] = {0x0a, 0x04, 0x42, 0xd2, 0xd5, 0x4e};

bool starts_with(const uint8_t* data, size_t size, const uint8_t* prefix,
                 size_t prefix_size) {
  return data != nullptr && size >= prefix_size &&
         std::memcmp(data, prefix, prefix_size) == 0;
}

bool within_block_limit(const brunsli::JPEGData& jpg) {
  size_t total = 0;
  for (const brunsli::JPEGComponent& component : jpg.components) {
    if (component.num_blocks < 0 ||
        static_cast<size_t>(component.num_blocks) > kMaxTotalBlocks - total) {
      return false;
    }
    total += static_cast<size_t>(component.num_blocks);
  }
  return total != 0;
}

bool same_jpeg_header(const brunsli::JPEGData& a, const brunsli::JPEGData& b) {
  if (a.width != b.width || a.height != b.height ||
      a.components.size() != b.components.size()) {
    return false;
  }
  for (size_t i = 0; i < a.components.size(); ++i) {
    const brunsli::JPEGComponent& x = a.components[i];
    const brunsli::JPEGComponent& y = b.components[i];
    if (x.id != y.id || x.h_samp_factor != y.h_samp_factor ||
        x.v_samp_factor != y.v_samp_factor || x.num_blocks != y.num_blocks) {
      return false;
    }
  }
  return true;
}

struct BoundedOutput {
  uint8_t* bytes;
  size_t written;
  size_t limit;
};

size_t append_bounded(void* opaque, const uint8_t* chunk, size_t chunk_size) {
  auto* out = static_cast<BoundedOutput*>(opaque);
  if (out == nullptr || out->written > out->limit ||
      chunk_size > out->limit - out->written) {
    return 0;
  }
  if (chunk_size) std::memcpy(out->bytes + out->written, chunk, chunk_size);
  out->written += chunk_size;
  return chunk_size;
}
}  // namespace

extern "C" int nr_encode(const uint8_t* data, size_t size, size_t max_output,
                         uint8_t** output,
                         size_t* output_size) noexcept {
  if (output) *output = nullptr;
  if (output_size) *output_size = 0;
  try {
    if (!starts_with(data, size, kJpegPrefix, sizeof(kJpegPrefix)) ||
        size > kMaxInput || max_output == 0 || !output || !output_size) {
      return 0;
    }
    // Parse only the bounded JPEG header first. READ_ALL allocates 128 bytes
    // per DCT block, so dimensions/sampling must pass the aggregate cap before
    // coefficient storage is created.
    brunsli::JPEGData header;
    if (!brunsli::ReadJpeg(data, size, brunsli::JPEG_READ_HEADER, &header) ||
        !within_block_limit(header)) {
      return 0;
    }

    brunsli::JPEGData jpeg;
    if (!brunsli::ReadJpeg(data, size, brunsli::JPEG_READ_ALL, &jpeg)) return 0;
    if (!within_block_limit(jpeg) || !same_jpeg_header(header, jpeg)) return 0;
    // Brunsli documents a very loose worst-case bound (232 bytes/block).
    // Since the wrapper only accepts an output smaller than the JPEG, cap the
    // scratch allocation at the source size and fall back if it cannot fit.
    const size_t capacity = std::min(
        brunsli::GetMaximumBrunsliEncodedSize(jpeg), std::min(max_output, size));
    if (capacity == 0) return 0;
    // Retain the bounded output buffer directly. Its owner always releases
    // it via nr_free, including when an individual strip exceeds its budget.
    std::unique_ptr<uint8_t, decltype(&std::free)> encoded(
        static_cast<uint8_t*>(std::calloc(capacity, 1)), &std::free);
    if (!encoded) return 0;
    size_t encoded_size = capacity;
    if (!brunsli::BrunsliEncodeJpeg(jpeg, encoded.get(), &encoded_size) ||
        encoded_size == 0 || encoded_size > capacity) {
      return 0;
    }

    // Use the same shallow peak estimate and decode limits as the archive
    // reader. A zero estimate is allowed for Brunsli's valid fallback form;
    // its dimensions and metadata remain bounded by the checks above and by
    // the reader's max_total_num_blocks/max_uncompressed_metadata_size.
    const size_t estimated_peak =
        brunsli::BrunsliEstimateDecoderPeakMemoryUsage(encoded.get(),
                                                       encoded_size);
    if (estimated_peak > kMaxPeak) return 0;
    *output = encoded.release();
    *output_size = encoded_size;
    return 1;
  } catch (...) {
    return 0;
  }
}

extern "C" int nr_decode(const uint8_t* data, size_t size,
                         size_t expected_size, size_t max_input,
                         size_t max_peak, uint8_t** output,
                         size_t* output_size) noexcept {
  if (output) *output = nullptr;
  if (output_size) *output_size = 0;
  if (data && size >= 4 && size <= max_input && max_peak <= kMaxPeak &&
      (!std::memcmp(data, "NJD1", 4) || !std::memcmp(data, "NJD2", 4) ||
       !std::memcmp(data, "NJD3", 4) || !std::memcmp(data, "NJD4", 4) ||
       !std::memcmp(data, "NJP1", 4)))
    return nr_decode_dct(data, size, expected_size, max_peak, output, output_size);
  if (data && size >= 4 && size <= max_input &&
      (!std::memcmp(data, "NJS1", 4) || !std::memcmp(data, "NJS2", 4)))
    return nr_decode_strips(data, size, expected_size, max_peak, output, output_size);
  try {
    if (!starts_with(data, size, kBrunsliPrefix, sizeof(kBrunsliPrefix)) ||
        size > max_input || size > kMaxInput || expected_size == 0 ||
        expected_size > kMaxInput || max_peak == 0 || max_peak > kMaxPeak) {
      return 0;
    }

    // Parse the Brunsli header with the library's memory estimator before the
    // full JPEG reconstruction. This prevents header dimensions or metadata
    // declarations from triggering an unbounded decode allocation.
    const size_t estimated_peak =
        brunsli::BrunsliEstimateDecoderPeakMemoryUsage(data, size);
    if (estimated_peak > max_peak) return 0;

    brunsli::BrunsliDecodeOptions options;
    options.max_uncompressed_metadata_size = expected_size;
    options.max_total_num_blocks =
        std::min(kMaxTotalBlocks, max_peak / 256);
    brunsli::JPEGData jpeg;
    if (brunsli::BrunsliDecodeJpeg(data, size, &jpeg, options) !=
        brunsli::BRUNSLI_OK) {
      return 0;
    }

    if (!output || !output_size) return 0;
    std::unique_ptr<uint8_t, decltype(&std::free)> bytes(
        static_cast<uint8_t*>(std::malloc(expected_size)), &std::free);
    if (!bytes) return 0;
    BoundedOutput decoded{bytes.get(), 0, expected_size};
    brunsli::JPEGOutput writer(append_bounded, &decoded);
    if (!brunsli::WriteJpeg(jpeg, writer) ||
        decoded.written != expected_size) {
      return 0;
    }
    *output = bytes.release();
    *output_size = expected_size;
    return 1;
  } catch (...) {
    return 0;
  }
}

extern "C" size_t nr_estimate(const uint8_t* data, size_t size) noexcept {
  try {
    if (!starts_with(data, size, kBrunsliPrefix, sizeof(kBrunsliPrefix)) ||
        size > kMaxInput) {
      return 0;
    }
    return brunsli::BrunsliEstimateDecoderPeakMemoryUsage(data, size);
  } catch (...) {
    return 0;
  }
}

extern "C" void nr_free(void* data) noexcept { std::free(data); }
