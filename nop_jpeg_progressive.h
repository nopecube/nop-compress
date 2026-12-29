// SPDX-License-Identifier: GPL-3.0-only
// NJP1 recodes first-pass progressive AC scans without decoding refinement
// bits or requantizing the image. All other bytes stay in their original order.
namespace {
namespace progressive {
using namespace dct;
using namespace dct::counted;
constexpr size_t kMinScan = 64u << 10, kMaxScan = 1u << 20;

struct Region {
  size_t start, size;
  unsigned first, last;
  Huffman h;
  Bytes packed;
};

bool make_codes(const Huffman &h, Code *codes) {
  if (!h.valid) return false;
  for (int i = 1; i <= 16; ++i) {
    if (h.first[i] + h.count[i] >= (1 << i)) return false;
    for (int j = 0; j < h.count[i]; ++j) {
      unsigned s = h.values[h.offset[i] + j];
      if (codes[s].width || (s & 15) > 10) return false;
      codes[s] = Code{uint16_t(h.first[i] + j), uint8_t(i)};
    }
  }
  return true;
}

bool compress(Region &r, const uint8_t *data) {
  Code codes[256]{};
  if (!make_codes(r.h, codes)) return false;
  Bits b{data, data, data + r.size};
  auto storage = std::make_unique<Writer3>(2 * r.size);
  auto &w = *storage;
  unsigned prev = 0, blocks = 0;
  // A group is a sequence of explicit AC events plus an implicit EOB
  // when the last event does not reach the band boundary. A single EOB
  // may cover several source blocks. Preserve its extra bits verbatim.
  while (true) {
    if (b.count < 27) b.refill();
    if (b.p == b.end && b.count <= 7) {
      const unsigned pad = (1u << b.count) - 1;
      if ((b.bits & pad) == pad) break;
    }
    if (w.length + 65 > w.capacity) return false;
    size_t mark = w.length++;
    unsigned pos = r.first;
    int run = -1;
    while (pos <= r.last) {
      int s = b.symbol(r.h);
      if (s < 0) return false;
      unsigned width = s & 15;
      if (!width && s != 240) {
        run = s >> 4;
        if (run > 13 || b.count < unsigned(run)) return false;
        break;
      }
      unsigned amp = unsigned(b.bits >> b.count) & ((1u << width) - 1);
      w.tokens[w.length++] = Event{uint8_t(s), uint8_t(pos), uint16_t(amp)};
      pos += 1 + (s >> 4);
    }
    if (pos > r.last + 1) return false;
    unsigned count = unsigned(w.length - mark - 1);
    unsigned ctx = kDc + bucket(prev);
    w.tokens[mark] = Event{uint8_t(count), uint8_t(ctx), 0};
    ++w.counts[ctx][count];
    unsigned last = 0;
    for (size_t i = mark + 1; i < w.length; ++i) {
      Event &e = w.tokens[i];
      e.context = spectral(last > 2, e.context, unsigned(w.length - i));
      ++w.counts[e.context][e.symbol];
      last = e.symbol & 15;
    }
    if (run >= 0) {
      b.count -= unsigned(run);
      unsigned amp = unsigned(b.bits >> b.count) & ((1u << run) - 1);
      unsigned endctx = bucket(count);
      w.tokens[w.length++] = Event{uint8_t(run), uint8_t(endctx), uint16_t(amp)};
      ++w.counts[endctx][run];
    }
    prev = count;
    ++blocks;
  }
  Bytes buf;
  push_word(buf, blocks);
  buf.push_back(uint8_t(r.first));
  buf.push_back(uint8_t(r.last));
  unsigned entries = 0;
  for (unsigned i = 1; i <= 16; ++i) {
    buf.push_back(uint8_t(r.h.count[i]));
    entries += r.h.count[i];
  }
  buf.insert(buf.end(), r.h.values, r.h.values + entries);
  if (!blocks || !w.encode(buf, r.size - 12)) return false;
  r.packed.swap(buf);
  return true;
}

bool expand(const uint8_t *src, size_t n, uint8_t *out, size_t size) {
  if (n < 22) return false;
  unsigned blocks = word(src), first = src[4], last = src[5];
  if (!blocks || blocks > 4 * size || !first || first > last || last > 63)
    return false;
  Code codes[256]{};
  // Ordinary AC events use the packed sequential representation.
  // EOB runs use their high nibble for width, so retain the raw codes.
  uint32_t events[256]{};
  unsigned bit = 0, idx = 22;
  for (unsigned i = 1; i <= 16; ++i) {
    unsigned count = src[5 + i];
    if (bit + count >= (1u << i) || idx + count > n) return false;
    while (count--) {
      unsigned s = src[idx++];
      if (codes[s].width || (s & 15) > 10) return false;
      unsigned width = s & 15;
      events[s] = ((i + width) << 27) | (bit << width);
      codes[s] = Code{uint16_t(bit++), uint8_t(i)};
    }
    bit *= 2;
  }
  CountedReader<true> reader;
  if (!reader.init(src + idx, n - idx)) return false;
  Emit sink{out, out + size};
  unsigned prev = 0, amp = 0;
  while (blocks--) {
    if (!sink.reserve_blocks(1)) return false;
    int count = reader.read<true>(kDc + bucket(prev), amp);
    if (count < 0 || unsigned(count) > last - first + 1) return false;
    unsigned pos = first, width = 0;
#if defined(__clang__)
#pragma clang loop unroll_count(2)
#endif
    for (unsigned i = unsigned(count); i; --i) {
      if (pos > last) return false;
      int s = reader.read<false>(spectral(width > 2, pos, i), amp);
      if (s < 0 || !sink.packed(events[s], amp)) return false;
      pos += 1 + (s >> 4);
      width = s & 15;
    }
    if (pos > last + 1) return false;
    if (pos <= last) {
      int run = reader.read<false>(bucket(count), amp);
      if (run < 0 || run > 13 || !sink.symbol(codes[run << 4], run, amp))
        return false;
    }
    prev = unsigned(count);
  }
  return reader.done() && sink.pad() && sink.p == sink.end;
}

int encode(const uint8_t *src, size_t n, size_t limit, unsigned workers,
           uint8_t **out, size_t *length, size_t prefix) {
  if (src[0] != 255 || src[1] != 216 || src[2] != 255) return 0;
  std::vector<Region> regions;
  Huffman tables[2][4];
  size_t p = 2;
  bool progressive = false;
  for (int m = 0; m < 256 && n - p >= 4 && regions.size() < kStripCount; ++m) {
    if (src[p] != 255) break;
    unsigned marker = src[p + 1], len = big16(src + p + 2);
    if (len < 2 || len > n - p - 2) break;
    const uint8_t *body = src + p + 4;
    p += len + 2;
    if (marker == 194) progressive = true;
    if (marker == 196 && !read_huffman_tables(body, int(len - 2), tables))
      return 0;
    if (marker != 218) continue;
    if (!progressive) return 0;
    size_t start = p;
    while (p < n) {
      auto mark = static_cast<const uint8_t *>(memchr(src + p, 255, n - p));
      if (!mark) return 0;
      p = size_t(mark - src);
      if (n - p < 2 || src[p + 1]) break;
      p += 2;
    }
    if (len != 8 || body[0] != 1 || body[3] == 0 || body[3] > body[4] ||
        body[4] > 63 || body[5] >= 16 || (body[2] & 15) >= 4 ||
        p - start < kMinScan || p - start > kMaxScan) continue;
    regions.push_back(Region{start, p - start, body[3], body[4],
                             tables[1][body[2] & 15], {}});
  }
  if (regions.empty()) return 0;
  if (!schedule(regions.size(), workers, [&](size_t i) {
        compress(regions[i], src + regions[i].start);
        return true;
      })) return 0;
  size_t total = n + 5;
  unsigned count = 0;
  for (const Region &r : regions)
    if (!r.packed.empty()) {
      ++count;
      total -= r.size - r.packed.size() - 12;
    }
  if (!count || total > limit || total + n / 128 >= n ||
      dct::prefer_blocks(src, n, total)) return 0;
  std::unique_ptr<uint8_t, decltype(&std::free)> payload(
      static_cast<uint8_t *>(std::malloc(total + prefix)), std::free);
  if (!payload) return 0;
  auto *q = payload.get() + prefix;
  memcpy(q, "NJP1", 4);
  q[4] = uint8_t(count);
  q += 5;
  auto put = [&](size_t value) {
    for (unsigned i = 0; i < 4; ++i)
      *q++ = uint8_t(value >> (8 * i));
  };
  p = 0;
  for (const Region &r : regions) {
    if (r.packed.empty()) continue;
    put(r.start - p);
    put(r.size);
    put(r.packed.size());
    memcpy(q, src + p, r.start - p);
    q += r.start - p;
    memcpy(q, r.packed.data(), r.packed.size());
    q += r.packed.size();
    p = r.start + r.size;
  }
  if (size_t(q - (payload.get() + prefix)) + n - p != total) return 0;
  memcpy(q, src + p, n - p);
  *out = payload.release();
  *length = total;
  return 1;
}

int decode(const uint8_t *src, size_t n, size_t expected, size_t peak,
           uint8_t **out, size_t *length) {
  unsigned count = src[4];
  if (n >= expected || expected > kImage || expected < (256u << 10) ||
      peak < expected + kWorkspace || !count || count > kStripCount)
    return 0;
  std::unique_ptr<uint8_t, decltype(&std::free)> dst(
      static_cast<uint8_t *>(std::malloc(expected)), std::free);
  if (!dst) return 0;
  struct Job { const uint8_t *src; size_t n, offset, size; };
  Job jobs[kStripCount]{};
  size_t p = 5, cursor = 0;
  for (unsigned i = 0; i < count; ++i) {
    if (n - p < 12) return 0;
    size_t raw = word(src + p), size = word(src + p + 4), stored = word(src + p + 8);
    p += 12;
    if (raw > n - p || raw > expected - cursor || size < kMinScan ||
        size > kMaxScan || size > expected - cursor - raw ||
        stored > n - p - raw || stored + 12 >= size) return 0;
    if (i == 0 && (raw < 3 || memcmp(src + p, "\xff\xd8\xff", 3))) return 0;
    memcpy(dst.get() + cursor, src + p, raw);
    p += raw;
    cursor += raw;
    jobs[i] = Job{src + p, stored, cursor, size};
    p += stored;
    cursor += size;
  }
  if (expected - cursor != n - p) return 0;
  memcpy(dst.get() + cursor, src + p, n - p);
  if (!schedule(count, count, [&](size_t i) {
        auto &j = jobs[i];
        return expand(j.src, j.n, dst.get() + j.offset, j.size);
      })) return 0;
  *out = dst.release();
  *length = expected;
  return 1;
}
} // namespace progressive
} // namespace
