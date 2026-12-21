// SPDX-License-Identifier: GPL-3.0-only
// Native macOS method-16 reader. TrueType instructions are never executed.
#include "nop_font_decode.h"

#include <brotli/decode.h>
#include <dispatch/dispatch.h>
#include <zlib.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cstdlib>
#include <cstring>
#include <memory>

// The Darwin SDK ships liblzma but omits its headers. Only the filter ABI and
// these three calls are needed. liblzma allocates the opaque options itself.
struct LzFilter {
  uint64_t id;
  void* options;
};
extern "C" {
int lzma_properties_decode(LzFilter*, const void*, const uint8_t*, size_t);
int lzma_raw_buffer_decode(const LzFilter*, const void*, const uint8_t*, size_t*,
                           size_t, uint8_t*, size_t*, size_t);
void lzma_filters_free(LzFilter*, const void*);
}

namespace {
constexpr size_t kLimit = 32u << 20;
constexpr unsigned kLanes = 14;
constexpr size_t kHeader = 8 + 8 * kLanes;
using Buffer = std::unique_ptr<uint8_t, decltype(&std::free)>;

uint32_t le32(const uint8_t* p) {
  return p[0] | (uint32_t(p[1]) << 8) | (uint32_t(p[2]) << 16) | (uint32_t(p[3]) << 24);
}
unsigned be16(const uint8_t* p) { return (unsigned(p[0]) << 8) | p[1]; }
uint32_t be32(const uint8_t* p) { return (be16(p) << 16) | be16(p + 2); }

struct Lane {
  const uint8_t* src;
  uint8_t* data;
  size_t stored, size;
  unsigned method;

  bool copy(uint8_t* out, size_t n) {
    if (n > size) return false;
    if (n) std::memcpy(out, data, n);
    data += n;
    size -= n;
    return true;
  }
};

bool decode(const Lane& lane) {
  if (!lane.size) return true;
  const uint8_t* input = lane.src;
  uint8_t* output = lane.data;
  size_t in = lane.stored, out = lane.size;
  if (lane.method == 0) {
    // LZMA_FILTER_LZMA2, fixed 4 MiB dictionary, no external history.
    constexpr uint8_t property = 20;
    LzFilter filters[] = {{0x21, nullptr}, {UINT64_MAX, nullptr}};
    if (lzma_properties_decode(filters, nullptr, &property, 1) != 0) return false;
    size_t used = 0, written = 0;
    int status = lzma_raw_buffer_decode(filters, nullptr, input, &used, in, output, &written, out);
    lzma_filters_free(filters, nullptr);
    return status == 0 && used == in && written == out;
  }
  if (lane.method == 2) {
    uLong used = in, written = out;
    return uncompress2(output, &written, input, &used) == Z_OK && used == in && written == out;
  }
  auto* state = BrotliDecoderCreateInstance(nullptr, nullptr, nullptr);
  if (!state) return false;
  auto result = BrotliDecoderDecompressStream(state, &in, &input, &out, &output, nullptr);
  BrotliDecoderDestroyInstance(state);
  if (result != BROTLI_DECODER_RESULT_SUCCESS || in || out) return false;
  if (lane.method == 3) {
    uint8_t prev = 0;
    for (size_t i = 0; i < lane.size; ++i) lane.data[i] = (prev ^= lane.data[i]);
  }
  return true;
}

// Each call uses at most six codec instances, standard Brotli windows only.
// Schedule long lanes first and let the last workers drain the smaller jobs.
struct Jobs {
  std::array<Lane*, kLanes> lanes;
  std::atomic<unsigned> next{0};
  std::atomic<bool> ok{true};
};
void worker(void* ctx, size_t) {
  auto& jobs = *static_cast<Jobs*>(ctx);
  while (jobs.ok.load(std::memory_order_relaxed)) {
    unsigned n = jobs.next.fetch_add(1, std::memory_order_relaxed);
    if (n >= kLanes) return;
    if (!decode(*jobs.lanes[n])) jobs.ok.store(false, std::memory_order_relaxed);
  }
}

struct Layout {
  const uint8_t* index;
  size_t count;
  bool wide;
  size_t offset(size_t i) const {
    return wide ? be32(index + 4 * i) : 2 * be16(index + 2 * i);
  }
};

bool layout(const uint8_t* data, size_t size, size_t g, size_t gs, Layout& font) {
  // Only outer-table bytes are initialized at this point. The table directory
  // and all fields we subsequently read must lie completely outside glyf.
  if (g < 12 || be32(data) != 0x00010000) return false;
  const size_t count = be16(data + 4);
  const size_t end = 12 + 16 * count;
  if (!count || count > 4096 || end > g) return false;
  std::array<uint32_t, 4096> tags;
  const uint8_t *head = nullptr, *maxp = nullptr, *loca = nullptr;
  size_t loca_size = 0;
  bool glyf = false;
  for (size_t i = 0; i < count; ++i) {
    const uint8_t* p = data + 12 + i * 16;
    tags[i] = be32(p);
    size_t start = be32(p + 8), len = be32(p + 12);
    if (start < end || start > size || len > size - start) return false;
    if (tags[i] == 0x676c7966) {  // glyf
      if (start != g || len != gs) return false;
      glyf = true;
      continue;
    }
    if (len && start < g + gs && start + len > g) return false;
    switch (tags[i]) {
      case 0x68656164:  // head
        if (len < 54) return false;
        head = data + start;
        break;
      case 0x6d617870:  // maxp
        if (len < 6) return false;
        maxp = data + start;
        break;
      case 0x6c6f6361:  // loca
        loca = data + start;
        loca_size = len;
        break;
    }
  }
  if (!head || !maxp || !loca || !glyf) return false;
  std::sort(tags.begin(), tags.begin() + count);
  if (std::adjacent_find(tags.begin(), tags.begin() + count) != tags.begin() + count) return false;
  unsigned fmt = be16(head + 50);
  size_t n = be16(maxp + 4);
  if (fmt > 1 || !n || (n + 1) * (fmt ? 4 : 2) > loca_size) return false;
  font = {loca, n, fmt == 1};
  return font.offset(0) == 0 && font.offset(n) <= gs;
}

// Reconstruct the single continuous instruction stream, including original
// count bytes and the two byte planes of every big-endian word operand.
bool join_hints(const Lane* fields, uint8_t* out) {
  const Lane& ops = fields[9];
  const Lane& counts = fields[10];
  const Lane& values = fields[11];
  const Lane& hi = fields[12];
  const Lane& lo = fields[13];
  if (hi.size != lo.size) return false;
  // Each output byte consumes one input byte, so sum(fields[9:]) is exact.
  size_t ci = 0, vi = 0, wi = 0;
  for (size_t i = 0; i < ops.size; ++i) {
    uint8_t op = ops.data[i];
    *out++ = op;
    size_t n;
    if (op == 64 || op == 65) {
      if (ci >= counts.size) return false;
      n = counts.data[ci++];
      *out++ = static_cast<uint8_t>(n);
    } else if (op >= 176 && op <= 191) {
      n = (op & 7) + 1;
    } else {
      continue;
    }
    if (op == 65 || op >= 184) {
      if (n > hi.size - wi) return false;
      for (size_t j = 0; j < n; ++j, ++wi) {
        *out++ = hi.data[wi];
        *out++ = lo.data[wi];
      }
    } else {
      if (n > values.size - vi) return false;
      std::memcpy(out, values.data + vi, n);
      out += n;
      vi += n;
    }
  }
  return ci == counts.size && vi == values.size && wi == hi.size;
}

bool glyphs(const Layout& font, Lane* fields, Lane hints, uint8_t* glyph, size_t gs) {
  const Lane& heads = fields[1];
  const Lane& ends = fields[2];
  if (heads.size % 10 || ends.size % 2) return false;
  const size_t rows = heads.size / 10, endpoints = ends.size / 2;
  size_t hi = 0, ei = 0;
  size_t left = 0;
  for (size_t i = 1; i <= font.count; ++i) {
    size_t right = font.offset(i);
    if (left == right) continue;
    if (right < left || right > gs || right - left < 10 || hi >= rows) return false;
    uint8_t* p = glyph + left;
    uint8_t* end = glyph + right;
    left = right;
    for (size_t col = 0; col < 10; ++col) p[col] = heads.data[col * rows + hi];
    ++hi;
    unsigned contours = be16(p);
    p += 10;
    if (!contours || contours >= 0x8000) {
      if (!fields[4].copy(p, end - p)) return false;
      continue;
    }
    if (contours > endpoints - ei || 2 * contours + 2 > size_t(end - p)) return false;
    for (size_t j = 0; j < contours; ++j, ++ei) {
      *p++ = ends.data[ei];
      *p++ = ends.data[ei + endpoints];
    }
    unsigned points = be16(p - 2) + 1;
    if (!fields[3].copy(p, 2)) return false;
    unsigned n = be16(p);
    p += 2;
    if (n > size_t(end - p) || !hints.copy(p, n)) return false;
    p += n;

    Lane& flags = fields[5];
    size_t available = std::min(flags.size, size_t(end - p));
    size_t k = 0, x = 0, y = 0;
    while (points) {
      if (k >= available) return false;
      unsigned f = flags.data[k++];
      unsigned count = 1;
      if (f & 8) {
        if (k >= available) return false;
        count += flags.data[k++];
      }
      if (count > points) return false;
      points -= count;
      x += count * ((f & 2) ? 1 : (f & 16) ? 0 : 2);
      y += count * ((f & 4) ? 1 : (f & 32) ? 0 : 2);
    }
    if (k + x + y > size_t(end - p) || !flags.copy(p, k)) return false;
    p += k;
    if (!fields[6].copy(p, x) || !fields[7].copy(p + x, y)) return false;
    p += x + y;
    if (!fields[8].copy(p, end - p)) return false;
  }
  if (!fields[8].copy(glyph + left, gs - left)) return false;
  for (unsigned i = 3; i <= 8; ++i) if (fields[i].size) return false;
  return hi == rows && ei == endpoints && !hints.size;
}
}  // namespace

extern "C" int nop_font_decode(const uint8_t* data, size_t stored, uint8_t* dst, size_t expected) {
  if (!data || !dst || stored < kHeader || stored > expected || expected > kLimit) return 0;
  size_t start = le32(data), length = le32(data + 4);
  if (!length || length > expected || start > expected - length || le32(data + 8) != expected - length)
    return 0;

  Buffer buffer(static_cast<uint8_t*>(std::malloc(expected)), std::free);
  if (!buffer) return 0;
  Lane fields[kLanes];
  Jobs jobs;
  size_t pos = kHeader, raw = 0, hint_size = 0;
  for (unsigned i = 0; i < kLanes; ++i) {
    size_t size = le32(data + 8 + i * 8);
    uint32_t word = le32(data + 12 + i * 8);
    size_t n = word & 0x3fffffff;
    if (size > expected - raw || n > stored - pos || (size ? !n : word != 0)) return 0;
    fields[i] = {data + pos, buffer.get() + raw, n, size, word >> 30};
    jobs.lanes[i] = &fields[i];
    raw += size;
    pos += n;
    if (i >= 9) hint_size += size;
  }
  if (raw != expected || pos != stored) return 0;
  if (expected >= 4u << 20) {
    std::sort(jobs.lanes.begin(), jobs.lanes.end(),
              [](const Lane* a, const Lane* b) { return a->stored > b->stored; });
    dispatch_apply_f(6, DISPATCH_APPLY_AUTO, &jobs, worker);
  } else {
    worker(&jobs, 0);
  }
  if (!jobs.ok.load(std::memory_order_relaxed)) return 0;

  std::memcpy(dst, fields[0].data, start);
  std::memcpy(dst + start + length, fields[0].data + start, expected - start - length);
  Layout font;
  if (!layout(dst, expected, start, length, font)) return 0;

  Buffer hints(static_cast<uint8_t*>(std::malloc(std::max<size_t>(1, hint_size))), std::free);
  if (!hints || !join_hints(fields, hints.get())) return 0;
  return glyphs(font, fields, {nullptr, hints.get(), 0, hint_size, 0}, dst + start, length);
}
