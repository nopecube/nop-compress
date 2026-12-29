// SPDX-License-Identifier: GPL-3.0-only
// Included by nop_jpeg_strips.cc to share its bounded JPEG parser, canonical
// Huffman tables and parallel stripe scheduler. No pixel or inverse DCT step.
#pragma once
#include "nop_jpeg_fast.h"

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
  Code lookup[2][4][256]{};
  bool build(const Scan &scan) {
    for (unsigned ac = 0; ac < 2; ++ac)
      for (unsigned t = 0; t < 4; ++t) {
        const Huffman &h = scan.tables[ac][t];
        for (int i = 1; i <= 16; ++i)
          for (int j = 0; j < h.count[i]; ++j) {
            auto &c = lookup[ac][t][h.values[h.offset[i] + j]];
            if (c.width)
              return false; // Ambiguous re-encoding.
            c = Code{uint16_t(h.first[i] + j), uint8_t(i)};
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
  uint8_t symbol, context;
  uint16_t amplitude;
};
struct Entry {
  uint32_t packed; // Symbol, frequency minus one and slot within the range.
};
struct Emit {
  uint8_t *p, *end;
  uint64_t bits = 0;
  unsigned count = 0;
  // Flush four bytes at a time unless one needs a stuffed zero. Each
  // appended code and amplitude pair fits in 27 bits, with at most 31 pending.
  bool append(unsigned v, unsigned width) {
    bits = (bits << width) | v;
    count += width;
    if (count < 32)
      return true;
    count -= 32;
    const uint32_t wide = uint32_t(bits >> count);
    if (!((~wide - 0x01010101u) & wide & 0x80808080u)) {
      if (end - p < 4)
        return false;
      p[0] = uint8_t(wide >> 24);
      p[1] = uint8_t(wide >> 16);
      p[2] = uint8_t(wide >> 8);
      p[3] = uint8_t(wide);
      p += 4;
      return true;
    }
    for (unsigned i = 0; i < 4; ++i)
      if (!byte(uint8_t(wide >> (24 - 8 * i))))
        return false;
    return true;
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
  bool finish() {
    if (count % 8)
      return false;
    while (count) {
      count -= 8;
      if (!byte(uint8_t(bits >> count)))
        return false;
    }
    return true;
  }
  bool symbol(Code c, unsigned width, unsigned amplitude) {
    return c.width &&
           append((unsigned(c.bits) << width) | amplitude, c.width + width);
  }
  bool pad() {
    unsigned n = (-count) & 7;
    return append((1u << n) - 1, n) && finish();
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
      if (s < 0 || !emit.symbol(codes.lookup[ac][table][s], s & 15, amplitude))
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
constexpr unsigned kModels = 102;
constexpr uint64_t kFloor = uint64_t(1) << 24;
constexpr unsigned kShift = 56 - kScale;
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
struct Range2 {
  uint16_t freq, start;
  unsigned width;
};
struct Writer2 {
  unsigned counts[kModels][256]{};
  Range2 ranges[kModels][256];
  std::unique_ptr<Event[]> tokens;
  size_t length = 0, capacity;
  explicit Writer2(size_t n) : tokens(new Event[2 * n]), capacity(2 * n) {}

  int get(Bits &b, const Huffman &h, unsigned ctx) {
    int s = b.symbol(h);
    if (s < 0 || length == capacity)
      return -1;
    unsigned mask = (1u << (s & 15)) - 1;
    tokens[length++] =
        Event{uint8_t(s), uint8_t(ctx), uint16_t((b.bits >> b.count) & mask)};
    return s;
  }
  bool block(Bits &b, const Scan &scan, unsigned c, unsigned &prev) {
    unsigned dc = dc_context(c, prev);
    int d = get(b, scan.tables[0][scan.dc[c]], dc);
    if (d < 0 || d > 11 || length == capacity)
      return false;
    ++counts[dc][d];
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
    unsigned context = count_context(c, prev, d);
    prev = unsigned(length - index - 1);
    tokens[index] = Event{uint8_t(prev), uint8_t(context), 0};
    ++counts[context][prev];
    for (size_t i = index + 1; i < length; ++i) {
      Event &e = tokens[i];
      e.context = uint8_t(coeff_context(c, e.context, unsigned(length - i)));
      ++counts[e.context][e.symbol];
    }
    return true;
  }

  void model(Bytes &out) {
    for (unsigned ctx = 0; ctx < kModels; ++ctx) {
      unsigned active = 0, total = 0;
      for (unsigned n : counts[ctx]) {
        total += n;
        active += n != 0;
      }
      out.push_back(uint8_t(active));
      unsigned start = 0, sum = 0, seen = 0, next = 0;
      for (unsigned s = 0; s < 256; ++s) {
        unsigned n = counts[ctx][s];
        if (!n)
          continue;
        sum += n;
        // Round the cumulative mass, leaving a slot for each remaining symbol.
        ++seen;
        unsigned end = std::clamp<unsigned>(
            unsigned((uint64_t(sum) * kTotal + (total >> 1)) / total),
            start + 1, kTotal - active + seen);
        unsigned f = end - start;
        unsigned width = ctx >= 6 && ctx < 30 ? 0 : s & 15;
        ranges[ctx][s] = Range2{uint16_t(f), uint16_t(start), width};
        unsigned gap = s - next;
        out.push_back(
            uint8_t((std::min(15u, gap) << 4) | std::min(15u, f - 1)));
        if (gap >= 15)
          out.push_back(uint8_t(gap));
        if (f >= 16) {
          out.push_back(uint8_t(f));
          out.push_back(uint8_t(f >> 8));
        }
        next = s + 1;
        start = end;
      }
    }
  }
  bool encode(Bytes &out, size_t budget) {
    model(out);
    if (out.size() + 16 >= budget)
      return false;
    std::unique_ptr<uint32_t[]> buf(new uint32_t[budget / 4]);
    size_t cursor = budget / 4;
    uint64_t states[2] = {kFloor, kFloor};
    // Spill before adding the bypass bits. The frequency-dependent
    // threshold keeps the combined event in [2^24, 2^56) with at most
    // one 32-bit transfer, even for the widest DC category.
    auto push = [&](unsigned lane) {
      const Event &e = tokens[--length];
      auto r = ranges[e.context][e.symbol];
      uint64_t x = states[lane];
      if (x >= (uint64_t(r.freq) << (kShift - r.width))) {
        if (!cursor)
          return false;
        buf[--cursor] = uint32_t(x);
        x >>= 32;
      }
      x = (x << r.width) | e.amplitude;
      uint64_t q = x / r.freq;
      states[lane] = (q << kScale) + x - q * r.freq + r.start;
      return true;
    };
    if ((length & 1) && !push(0))
      return false;
    while (length)
      if (!push(1) || !push(0))
        return false;
    if (out.size() + 16 + (budget / 4 - cursor) * 4 >= budget)
      return false;
    out.reserve(out.size() + 16 + (budget / 4 - cursor) * 4);
    for (auto x : states) {
      push_word(out, uint32_t(x));
      push_word(out, uint32_t(x >> 32));
    }
    for (; cursor < budget / 4; ++cursor)
      push_word(out, buf[cursor]);
    return true;
  }
};

struct Reader2 {
  std::unique_ptr<Entry[]> entries{new Entry[kModels * kTotal]};
  bool active[kModels]{};
  uint64_t states[2]{};
  unsigned which = 0;
  const uint8_t *p, *end;
  bool init(const uint8_t *src, size_t n) {
    p = src;
    end = src + n;
    for (unsigned ctx = 0; ctx < kModels; ++ctx) {
      if (p == end)
        return false;
      unsigned count = *p++;
      if (!count)
        continue;
      unsigned total = 0, next = 0;
      for (unsigned i = 0; i < count; ++i) {
        if (p == end)
          return false;
        unsigned row = *p++, gap = row >> 4, f = 1 + (row & 15);
        if (gap == 15) {
          if (p == end || *p < 15)
            return false;
          gap = *p++;
        }
        if (f == 16) {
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
        if (ctx < 6    ? s > 11
            : ctx < 30 ? s > 63
                       : ((s & 15) > 10 || (!(s & 15) && s != 240)))
          return false;
        next = s + 1;
        auto *base = entries.get() + ctx * kTotal + total;
        for (unsigned j = 0; j < f; ++j)
          base[j] = Entry{(j << 20) | ((f - 1) << 8) | s};
        total += f;
      }
      if (total != kTotal)
        return false;
      active[ctx] = true;
    }
    if (end - p < 16 || ((end - p) & 3))
      return false;
    for (auto &x : states) {
      x = word(p) | (uint64_t(word(p + 4)) << 32);
      p += 8;
      if (x < kFloor || (x >> 56))
        return false;
    }
    return true;
  }
  template <bool Count> int read(unsigned ctx, unsigned &amp) {
    if (!active[ctx])
      return -1;
    uint64_t &x = states[which];
    which ^= 1;
    unsigned v = entries[ctx * kTotal + (x & (kTotal - 1))].packed;
    x = (x >> kScale) * (1 + ((v >> 8) & (kTotal - 1))) + (v >> 20);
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
    return int(v & 255);
  }
  bool done() const {
    return p == end && states[0] == kFloor && states[1] == kFloor;
  }
  bool block(Emit &emit, const Scan &scan, const Codes &codes, unsigned c,
             unsigned &prev) {
    unsigned amp = 0;
    int d = read<false>(dc_context(c, prev), amp);
    if (d < 0 || !emit.symbol(codes.lookup[0][scan.dc[c]][d], d, amp))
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
      if (s < 0 || !emit.symbol(h[s], s & 15, amp))
        return false;
      pos += 1 + (s >> 4);
    }
    return pos == 64 || (pos < 64 && emit.symbol(h[0], 0, 0));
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
bool pack_packet(const Scan &scan, Packet &part, bool final) {
  Bits bits{part.data, part.data, part.data + part.raw};
  auto writer = std::make_unique<counted::Writer2>(part.raw);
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
      return writer->encode(part.wire, part.raw);
    }
  }
  return false;
}

template <typename Decoder>
bool unpack_packet(const Scan &scan, const Codes &codes, const Packet &part) {
  auto decoder = std::make_unique<Decoder>();
  if (!decoder->init(part.data, part.stored))
    return false;
  Emit emit{part.output, part.output + part.raw};
  unsigned activity[4]{};
  const unsigned stop = part.first + part.units, total = scan.rows * scan.cols;
  for (unsigned i = part.first + 1; i <= stop; ++i) {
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
               std::array<Packet, kStripCount> &packets) {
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
  if (!schedule(packets.size(), workers, [&](size_t i) {
        return pack_packet(scan, packets[i], i + 1 == packets.size());
      }))
    return false;
  unsigned total = 0;
  for (const auto &p : packets)
    total += p.units;
  return total == scan.cols * scan.rows;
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

extern "C" int nr_encode_dct(const uint8_t *data, size_t size, size_t limit,
                             unsigned workers, uint8_t **out,
                             size_t *length) noexcept {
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
    if (n < 4 || size_t(pos[1]) > kMaxHeader)
      return 0;
    dct::Codes codes;
    if (!codes.build(scan))
      return 0;
    std::array<dct::Packet, kStripCount> packets;
    if (!dct::pack_scan(data, int(end), workers, scan, pos.data(), n, bpr,
                        !restart, packets)) {
      if (restart)
        return 0;
      Scan full;
      n = scan_rows(data, int(end), pos.data(), int(pos.size()), restart, bpr,
                    full);
      if (n < 14 || !dct::pack_scan(data, int(end), workers, full, pos.data(),
                                    n, bpr, false, packets))
        return 0;
    }
    Bytes hdr{'N', 'J', 'D', '2'};
    push_word(hdr, pos[1]);
    push_word(hdr, uint32_t(size - end));
    size_t total = size_t(pos[1]) + (size - end);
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
    Buffer result(static_cast<uint8_t *>(std::malloc(total)), nr_free);
    if (!result)
      return 0;
    uint8_t *p = result.get();
    memcpy(p, hdr.data(), hdr.size());
    p += hdr.size();
    memcpy(p, data, pos[1]);
    p += pos[1];
    memcpy(p, data + end, size - end);
    p += size - end;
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

extern "C" int nr_decode_dct(const uint8_t *src, size_t n, size_t expected,
                             size_t peak, uint8_t **out,
                             size_t *length) noexcept {
  constexpr size_t hdr = 12 + kStripCount * 12;
  if (out)
    *out = nullptr;
  if (length)
    *length = 0;
  if (!src || !out || !length || n < hdr || n >= expected ||
      expected < (256u << 10) || expected > dct::kImage ||
      peak < expected + dct::kWorkspace ||
      (memcmp(src, "NJD1", 4) && memcmp(src, "NJD2", 4)))
    return 0;
  const bool counted = src[3] == '2';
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
          return counted
                     ? dct::unpack_packet<dct::counted::Reader2>(scan, codes,
                                                                 packets[i])
                     : dct::unpack_packet<dct::Reader>(scan, codes, packets[i]);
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
