// SPDX-License-Identifier: GPL-3.0-only
// Included by nop_jpeg_strips.cc to share its bounded JPEG parser, canonical
// Huffman tables and parallel stripe scheduler. No pixel or inverse DCT step.
#pragma once
#include "nop_jpeg_fast.h"
#include <type_traits>

#if defined(__APPLE__)
#include <dispatch/dispatch.h>
#endif

namespace {
namespace dct {
// Use the shared pool on Darwin so concurrent file jobs do not each
// create five additional threads. Only disjoint stripes are writable.
template <typename Job> bool schedule(size_t count, size_t workers, Job job) {
#if defined(__APPLE__)
  workers = std::clamp<size_t>(workers, 1, count);
  struct Batch {
    Job &call;
    size_t count, step;
    bool ok[kStripCount]{};
  } batch{job, count, workers};
  dispatch_apply_f(
      workers, DISPATCH_APPLY_AUTO, &batch, [](void *ptr, size_t i) {
        auto &b = *static_cast<Batch *>(ptr);
        try {
          for (size_t j = i; j < b.count; j += b.step)
            if (!b.call(j))
              return;
          b.ok[i] = true;
        } catch (...) { /* Allocation failure declines the whole frame. */
        }
      });
  for (size_t i = 0; i < workers; ++i)
    if (!batch.ok[i])
      return false;
  return true;
#else
  return run_strips(count, workers, job);
#endif
}

constexpr unsigned kScale = 11, kTotal = 1u << kScale;
constexpr unsigned kMin = 1u << 16, kContexts = 42;
constexpr size_t kImage = 8u << 20, kPart = 3u << 20;
constexpr size_t kWorkspace = 12u << 20;
struct Code {
  uint16_t bits = 0;
  uint8_t width = 0;
};
struct Codes {
  // In sequential scans the low nibble always gives the number of
  // amplitude bits. Align the code above those bits once per table.
  // The high five bits store the combined width, zero for a missing code.
  uint32_t lookup[2][4][256]{};
  bool build(const Scan &scan) {
    for (unsigned ac = 0; ac < 2; ++ac)
      for (unsigned t = 0; t < 4; ++t) {
        const Huffman &h = scan.tables[ac][t];
        for (int i = 1; i <= 16; ++i)
          for (int j = 0; j < h.count[i]; ++j) {
            unsigned symbol = h.values[h.offset[i] + j];
            auto &c = lookup[ac][t][symbol];
            if (c)
              return false; // Ambiguous re-encoding.
            // Even unused table entries can have an invalid low nibble.
            // Only DC categories up to 11 and AC up to 10 can be read.
            unsigned w = std::min(symbol & 15, 11u);
            c = ((i + w) << 27) | (unsigned(h.first[i] + j) << w);
          }
      }
    return true;
  }
};

// Predict categories from the spectral position and the preceding coefficient.
// DC uses the preceding block of the same component, reset at each stripe.
inline unsigned dc_context(unsigned comp, unsigned activity) {
  return 3 * (comp != 0) + (activity != 0) + (activity > 5);
}
inline unsigned ac_context(unsigned comp, unsigned pos, unsigned width) {
  static constexpr auto bands = [] {
    std::array<uint8_t, 64> b{};
    for (unsigned i = 0; i < 64; ++i)
      b[i] = (i > 1) + (i > 3) + (i > 6) + (i > 10) + (i > 21);
    return b;
  }();
  unsigned band = bands[pos];
  return 6 + 18 * (comp != 0) + 3 * band + (width > 1) + (width > 3);
}
struct Event {
  // NJD4 has more than 256 contexts. The largest possible DC residual
  // needs thirteen amplitude bits, leaving eleven bits for the context.
  unsigned symbol : 8;
  unsigned context : 11;
  unsigned amplitude : 13;
};
static_assert(sizeof(Event) == 4, "event storage budget");
struct Entry {
  uint32_t packed; // Symbol, frequency field and slot within the range.
};
struct Emit {
  uint8_t *p, *end;
  uint64_t bits = 0;
  unsigned count = 0;
  // Reserve once per MCU or progressive group. Each block has at most
  // 65 symbols of at most 16 code bits and 13 amplitude bits each.
  // A 256-byte reservation covers these, up to 7 residual and 7 pad
  // bits, plus the last overlapping four-byte store.
  static constexpr unsigned capacity = 4096;
  unsigned size = 0;
  uint8_t pending[capacity];
  Emit(uint8_t *start, uint8_t *limit) : p(start), end(limit) {}

  bool append(unsigned v, unsigned width) {
    bits = (bits << width) | v;
    count += width;
    // The pending bits contain up to 7 carried bits and the new
    // nonempty symbol. Store the first four bytes, advancing only by
    // the number of complete bytes. Residual bits stay in the register.
    const uint32_t wide = uint32_t((bits << (64 - count)) >> 32);
#if (defined(__clang__) || defined(__GNUC__)) && defined(__BYTE_ORDER__) && \
    __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
    // A single unaligned store avoids four separate byte writes.
    const uint32_t swapped = __builtin_bswap32(wide);
    memcpy(pending + size, &swapped, sizeof(swapped));
#else
    pending[size] = uint8_t(wide >> 24);
    pending[size + 1] = uint8_t(wide >> 16);
    pending[size + 2] = uint8_t(wide >> 8);
    pending[size + 3] = uint8_t(wide);
#endif
    size += count / 8;
    count %= 8;
    return true;
  }
  bool reserve_blocks(unsigned n) {
    return n && n <= 10 && (size + 256 * n <= capacity || flush());
  }
  bool byte(uint8_t value) {
    if (p == end)
      return false;
    *p++ = value;
    if (value == 255) {
      if (p == end)
        return false;
      *p++ = 0;
    }
    return true;
  }
  // Escape complete bytes in bulk. An unfinished byte may cross a
  // buffer flush, but never a JPEG restart marker or packet boundary.
  bool flush() {
    const uint8_t *q = pending, *limit = q + size;
    size = 0;
    while (limit - q >= 8) {
      uint64_t x;
      memcpy(&x, q, 8);
      if (!((~x - 0x0101010101010101ull) & x & 0x8080808080808080ull)) {
        if (end - p < 8)
          return false;
        memcpy(p, &x, 8);
        p += 8;
        q += 8;
      } else {
        for (unsigned i = 0; i < 8; ++i)
          if (!byte(*q++))
            return false;
      }
    }
    while (q != limit)
      if (!byte(*q++))
        return false;
    return true;
  }
  bool finish() {
    return !count && flush();
  }
  bool packed(uint32_t c, unsigned amplitude) {
    return c && append((c & 0x07ffffffu) | amplitude, c >> 27);
  }
  bool symbol(Code c, unsigned width, unsigned amplitude) {
    return c.width &&
           append((unsigned(c.bits) << width) | amplitude, c.width + width);
  }
  bool pad() {
    unsigned n = (-count) & 7;
    return (!n || append((1u << n) - 1, n)) && finish();
  }
};

// The NJD1 reader keeps the original two-stage refill and row-based framing.
struct Reader {
  std::unique_ptr<Entry[]> entries{new Entry[kContexts * kTotal]};
  bool active[kContexts]{};
  uint32_t states[2]{};
  unsigned which = 0;
  const uint8_t *p, *end;
  bool init(const uint8_t *src, size_t n) {
    p = src;
    end = src + n;
    for (unsigned ctx = 0; ctx < kContexts; ++ctx) {
      if (p == end)
        return false;
      unsigned count = *p++;
      if (!count)
        continue;
      if (size_t(end - p) < 3 * count)
        return false;
      unsigned total = 0;
      int last = -1;
      for (unsigned i = 0; i < count; ++i) {
        int s = p[0];
        unsigned f = p[1] + 256u * p[2];
        p += 3;
        if (s <= last || !f || total + f > kTotal)
          return false;
        last = s;
        auto *base = entries.get() + ctx * kTotal + total;
        for (unsigned j = 0; j < f; ++j)
          base[j] = Entry{(j << 20) | ((f - 1) << 8) | unsigned(s)};
        total += f;
      }
      if (total != kTotal)
        return false;
      active[ctx] = true;
    }
    if (end - p < 8 || ((end - p) & 1))
      return false;
    states[0] = word(p);
    states[1] = word(p + 4);
    p += 8;
    return states[0] >= kMin && states[1] >= kMin;
  }
  bool refill(uint32_t &x) {
    if (x < kMin) {
      if (end - p < 2)
        return false;
      x = (x << 16) | (p[1] << 8) | p[0];
      p += 2;
    }
    return true;
  }
  int read(unsigned ctx, unsigned &amplitude) {
    if (!active[ctx])
      return -1;
    uint32_t &x = states[which];
    which ^= 1;
    unsigned v = entries[ctx * kTotal + (x & (kTotal - 1))].packed;
    x = (x >> kScale) * (1 + ((v >> 8) & (kTotal - 1))) + (v >> 20);
    if (!refill(x))
      return -1;
    unsigned width = v & 15;
    amplitude = x & ((1u << width) - 1);
    x >>= width;
    return refill(x) ? int(v & 255) : -1;
  }
  bool block(Emit &emit, const Scan &scan, const Codes &codes, unsigned c,
             unsigned &prev) {
    auto symbol = [&](unsigned ac, unsigned table, unsigned ctx) -> int {
      unsigned amplitude;
      int s = read(ctx, amplitude);
      if (s < 0 || !emit.packed(codes.lookup[ac][table][s], amplitude))
        return -1;
      return s;
    };
    int d = symbol(0, scan.dc[c], dc_context(c, prev));
    if (d < 0 || d > 11)
      return false;
    // A busy previous block or dense AC prefix raises the predicted category.
    unsigned used = 0, width = d + (prev > 3);
    for (unsigned j = 1; j < 64; ++j) {
      int s = symbol(1, scan.ac[c], ac_context(c, j, width));
      if (!s)
        break;
      if (s < 0 || (s & 15) > 10 || (!(s & 15) && s != 240))
        return false;
      j += s >> 4;
      if (j >= 64)
        return false;
      width = (s & 15) + (used >= 3 && 2 * used >= j);
      ++used;
    }
    prev = used;
    return true;
  }
  bool done() const {
    return p == end && states[0] == kMin && states[1] == kMin;
  }
};

// NJD2 sends the number of AC codes before the block. An end-of-block
// symbol is implicit unless the last coefficient fills position 63.
namespace counted {
constexpr unsigned kOldModels = 102;
constexpr unsigned kDc = 36, kAc = 48, kModels = kAc + 2 * 13 * 6;
constexpr uint64_t kFloor = uint64_t(1) << 24;
constexpr unsigned kNewScale = 10, kShift = 56 - kNewScale;
inline unsigned count_context(unsigned c, unsigned prev, unsigned dc) {
  unsigned bin =
      (prev > 0) + (prev > 2) + (prev > 5) + (prev > 10) + (prev > 20);
  return 6 + 12 * (c != 0) + bin * 2 + (dc > 3);
}
inline unsigned coeff_context(unsigned c, unsigned pos, unsigned left) {
  static constexpr auto by_pos = [] {
    std::array<uint8_t, 64> t{};
    for (unsigned i = 0; i < 64; ++i)
      t[i] = 30 + 6 * ((i > 1) + (i > 3) + (i > 6) + (i > 10) + (i > 21));
    return t;
  }();
  static constexpr auto by_left = [] {
    std::array<uint8_t, 64> t{};
    for (unsigned i = 0; i < 64; ++i)
      t[i] = (i >= 2) + (i >= 4) + (i >= 8) + (i >= 16) + (i >= 32);
    return t;
  }();
  return by_pos[pos] + 36 * (c != 0) + by_left[left];
}
// NJD3 keeps the scan in the coefficient domain. The horizontal AC
// coefficient approximates the slope at a block boundary. Its two sides
// predict the next DC difference. Work only with signed integers, with
// division toward zero, so no DCT rounding or quantizer details are needed.
inline int unpack_value(unsigned width, unsigned amp) {
  int limit = 1 << width;
  return int(amp) - (int(amp * 2) < limit ? limit - 1 : 0);
}
inline unsigned category(int value) {
  unsigned m = unsigned(value < 0 ? -value : value);
#if defined(__GNUC__) || defined(__clang__)
  return m ? 32u - unsigned(__builtin_clz(m)) : 0;
#else
  unsigned n = 0;
  for (; m; m >>= 1)
    ++n;
  return n;
#endif
}
inline unsigned additional(int value, unsigned width) {
  return unsigned(value + (value < 0 ? (1 << width) - 1 : 0));
}
inline unsigned bucket(unsigned n) {
  static constexpr auto tab = [] {
    std::array<uint8_t, 64> t{};
    for (unsigned i = 0; i < 64; ++i)
      t[i] = (i > 0) + (i > 2) + (i > 5) + (i > 10) + (i > 20);
    return t;
  }();
  return tab[n];
}
inline unsigned spectral(unsigned c, unsigned pos, unsigned left) {
  static constexpr auto band = [] {
    std::array<uint8_t, 64> tab{};
    for (unsigned i = 0; i < 64; ++i)
      tab[i] = kAc + 6 * ((i > 1) + (i > 2) + (i > 3) + (i > 4) +
                         (i > 5) + (i > 6) + (i > 9) + (i > 12) +
                         (i > 17) + (i > 22) + (i > 30) + (i > 42));
    return tab;
  }();
  static constexpr auto tail = [] {
    std::array<uint8_t, 64> tab{};
    for (unsigned i = 0; i < 64; ++i)
      tab[i] = (i >= 2) + (i >= 4) + (i >= 8) + (i >= 16) + (i >= 32);
    return tab;
  }();
  return band[pos] + 78 * (c != 0) + tail[left];
}

// NJD4 uses one image-wide immutable distribution for all six packets.
// Positions index the first unfilled zigzag slot, before reading the run.
constexpr unsigned kAc4 = 60, kBands = 21, kStride = 14 * kBands;
constexpr unsigned kModels4 = kAc4 + 2 * kStride;
static_assert(kModels4 <= (1u << 11), "event context overflow");
// The decoder indexes the flat table by 64 * position + remaining codes.
// Store each model's first slot so the next rANS lookup needs no multiply.
inline unsigned spectrum_offset(unsigned c, unsigned index, unsigned width) {
  static constexpr auto table = [] {
    std::array<uint32_t, 64 * 64> t{};
    for (unsigned i = 0; i < 64; ++i) {
      unsigned band = 0;
      for (unsigned edge : {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 17, 20,
                            24, 29, 35, 41, 49, 55})
        band += i > edge;
      unsigned slots = 64 - i;
      for (unsigned n = 0; n < 64; ++n) {
        unsigned group = (n > 1) + (n > 3) + (8 * n > slots) +
                         (4 * n > slots) + (2 * n > slots) + (4 * n > 3 * slots);
        t[i * 64 + n] = (kAc4 + 14 * band + 2 * group) << kNewScale;
      }
    }
    return t;
  }();
  return table[index] + ((kStride * (c != 0) + (width > 2)) << kNewScale);
}
inline unsigned spectrum(unsigned c, unsigned pos, unsigned left, unsigned width) {
  return spectrum_offset(c, pos * 64 + left, width) >> kNewScale;
}

struct Predictor {
  // At most 8192 MCUs across, at most 10 blocks per MCU. The ring
  // follows scan order and starts empty at every packet boundary.
  std::array<uint8_t, 8192 * 10> counts{};
  unsigned cursor = 0, last[4]{}, width[4]{};
  int slope[4]{};
  unsigned next(const Scan &scan, unsigned c, unsigned prev) {
    if (cursor == scan.cols * scan.blocks)
      cursor = 0;
    unsigned mean = (prev + counts[cursor] + 1) / 2;
    return (c ? 42 : 36) + bucket(c ? (mean + last[c - 1]) / 2 : mean);
  }
  unsigned next4(const Scan &scan, unsigned c, unsigned prev) {
    return kDc + 2 * (next(scan, c, prev) - kDc) + (prev != 0);
  }
  unsigned dc(unsigned c, unsigned n) {
    counts[cursor++] = uint8_t(n);
    last[c] = n;
    return 18 * (c != 0) + bucket(n) * 3 + (width[c] > 1) + (width[c] > 4);
  }
  int offset(unsigned c, unsigned s, unsigned amp) {
    int x = s < 16 ? unpack_value(s, amp) : 0;
    int result = 3 * (slope[c] + x) / 2;
    slope[c] = x;
    return result;
  }
};
struct Range3 {
  uint16_t freq, start;
  unsigned width;
};
template <bool Shared> struct Writer {
  static constexpr unsigned kModels = Shared ? kModels4 : counted::kModels;
  static constexpr unsigned kAc = Shared ? kAc4 : counted::kAc;
  static constexpr unsigned kScale = kNewScale, kTotal = 1u << kScale;
  Predictor predictor;
  unsigned counts[kModels][256]{};
  using Ranges = Range3[256];
  std::unique_ptr<Ranges[]> ranges;
  std::unique_ptr<Event[]> tokens;
  size_t length = 0, capacity;
  explicit Writer(size_t n)
      : tokens(new Event[2 * n + (Shared ? 65 : 0)]), capacity(2 * n) {}

  int get(Bits &b, const Huffman &h, unsigned ctx) {
    int s = b.symbol(h);
    if (s < 0)
      return -1;
    unsigned mask = (1u << (s & 15)) - 1;
    tokens[length++] =
        Event{uint8_t(s), uint8_t(ctx), uint16_t((b.bits >> b.count) & mask)};
    return s;
  }
  bool block(Bits &b, const Scan &scan, unsigned c, unsigned &prev) {
    // At most two prefix tokens and 63 AC codes including any EOB.
    // Reserve room for the whole block, then check the original budget.
    static_assert(Shared, "block encoding requires event headroom");
    if (length >= capacity)
      return false;
    int d = get(b, scan.tables[0][scan.dc[c]], 0);
    if (d < 0 || d > 11)
      return false;
    size_t index = length++;
    const auto &h = scan.tables[1][scan.ac[c]];
    for (unsigned j = 1; j < 64; ++j) {
      int s = get(b, h, j);
      if (!s) {
        --length;
        break;
      }
      if (s < 0 || (s & 15) > 10 || (!(s & 15) && s != 240))
        return false;
      j += s >> 4;
      if (j >= 64)
        return false;
    }
    if (length > capacity)
      return false;
    unsigned context = Shared ? predictor.next4(scan, c, prev)
                              : predictor.next(scan, c, prev);
    prev = unsigned(length - index - 1);
    unsigned dc = predictor.dc(c, prev);
    int delta = unpack_value(d, tokens[index - 1].amplitude);
    const Event first = prev ? tokens[index + 1] : Event{};
    // The absolute residual is at most 2047 + 3 * 1023 = 5116.
    int value = delta + predictor.offset(c, first.symbol, first.amplitude);
    unsigned width = category(value);
    predictor.width[c] = width;
    tokens[index - 1] = Event{uint8_t(prev), uint8_t(context), 0};
    tokens[index] = Event{uint8_t(width), uint8_t(dc),
                          uint16_t(additional(value, width))};
    ++counts[context][prev];
    ++counts[dc][width];
    unsigned prior = width;
    for (size_t i = index + 1; i < length; ++i) {
      Event &e = tokens[i];
      unsigned left = unsigned(length - i);
      e.context = Shared ? spectrum(c, e.context, left, prior)
                         : spectral(c, e.context, left);
      prior = e.symbol & 15;
      ++counts[e.context][e.symbol];
    }
    return true;
  }

  void model(Bytes &out) {
    ranges.reset(new Ranges[kModels]);
    for (unsigned ctx = 0; ctx < kModels; ++ctx) {
      unsigned symbols[256], active = 0, total = 0;
      for (unsigned s = 0; s < 256; ++s) {
        unsigned n = counts[ctx][s];
        if (n) {
          total += n;
          symbols[active++] = s;
        }
      }
      out.push_back(uint8_t(active));
      if (!active)
        continue;
      // Rounding a cumulative distribution can starve common symbols
      // after a run of rare ones. Round individually, then absorb the
      // residual in the largest bin. Rescale before taking more than
      // about 3% of its slots to avoid penalizing frequent symbols.
      unsigned scale = kTotal;
      for (;;) {
        unsigned mass = 0, largest = symbols[0], saved = 0;
        for (unsigned i = 0; i < active; ++i) {
          unsigned s = symbols[i];
          uint64_t scaled = uint64_t(counts[ctx][s]) * scale + (total >> 1);
          unsigned f = std::max(1u, unsigned(scaled / total));
          // The long frequency field costs eight additional bits. For
          // sparse models, keep near-threshold masses in the short form.
          // Limit the total shift to six of the 1024 slots per model.
          if (total <= 8192 && f > 28 && f <= 31 && saved + f - 28 <= 6) {
            saved += f - 28;
            f = 28;
          }
          ranges[ctx][s].freq = uint16_t(f);
          mass += f;
          if (f > ranges[ctx][largest].freq)
            largest = s;
        }
        if (mass < kTotal + std::max(1u, ranges[ctx][largest].freq / 32u)) {
          auto &peak = ranges[ctx][largest].freq;
          peak = uint16_t(peak + kTotal - mass);
          break;
        }
        // Each bin gained at most one slot, so mass <= scale + active.
        scale -= mass - kTotal;
      }
      unsigned start = 0, next = 0;
      for (unsigned i = 0; i < active; ++i) {
        unsigned s = symbols[i];
        unsigned f = ranges[ctx][s].freq;
        unsigned end = start + f;
        unsigned width = ctx >= kDc && ctx < kAc ? 0 : s & 15;
        ranges[ctx][s] = Range3{uint16_t(f), uint16_t(start), width};
        unsigned gap = s - next;
        // A three-bit symbol gap shares a byte with the frequency.
        // Codes 28..31 carry the top two bits of a ten-bit count.
        unsigned y = f - 1;
        unsigned tag = y < 28 ? y : 28 + (y >> 8);
        out.push_back(uint8_t((std::min(7u, gap) << 5) | tag));
        if (gap >= 7)
          out.push_back(uint8_t(gap));
        if (y >= 28)
          out.push_back(uint8_t(y));
        next = s + 1;
        start = end;
      }
    }
  }
  bool encode(Bytes &out, size_t budget, const Writer *shared = nullptr) {
    if constexpr (!Shared) {
      model(out);
      shared = this;
    } else if (!shared || !shared->ranges) {
      return false;
    }
    if (out.size() + 32 >= budget)
      return false;
    std::unique_ptr<uint32_t[]> buf(new uint32_t[budget / 4]);
    size_t cursor = budget / 4;
    uint64_t states[4] = {kFloor, kFloor, kFloor, kFloor};
    // Spill before adding the bypass bits. The frequency-dependent
    // threshold keeps the combined event in [2^24, 2^56) with at most
    // one 32-bit transfer, even for the widest DC category.
    auto push = [&](unsigned lane) {
      const Event &e = tokens[--length];
      auto r = shared->ranges[e.context][e.symbol];
      uint64_t x = states[lane];
      // A speculative store to the next free slot avoids one unpredictable
      // branch per event. Only a spill commits it to the encoded stream.
      if (!cursor)
        return false;
      bool spill = x >= (uint64_t(r.freq) << (kShift - r.width));
      buf[cursor - 1] = uint32_t(x);
      cursor -= spill;
      x = spill ? x >> 32 : x;
      x = (x << r.width) | e.amplitude;
      uint64_t q = x / r.freq;
      states[lane] = (q << kScale) + x - q * r.freq + r.start;
      return true;
    };
    while (length & 3)
      if (!push((length - 1) & 3))
        return false;
    while (length)
      if (!push(3) || !push(2) || !push(1) || !push(0))
        return false;
    if (out.size() + 32 + (budget / 4 - cursor) * 4 >= budget)
      return false;
    out.reserve(out.size() + 32 + (budget / 4 - cursor) * 4);
    for (auto x : states) {
      push_word(out, uint32_t(x));
      push_word(out, uint32_t(x >> 32));
    }
#if defined(_WIN32) || (defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__)
    auto *source = reinterpret_cast<const uint8_t *>(buf.get() + cursor);
    out.insert(out.end(), source, source + 4 * (budget / 4 - cursor));
#else
    for (; cursor < budget / 4; ++cursor)
      push_word(out, buf[cursor]);
#endif
    return true;
  }
};

using Writer3 = Writer<false>;
using Writer4 = Writer<true>;

template <bool Predicted, bool Shared = false> struct CountedReader {
  static constexpr unsigned kAc = Shared ? kAc4 : counted::kAc;
  static constexpr unsigned kScale = Predicted ? kNewScale : dct::kScale;
  static constexpr unsigned kTotal = 1u << kScale;
  static constexpr unsigned kModels =
      Shared ? kModels4 : (Predicted ? counted::kModels : kOldModels);
  Predictor predictor;
  std::unique_ptr<Entry[]> storage;
  const Entry *entries = nullptr;
  uint64_t states[Predicted ? 4 : 2]{};
  unsigned which = 0;
  const uint8_t *p, *end;
  bool tables(const uint8_t *src, size_t n) {
    storage.reset(new Entry[kModels * kTotal]);
    entries = storage.get();
    p = src;
    end = src + n;
    for (unsigned ctx = 0; ctx < kModels; ++ctx) {
      if (p == end)
        return false;
      unsigned count = *p++;
      // A zero entry marks an inactive model. Valid slots store the
      // frequency directly (1..2048), including full-mass symbol zero.
      if (!count) {
        std::fill_n(storage.get() + ctx * kTotal, kTotal, Entry{0});
        continue;
      }
      unsigned total = 0, next = 0;
      for (unsigned i = 0; i < count; ++i) {
        if (p == end)
          return false;
        constexpr unsigned shift = Predicted ? 5 : 4;
        constexpr unsigned escape = Predicted ? 7 : 15;
        unsigned row = *p++, gap = row >> shift;
        unsigned tag = row & ((1u << shift) - 1), f = 1 + tag;
        if (gap == escape) {
          if (p == end || *p < escape)
            return false;
          gap = *p++;
        }
        if constexpr (Predicted) {
          if (tag >= 28) {
            if (p == end)
              return false;
            f = 1 + (tag - 28) * 256 + *p++;
            if (f <= 28)
              return false;
          }
        } else if (f == 16) {
          if (end - p < 2)
            return false;
          f = p[0] + 256u * p[1];
          p += 2;
          if (f < 16)
            return false;
        }
        unsigned s = next + gap;
        if (s > 255 || total + f > kTotal)
          return false;
        if (ctx < (Predicted ? kDc : 6) ? s > (Predicted ? 13 : 11)
            : ctx < (Predicted ? kAc : 30) ? s > 63
                       : ((s & 15) > 10 || (!(s & 15) && s != 240)))
          return false;
        next = s + 1;
        auto *base = storage.get() + ctx * kTotal + total;
        for (unsigned j = 0; j < f; ++j)
          base[j] = Entry{(j << 20) | (f << 8) | s};
        total += f;
      }
      if (total != kTotal)
        return false;
    }
    return true;
  }
  bool init(const uint8_t *src, size_t n, const CountedReader *shared = nullptr) {
    if constexpr (Shared) {
      if (!shared || !shared->entries)
        return false;
      entries = shared->entries;
      p = src;
      end = src + n;
    } else if (!tables(src, n))
      return false;
    if (end - p < (Predicted ? 32 : 16) || ((end - p) & 3))
      return false;
    for (auto &x : states) {
      x = word(p) | (uint64_t(word(p + 4)) << 32);
      p += 8;
      if (x < kFloor || (x >> 56))
        return false;
    }
    return true;
  }
  template <bool Count, bool Scaled = false>
  int read(unsigned ctx, unsigned &amp) {
    static_assert(!Scaled || Shared, "precomputed offsets require NJD4");
    // Commit the lane once, after a possible 32-bit refill.
    const unsigned idx = which;
    uint64_t x = states[idx];
    which = (which + 1) & (Predicted ? 3u : 1u);
    unsigned offset = Scaled ? ctx : ctx * kTotal;
    unsigned v = entries[offset + (x & (kTotal - 1))].packed;
    x = (x >> kScale) * ((v >> 8) & 4095) + (v >> 20);
    if constexpr (!Count) {
      unsigned w = v & 15;
      amp = unsigned(x) & ((1u << w) - 1);
      x >>= w;
    }
    if (p != end) {
      bool refill = x < kFloor;
      uint64_t y = (x << 32) | word(p);
      x = refill ? y : x;
      p += refill ? 4 : 0;
    } else if (x < kFloor)
      return -1;
    states[idx] = x;
    return v ? int(v & 255) : -1;
  }
  bool done() const {
    for (auto v : states)
      if (v != kFloor)
        return false;
    return p == end;
  }
  bool block(Emit &emit, const Scan &scan, const Codes &codes, unsigned c,
             unsigned &prev) {
    if constexpr (Predicted) {
      unsigned amp = 0, first_amp = 0;
      unsigned count = Shared ? predictor.next4(scan, c, prev)
                              : predictor.next(scan, c, prev);
      int n = read<true>(count, amp);
      if (n < 0)
        return false;
      prev = unsigned(n);
      int width = read<false>(predictor.dc(c, prev), amp);
      if (width < 0)
        return false;
      predictor.width[c] = unsigned(width);
      unsigned ctx = Shared ? spectrum(c, 1, prev, unsigned(width))
                            : spectral(c, 1, prev);
      int first = n ? read<false>(ctx, first_amp) : 0;
      if (first < 0)
        return false;
      int delta = unpack_value(width, amp) -
                  predictor.offset(c, first, first_amp);
      unsigned d = category(delta);
      if (d > 11 || !emit.packed(codes.lookup[0][scan.dc[c]][d],
                                 additional(delta, d)))
        return false;
      auto *h = codes.lookup[1][scan.ac[c]];
      if (!emit.packed(h[first], first_amp))
        return false;
      if (!n)
        return true;
      unsigned pos = 2 + (first >> 4), prior = first & 15;
      // The first AC symbol is already consumed. For NJD4, keep position
      // and remaining count in one index until the count reaches zero.
      if constexpr (Shared)
        pos = pos * 64 + prev - 1;
#if defined(__clang__)
#pragma clang loop unroll_count(2)
#endif
      for (unsigned left = prev - 1; left; --left) {
        if (pos >= (Shared ? 4096 : 64))
          return false;
        ctx = Shared ? spectrum_offset(c, pos, prior) : spectral(c, pos, left);
        int s = read<false, Shared>(ctx, amp);
        prior = s & 15;
        if (s < 0 || !emit.packed(h[s], amp))
          return false;
        // Move forward 1 + run slots and consume one remaining code.
        pos += Shared ? 64 * (1 + (s >> 4)) - 1 : 1 + (s >> 4);
      }
      if constexpr (Shared)
        pos >>= 6;
      return pos == 64 || (pos < 64 && emit.packed(h[0], 0));
    }
    unsigned amp = 0;
    int d = read<false>(dc_context(c, prev), amp);
    if (d < 0 || !emit.packed(codes.lookup[0][scan.dc[c]][d], amp))
      return false;
    int count = read<true>(count_context(c, prev, d), amp);
    if (count < 0)
      return false;
    prev = count;
    auto *h = codes.lookup[1][scan.ac[c]];
    unsigned pos = 1;
    for (unsigned left = prev; left; --left) {
      if (pos >= 64)
        return false;
      int s = read<false>(coeff_context(c, pos, left), amp);
      if (s < 0 || !emit.packed(h[s], amp))
        return false;
      pos += 1 + (s >> 4);
    }
    return pos == 64 || (pos < 64 && emit.packed(h[0], 0));
  }
};
} // namespace counted

struct Packet {
  unsigned first = 0, units = 0;
  size_t raw = 0, stored = 0;
  const uint8_t *data = nullptr;
  uint8_t *output = nullptr;
  Bytes wire;
};

// Offsets from the probe are hints only. Parse each packet from its
// first bit, with no resynchronization inside the real encoder.
bool pack_packet(const Scan &scan, Packet &part, bool final,
                 std::unique_ptr<counted::Writer4> &writer) {
  Bits bits{part.data, part.data, part.data + part.raw};
  writer = std::make_unique<counted::Writer4>(part.raw);
  unsigned activity[4]{};
  const unsigned total = scan.rows * scan.cols;
  unsigned limit = part.units ? part.units : total;
  for (unsigned i = 1; i <= limit; ++i) {
    for (unsigned b = 0; b < scan.blocks; ++b) {
      unsigned c = scan.ids[b];
      if (!writer->block(bits, scan, c, activity[c]))
        return false;
    }
    unsigned next = part.first + i;
    bool last = final && bits.p == bits.end && bits.count <= 7 &&
                !((bits.bits + 1) & ((1u << bits.count) - 1));
    if (last && (!part.units || i == limit)) {
      bits.count = 0;
    } else if (scan.interval && !(next % scan.interval)) {
      unsigned marker = 208 + ((next / scan.interval - 1) & 7);
      if (bits.count > 7 || ((bits.bits + 1) & ((1u << bits.count) - 1)) ||
          bits.end - bits.p < 2 || bits.p[0] != 255 || bits.p[1] != marker)
        return false;
      bits.p += 2;
      bits.count = 0;
    }
    if (bits.p == bits.end && !bits.count) {
      if (part.units && i != limit)
        return false;
      part.units = i;
      return true;
    }
  }
  return false;
}

template <typename Decoder>
bool unpack_packet(const Scan &scan, const Codes &codes, const Packet &part,
                   const Decoder *models = nullptr) {
  auto decoder = std::make_unique<Decoder>();
  if constexpr (std::is_same_v<Decoder, counted::CountedReader<true, true>>) {
    if (!decoder->init(part.data, part.stored, models))
      return false;
  } else if (!decoder->init(part.data, part.stored))
    return false;
  Emit emit{part.output, part.output + part.raw};
  unsigned activity[4]{};
  const unsigned stop = part.first + part.units, total = scan.rows * scan.cols;
  for (unsigned i = part.first + 1; i <= stop; ++i) {
    if (!emit.reserve_blocks(scan.blocks))
      return false;
    for (unsigned b = 0; b < scan.blocks; ++b) {
      unsigned c = scan.ids[b];
      if (!decoder->block(emit, scan, codes, c, activity[c]))
        return false;
    }
    if (i == total || (scan.interval && !(i % scan.interval))) {
      if (!emit.pad())
        return false;
      if (i != total) {
        if (emit.end - emit.p < 2)
          return false;
        *emit.p++ = 255;
        *emit.p++ = uint8_t(208 + ((i / scan.interval - 1) & 7));
      }
    }
  }
  return emit.finish() && emit.p == emit.end && decoder->done();
}

inline bool skip_mcu(const Scan &scan, Bits &bits) {
  for (unsigned b = 0; b < scan.blocks; ++b) {
    unsigned c = scan.ids[b];
    unsigned d = bits.symbol(scan.tables[0][scan.dc[c]]);
    if (d > 11)
      return false;
    const auto &h = scan.tables[1][scan.ac[c]];
    for (unsigned j = 1; j < 64; ++j) {
      int s = bits.symbol(h);
      if (!s)
        break;
      if (s < 0 || (s & 15) > 10 || (!(s & 15) && s != 240))
        return false;
      j += s >> 4;
      if (j >= 64)
        return false;
    }
  }
  return true;
}

// Look for a byte-aligned MCU near each target. Variable-length codes
// often regain alignment after a short lead-in. A bad guess cannot
// change the stream: every complete MCU and every input bit is checked
// again by the six workers. A failed attempt uses the full row scan.
int nearby_cut(const Scan &scan, const uint8_t *base, int end, int target) {
  constexpr unsigned lead = 2048;
  if (target <= int(lead) || target >= end)
    return 0;
  auto *src = base + target - lead;
  if (src[-1] == 255)
    ++src;
  Bits bits{base, src, base + end};
  for (unsigned i = 0; i < 3072; ++i) {
    if (!skip_mcu(scan, bits)) {
      if (bits.p == bits.end)
        break;
      ++bits.p;
      bits.count = 0;
    } else if (bits.p > base + target) {
      int pos = bits.byte_position();
      if (pos > 0)
        return pos;
    }
  }
  return 0;
}

bool pack_scan(const uint8_t *data, int end, unsigned workers, const Scan &scan,
               const int *positions, int n, int bpr, bool guess,
               std::array<Packet, kStripCount> &packets, Bytes &tables) {
  std::array<Cut, kStripCount + 1> cuts{};
  if (guess) {
    int head = positions[1];
    cuts[0].offset = head;
    cuts[kStripCount].offset = end - 2;
    for (size_t i = 1; i < kStripCount; ++i) {
      int target = head + int((end - 2 - head) * i / kStripCount);
      cuts[i].offset = nearby_cut(scan, data, end - 2, target);
    }
  } else if (!select_cuts(positions, n, end, bpr, kStripCount, true, cuts,
                          true) &&
             !select_cuts(positions, n, end, bpr, kStripCount, false, cuts,
                          true))
    return false;
  for (size_t i = 0; i < packets.size(); ++i) {
    Packet &p = packets[i];
    p = Packet{};
    int size = cuts[i + 1].offset - cuts[i].offset;
    if (size <= 2 || size > int(kPart))
      return false;
    p.first = cuts[i].row * scan.cols;
    p.units = (cuts[i + 1].row - cuts[i].row) * scan.cols;
    p.raw = size;
    p.data = data + cuts[i].offset;
  }
  std::array<std::unique_ptr<counted::Writer4>, kStripCount> writers;
  if (!schedule(packets.size(), workers, [&](size_t i) {
        return pack_packet(scan, packets[i], i + 1 == packets.size(), writers[i]);
      }))
    return false;
  unsigned total = 0;
  for (const auto &p : packets)
    total += p.units;
  if (total != scan.cols * scan.rows)
    return false;
  // Finish parsing before aggregating counts. Only the immutable range
  // tables are read across workers in the second pass.
  auto &shared = *writers[0];
  for (unsigned ctx = 0; ctx < counted::kModels4; ++ctx)
    for (size_t i = 1; i < writers.size(); ++i)
      for (unsigned s = 0; s < 256; ++s)
        shared.counts[ctx][s] += writers[i]->counts[ctx][s];
  tables.clear();
  shared.model(tables);
  return schedule(packets.size(), workers, [&](size_t i) {
    return writers[i]->encode(packets[i].wire, packets[i].raw, &shared);
  });
}

// A flat scan can repeat the same few bytes thousands of times. Even a
// highly skewed DCT model must store amplitude bits. In this case compare
// against the actual Hybrid block payloads, including their framing.
bool prefer_blocks(const uint8_t *data, size_t size, size_t packed) {
  bool repeated = false;
  for (unsigned i = 1; i <= 16 && !repeated; ++i) {
    const uint8_t *probe = data + size * i / 17;
    for (unsigned distance = 1; distance <= 32; ++distance)
      if (!memcmp(probe, probe - distance, 48)) {
        repeated = true;
        break;
      }
  }
  if (!repeated)
    return false;
  constexpr size_t block = 1u << 20;
  std::unique_ptr<uint8_t[]> scratch(new uint8_t[std::min(block, size)]);
  size_t total = 0;
  while (size) {
    const size_t n = std::min(block, size);
    size_t stored = nop_jpeg_escape_pack(data, n, scratch.get());
    if (!stored)
      stored = nop_jpeg_fast_deflate(data, n, scratch.get());
    total += 5 + (stored ? stored : n);
    if (total > packed + 5)
      return false;
    data += n;
    size -= n;
  }
  return true;
}
} // namespace dct
} // namespace

#include "nop_jpeg_progressive.h"

// Reserve the record header in the final allocation for the native launcher.
// The codec API continues to return only the JPEG payload.
static int encode_dct_payload(const uint8_t *data, size_t size, size_t limit,
                              unsigned workers, uint8_t **out, size_t *length,
                              size_t prefix) noexcept {
  if (out)
    *out = nullptr;
  if (length)
    *length = 0;
  if (!data || !out || !length || !workers || !limit || size < (256u << 10) ||
      size > dct::kImage)
    return 0;
  try {
    size_t end = size;
    while (size - end <= kMaxTail &&
           (data[end - 2] != 255 || data[end - 1] != 217))
      --end;
    if (size - end > kMaxTail)
      return 0;
    Scan scan;
    std::array<int, 4 + 8192 * 2> pos;
    bool restart = false;
    int bpr = 0;
    int n = scan_rows(data, int(end), pos.data(), int(pos.size()), restart, bpr,
                      scan, false, true);
    if (n < 4)
      return progressive::encode(data, size, limit, workers, out, length, prefix);
    if (size_t(pos[1]) > kMaxHeader)
      return 0;
    dct::Codes codes;
    if (!codes.build(scan))
      return 0;
    std::array<dct::Packet, kStripCount> packets;
    Bytes tables;
    if (!dct::pack_scan(data, int(end), workers, scan, pos.data(), n, bpr,
                        !restart, packets, tables)) {
      if (restart)
        return 0;
      Scan full;
      n = scan_rows(data, int(end), pos.data(), int(pos.size()), restart, bpr,
                    full);
      if (n < 14 || !dct::pack_scan(data, int(end), workers, full, pos.data(),
                                    n, bpr, false, packets, tables))
        return 0;
    }
    Bytes hdr{'N', 'J', 'D', '4'};
    push_word(hdr, pos[1]);
    push_word(hdr, uint32_t(size - end));
    size_t total = size_t(pos[1]) + (size - end) + tables.size();
    for (const auto &p : packets) {
      push_word(hdr, p.units);
      push_word(hdr, uint32_t(p.raw));
      push_word(hdr, uint32_t(p.wire.size()));
      total += p.wire.size();
    }
    total += hdr.size();
    // Allow for savings from the cheaper JPEG escape and run path.
    if (total > limit || total + size / 64 >= size ||
        dct::prefer_blocks(data, size, total))
      return 0;
    Buffer result(static_cast<uint8_t *>(std::malloc(total + prefix)), nr_free);
    if (!result)
      return 0;
    uint8_t *p = result.get() + prefix;
    memcpy(p, hdr.data(), hdr.size());
    p += hdr.size();
    memcpy(p, data, pos[1]);
    p += pos[1];
    memcpy(p, data + end, size - end);
    p += size - end;
    memcpy(p, tables.data(), tables.size());
    p += tables.size();
    for (const auto &packet : packets) {
      memcpy(p, packet.wire.data(), packet.wire.size());
      p += packet.wire.size();
    }
    *out = result.release();
    *length = total;
    return 1;
  } catch (...) {
    return 0;
  }
}

extern "C" int nr_encode_dct(const uint8_t *data, size_t size, size_t limit,
                             unsigned workers, uint8_t **out,
                             size_t *length) noexcept {
  return encode_dct_payload(data, size, limit, workers, out, length, 0);
}

extern "C" int nr_encode_dct_record(const uint8_t *data, size_t size,
                                    size_t limit, unsigned workers,
                                    uint8_t **out, size_t *length) noexcept {
  constexpr size_t prefix = 5;
  if (!encode_dct_payload(data, size, limit > prefix ? limit - prefix : 0,
                          workers, out, length, prefix))
    return 0;
  (*out)[0] = 15;
  for (unsigned i = 0; i < 4; ++i)
    (*out)[1 + i] = uint8_t(*length >> (8 * i));
  *length += prefix;
  return 1;
}

extern "C" int nr_decode_dct(const uint8_t *src, size_t n, size_t expected,
                             size_t peak, uint8_t **out,
                             size_t *length) noexcept {
  constexpr size_t hdr = 12 + kStripCount * 12;
  if (out)
    *out = nullptr;
  if (length)
    *length = 0;
  if (src && out && length && n >= 5 && !memcmp(src, "NJP1", 4)) {
    try {
      return progressive::decode(src, n, expected, peak, out, length);
    } catch (...) { return 0; }
  }
  if (!src || !out || !length || n < hdr || n >= expected ||
      expected < (256u << 10) || expected > dct::kImage ||
      peak < expected + dct::kWorkspace ||
      (memcmp(src, "NJD1", 4) && memcmp(src, "NJD2", 4) &&
       memcmp(src, "NJD3", 4) && memcmp(src, "NJD4", 4)))
    return 0;
  const bool counted = src[3] != '1';
  try {
    size_t head = word(src + 4), tail = word(src + 8);
    if (head > kMaxHeader || tail > kMaxTail || head + tail > n - hdr ||
        head + tail + 2 > expected)
      return 0;
    Scan scan;
    int dummy[12], bpr = 0;
    bool dr = false;
    if (!scan_rows(src + hdr, int(head), dummy, 12, dr, bpr, scan, true))
      return 0;
    dct::Codes codes;
    if (!codes.build(scan))
      return 0;
    size_t pos = hdr + head + tail, raw = head;
    using Shared = dct::counted::CountedReader<true, true>;
    std::unique_ptr<Shared> models;
    if (src[3] == '4') {
      models = std::make_unique<Shared>();
      if (!models->tables(src + pos, n - pos))
        return 0;
      pos = size_t(models->p - src);
    }
    unsigned unit = 0;
    const unsigned total = scan.rows * scan.cols;
    std::array<dct::Packet, kStripCount> packets;
    for (size_t i = 0; i < packets.size(); ++i) {
      auto &part = packets[i];
      auto p = src + 12 + 12 * i;
      part.first = unit;
      part.units = word(p);
      if (!counted) {
        if (part.units > scan.rows)
          return 0;
        part.units *= scan.cols;
      }
      part.raw = word(p + 4);
      part.stored = word(p + 8);
      if (!part.units || part.units > total - unit || part.raw > dct::kPart ||
          part.raw > expected - raw || !part.stored ||
          part.stored >= part.raw || part.stored > n - pos ||
          (scan.interval && unit % scan.interval))
        return 0;
      unit += part.units;
      part.data = src + pos;
      pos += part.stored;
      raw += part.raw;
    }
    if (unit != total || pos != n || raw + tail + 2 != expected)
      return 0;
    Buffer result(static_cast<uint8_t *>(std::malloc(expected)), nr_free);
    if (!result)
      return 0;
    memcpy(result.get(), src + hdr, head);
    uint8_t *p = result.get() + head;
    for (auto &part : packets) {
      part.output = p;
      p += part.raw;
    }
    if (!dct::schedule(packets.size(), packets.size(), [&](size_t i) {
          using namespace dct;
          if (!counted)
            return unpack_packet<Reader>(scan, codes, packets[i]);
          if (models)
            return unpack_packet<Shared>(scan, codes, packets[i], models.get());
          if (src[3] == '3')
            return unpack_packet<dct::counted::CountedReader<true>>(
                scan, codes, packets[i]);
          return unpack_packet<dct::counted::CountedReader<false>>(
              scan, codes, packets[i]);
        }))
      return 0;
    *p++ = 255;
    *p++ = 217;
    memcpy(p, src + hdr + head, tail);
    *out = result.release();
    *length = expected;
    return 1;
  } catch (...) {
    return 0;
  }
}
