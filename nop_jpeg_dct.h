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
template <typename Job>
bool schedule(size_t count, size_t workers, Job job) {
#if defined(__APPLE__)
  workers = std::clamp<size_t>(workers, 1, count);
  struct Batch {
    Job &call;
    size_t count, step;
    bool ok[kStripCount]{};
  } batch{job, count, workers};
  dispatch_apply_f(workers, DISPATCH_APPLY_AUTO, &batch, [](void *ptr, size_t i) {
    auto &b = *static_cast<Batch *>(ptr);
    try {
      for (size_t j = i; j < b.count; j += b.step)
        if (!b.call(j)) return;
      b.ok[i] = true;
    } catch (...) { /* Allocation failure declines the whole frame. */ }
  });
  for (size_t i = 0; i < workers; ++i)
    if (!batch.ok[i]) return false;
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
            if (c.width) return false;  // Ambiguous re-encoding.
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
    std::array<uint8_t,64> b{};
    for (unsigned i=0; i<64; ++i)
      b[i] = (i>1) + (i>3) + (i>6) + (i>10) + (i>21);
    return b;
  }();
  unsigned band = bands[pos];
  return 6 + 18 * (comp != 0) + 3 * band + (width > 1) + (width > 3);
}
struct Event {
  uint8_t symbol, context;
  uint16_t amplitude;
};
struct Range {
  uint16_t start, freq;
};

struct Writer {
  unsigned counts[kContexts][256]{};
  Range ranges[kContexts][256];
  std::unique_ptr<Event[]> tokens;
  size_t length = 0, capacity;

  explicit Writer(size_t n) : tokens(new Event[2*n]), capacity(2*n) {}
  int read(Bits &bits, const Huffman &h, unsigned ctx) {
    int s = bits.symbol(h);
    if (s < 0 || length == capacity) return -1;
    unsigned mask = (1u << (s & 15)) - 1;
    tokens[length++] = Event{uint8_t(s), uint8_t(ctx),
                            uint16_t((bits.bits >> bits.count) & mask)};
    ++counts[ctx][s];
    return s;
  }

  void model(Bytes &out) {
    for (unsigned ctx = 0; ctx < kContexts; ++ctx) {
      unsigned active = 0, total = 0;
      for (unsigned count : counts[ctx]) {
        total += count;
        active += count != 0;
      }
      out.push_back(uint8_t(active));
      unsigned start = 0, sum = 0, seen = 0;
      for (unsigned s = 0; s < 256; ++s) {
        unsigned count = counts[ctx][s];
        if (!count) continue;
        sum += count;
        unsigned end = ++seen + uint64_t(sum) * (kTotal - active) / total;
        ranges[ctx][s] = Range{uint16_t(start), uint16_t(end - start)};
        out.push_back(uint8_t(s));
        out.push_back(uint8_t(end - start));
        out.push_back(uint8_t((end - start) >> 8));
        start = end;
      }
    }
  }

  bool encode(Bytes &out, size_t budget) {
    model(out);
    if (out.size() + 8 >= budget) return false;
    // Two interleaved rANS states. Amplitude bits are bypass bits and
    // therefore keep both signs and every original magnitude bit.
    std::unique_ptr<uint16_t[]> buf(new uint16_t[budget/2]);
    size_t cursor = budget/2;
    uint32_t states[2] = {kMin, kMin};
    while (length) {
      const Event &e = tokens[--length];
      auto r = ranges[e.context][e.symbol];
      uint32_t x = states[length & 1];
      unsigned width = e.symbol & 15;
      if ((uint64_t(x) << width) >> 32) {
        if (!cursor) return false;
        buf[--cursor] = uint16_t(x);
        x >>= 16;
      }
      x = (x << width) | e.amplitude;
      if ((x >> (32 - kScale)) >= r.freq) {
        if (!cursor) return false;
        buf[--cursor] = uint16_t(x);
        x >>= 16;
      }
      unsigned q = x / r.freq;
      states[length & 1] = (q << kScale) + x - q * r.freq + r.start;
    }
    push_word(out, states[0]);
    push_word(out, states[1]);
    if (out.size() + (budget/2 - cursor)*2 >= budget) return false;
    out.reserve(out.size() + (budget/2 - cursor)*2);
    for (; cursor < budget/2; ++cursor) {
      out.push_back(uint8_t(buf[cursor]));
      out.push_back(uint8_t(buf[cursor] >> 8));
    }
    return true;
  }
};

struct Entry {
  uint32_t packed;  // Symbol, frequency minus one and slot within the range.
};
struct Reader {
  std::unique_ptr<Entry[]> entries{new Entry[kContexts*kTotal]};
  bool active[kContexts]{};
  uint32_t states[2]{};
  unsigned which = 0;
  const uint8_t *p, *end;
  bool init(const uint8_t *src, size_t n) {
    p = src; end = src + n;
    for (unsigned ctx = 0; ctx < kContexts; ++ctx) {
      if (p == end) return false;
      unsigned count = *p++;
      if (!count) continue;
      if (size_t(end - p) < 3 * count) return false;
      unsigned total = 0;
      int last = -1;
      for (unsigned i = 0; i < count; ++i) {
        int s = p[0];
        unsigned f = p[1] + 256u * p[2];
        p += 3;
        if (s <= last || !f || total + f > kTotal) return false;
        last = s;
        auto *base = entries.get() + ctx*kTotal + total;
        for (unsigned j = 0; j < f; ++j)
          base[j] = Entry{(j << 20) | ((f-1) << 8) | unsigned(s)};
        total += f;
      }
      if (total != kTotal) return false;
      active[ctx] = true;
    }
    if (end - p < 8 || ((end - p) & 1)) return false;
    states[0] = word(p); states[1] = word(p + 4); p += 8;
    return states[0] >= kMin && states[1] >= kMin;
  }
  bool refill(uint32_t &x) {
    if (x < kMin) {
      if (end - p < 2) return false;
      x = (x << 16) | (p[1] << 8) | p[0];
      p += 2;
    }
    return true;
  }
  int read(unsigned ctx, unsigned &amplitude) {
    if (!active[ctx]) return -1;
    uint32_t &x = states[which];
    which ^= 1;
    unsigned v = entries[ctx*kTotal + (x & (kTotal-1))].packed;
    x = (x >> kScale) * (1 + ((v >> 8) & (kTotal-1))) + (v >> 20);
    if (!refill(x)) return -1;
    unsigned width = v & 15;
    amplitude = x & ((1u << width) - 1);
    x >>= width;
    return refill(x) ? int(v & 255) : -1;
  }
  bool done() const { return p == end && states[0] == kMin && states[1] == kMin; }
};

struct Emit {
  uint8_t *p, *end;
  uint64_t bits = 0;
  unsigned count = 0;
  bool append(unsigned v, unsigned width) {
    bits = (bits << width) | v;
    count += width;
    while (count >= 8) {
      count -= 8;
      const uint8_t b = uint8_t(bits >> count);
      if (p == end) return false;
      *p++ = b;
      if (b == 255) {
        if (p == end) return false;
        *p++ = 0;
      }
    }
    return true;
  }
  bool symbol(Code c, unsigned width, unsigned amplitude) {
    return c.width && append((unsigned(c.bits) << width) | amplitude, c.width + width);
  }
  bool pad() { return !count || append((1u << (8-count))-1, 8-count); }
};

struct Packet {
  unsigned first = 0, rows = 0;
  size_t raw = 0, stored = 0;
  const uint8_t *data = nullptr;
  uint8_t *output = nullptr;
  Bytes wire;
};

// DRI is counted in MCUs. Each packet starts on an MCU row and either a
// restart boundary or a byte boundary. Internal cuts never add padding.
template<bool Encode>
bool transcode(const Scan &scan, const Codes &codes, Packet &part) {
  const auto *src = part.data;
  const size_t n = part.raw;
  std::unique_ptr<Writer> writer;
  std::unique_ptr<Reader> reader;
  Bits bits{src, src, src + (Encode ? n : part.stored)};
  Emit emit{part.output, Encode ? nullptr : part.output+n};
  if constexpr (Encode) writer = std::make_unique<Writer>(n);
  else {
    reader = std::make_unique<Reader>();
    if (!reader->init(src, part.stored)) return false;
  }
  unsigned activity[4]{};
  auto symbol = [&](unsigned ac, unsigned table, unsigned ctx) -> int {
    if constexpr (Encode) {
      return writer->read(bits, scan.tables[ac][table], ctx);
    } else {
      unsigned amplitude;
      int s = reader->read(ctx, amplitude);
      if (s < 0 || !emit.symbol(codes.lookup[ac][table][s], s & 15, amplitude))
        return -1;
      return s;
    }
  };
  const unsigned start = part.first * scan.cols;
  const unsigned stop = start + part.rows * scan.cols;
  const unsigned total = scan.rows * scan.cols;
  for (unsigned mcu = start; mcu < stop; ++mcu) {
    for (unsigned i = 0; i < scan.blocks; ++i) {
      unsigned c = scan.ids[i];
      int d = symbol(0, scan.dc[c], dc_context(c,activity[c]));
      if (d < 0 || d > 11) return false;
      // A busy previous block or dense AC prefix raises the predicted category.
      unsigned used = 0, width = d + (activity[c] > 3);
      for (unsigned j = 1; j < 64; ++j) {
        int s = symbol(1, scan.ac[c], ac_context(c,j,width));
        if (!s) break;
        if (s < 0 || (s & 15) > 10 || (!(s & 15) && s != 240)) return false;
        j += s >> 4;
        if (j >= 64) return false;
        width = (s & 15) + (used >= 3 && 2*used >= j);
        ++used;
      }
      activity[c] = used;
    }
    const bool last = mcu + 1 == total;
    if (!last && (!scan.interval || (mcu+1) % scan.interval)) continue;
    unsigned marker = last ? 0 : 208 + (((mcu+1) / scan.interval - 1) & 7);
    if constexpr (Encode) {
      if (bits.count > 7 || ((bits.bits+1) & ((1u << bits.count)-1))) return false;
      bits.count = 0;
      if (!last) {
        if (bits.end - bits.p < 2 || bits.p[0] != 255 || bits.p[1] != marker) return false;
        bits.p += 2;
      }
    } else {
      if (!emit.pad()) return false;
      if (!last) {
        if (emit.end - emit.p < 2) return false;
        *emit.p++ = 255; *emit.p++ = uint8_t(marker);
      }
    }
  }
  if constexpr (Encode)
    return !bits.count && bits.p == bits.end && writer->encode(part.wire,n);
  else
    return !emit.count && emit.p == emit.end && reader->done();
}
// A flat scan can repeat the same few bytes thousands of times. Even a
// highly skewed DCT model must store amplitude bits. In this case compare
// against the actual Hybrid block payloads, including their framing.
bool prefer_blocks(const uint8_t *data, size_t size, size_t packed) {
  bool repeated = false;
  for (unsigned i = 1; i <= 16 && !repeated; ++i) {
    const uint8_t *probe = data + size*i/17;
    for (unsigned distance = 1; distance <= 32; ++distance)
      if (!memcmp(probe, probe-distance, 48)) {
        repeated = true;
        break;
      }
  }
  if (!repeated) return false;
  constexpr size_t block = 1u << 20;
  std::unique_ptr<uint8_t[]> scratch(new uint8_t[std::min(block, size)]);
  size_t total = 0;
  while (size) {
    const size_t n = std::min(block, size);
    size_t stored = nop_jpeg_escape_pack(data, n, scratch.get());
    if (!stored) stored = nop_jpeg_fast_deflate(data, n, scratch.get());
    total += 5 + (stored ? stored : n);
    if (total > packed + 5) return false;
    data += n;
    size -= n;
  }
  return true;
}
} // namespace dct
} // namespace

extern "C" int nr_encode_dct(const uint8_t *data, size_t size, size_t limit,
                             unsigned workers, uint8_t **out, size_t *length) noexcept {
  if (out) *out = nullptr;
  if (length) *length = 0;
  if (!data || !out || !length || !workers || !limit ||
      size < (256u << 10) || size > dct::kImage) return 0;
  try {
    size_t end = size;
    while (size - end <= kMaxTail &&
           (data[end-2] != 255 || data[end-1] != 217)) --end;
    if (size - end > kMaxTail) return 0;
    Scan scan;
    std::array<int,4+8192*2> pos;
    bool restart = false;
    int bpr = 0;
    int n = scan_rows(data, int(end), pos.data(), int(pos.size()), restart, bpr, scan);
    if (n < 14 || size_t(pos[1]) > kMaxHeader) return 0;
    std::array<Cut,kStripCount+1> cuts;
    if (!select_cuts(pos.data(), n, int(end), bpr, kStripCount, true, cuts, true) &&
        !select_cuts(pos.data(), n, int(end), bpr, kStripCount, false, cuts, true)) return 0;
    dct::Codes codes;
    if (!codes.build(scan)) return 0;
    std::array<dct::Packet,kStripCount> packets;
    for (size_t i = 0; i < packets.size(); ++i) {
      auto &part = packets[i];
      part.first = cuts[i].row;
      part.rows = cuts[i+1].row - part.first;
      part.raw = cuts[i+1].offset - cuts[i].offset;
      if (part.raw > dct::kPart) return 0;
      part.data = data + cuts[i].offset;
    }
    if (!dct::schedule(packets.size(), workers, [&](size_t i) {
          return dct::transcode<true>(scan, codes, packets[i]);
        })) return 0;
    Bytes hdr{'N','J','D','1'};
    push_word(hdr, pos[1]); push_word(hdr, uint32_t(size-end));
    size_t total = size_t(pos[1]) + (size-end);
    for (const auto &p : packets) {
      push_word(hdr, p.rows); push_word(hdr, uint32_t(p.raw));
      push_word(hdr, uint32_t(p.wire.size()));
      total += p.wire.size();
    }
    total += hdr.size();
    // Allow for savings from the cheaper JPEG escape and run path.
    if (total > limit || total + size/64 >= size ||
        dct::prefer_blocks(data, size, total)) return 0;
    Buffer result(static_cast<uint8_t *>(std::malloc(total)), nr_free);
    if (!result) return 0;
    uint8_t *p = result.get();
    memcpy(p,hdr.data(),hdr.size()); p += hdr.size();
    memcpy(p,data,pos[1]); p += pos[1];
    memcpy(p,data+end,size-end); p += size-end;
    for (const auto &packet : packets) {
      memcpy(p,packet.wire.data(),packet.wire.size()); p += packet.wire.size();
    }
    *out = result.release(); *length = total;
    return 1;
  } catch (...) { return 0; }
}

extern "C" int nr_decode_dct(const uint8_t *src, size_t n, size_t expected,
                             size_t peak, uint8_t **out, size_t *length) noexcept {
  constexpr size_t hdr = 12 + kStripCount*12;
  if (out) *out = nullptr;
  if (length) *length = 0;
  if (!src || !out || !length || n < hdr || n >= expected ||
      expected < (256u << 10) || expected > dct::kImage ||
      peak < expected + dct::kWorkspace || memcmp(src,"NJD1",4)) return 0;
  try {
    size_t head = word(src+4), tail = word(src+8);
    if (head > kMaxHeader || tail > kMaxTail || head+tail > n-hdr ||
        head+tail+2 > expected) return 0;
    Scan scan;
    int dummy[12], bpr = 0;
    bool dr = false;
    if (!scan_rows(src+hdr,int(head),dummy,12,dr,bpr,scan,true)) return 0;
    dct::Codes codes;
    if (!codes.build(scan)) return 0;
    size_t pos = hdr + head + tail, raw = head;
    unsigned row = 0;
    std::array<dct::Packet,kStripCount> packets;
    for (size_t i = 0; i < packets.size(); ++i) {
      auto &part = packets[i];
      auto p = src+12+12*i;
      part.first = row;
      part.rows = word(p); part.raw = word(p+4); part.stored = word(p+8);
      if (!part.rows || part.rows > scan.rows-row || part.raw > dct::kPart ||
          part.raw > expected-raw || !part.stored || part.stored >= part.raw ||
          part.stored > n-pos ||
          (scan.interval && (row*scan.cols) % scan.interval)) return 0;
      row += part.rows;
      part.data = src+pos;
      pos += part.stored;
      raw += part.raw;
    }
    if (row != scan.rows || pos != n || raw+tail+2 != expected) return 0;
    Buffer result(static_cast<uint8_t *>(std::malloc(expected)), nr_free);
    if (!result) return 0;
    memcpy(result.get(),src+hdr,head);
    uint8_t *p = result.get()+head;
    for (auto &part : packets) { part.output = p; p += part.raw; }
    if (!dct::schedule(packets.size(),packets.size(),[&](size_t i) {
          return dct::transcode<false>(scan,codes,packets[i]);
        })) return 0;
    *p++ = 255; *p++ = 217;
    memcpy(p,src+hdr+head,tail);
    *out = result.release(); *length = expected;
    return 1;
  } catch (...) { return 0; }
}
