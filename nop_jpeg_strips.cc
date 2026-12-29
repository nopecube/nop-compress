// SPDX-License-Identifier: GPL-3.0-only
// Eligible interleaved, sequential Huffman JPEGs can be split where the
// entropy stream ends an MCU row on an exact byte boundary.
#include "nop_brunsli_bridge.h"
#include <array>
#include <cstdlib>
#include <future>
#include <memory>
#include <vector>

#include <algorithm>
#include <climits>
#include <cstdint>
#include <cstring>

namespace {

struct Huffman {
  int first[17]{}, count[17]{}, offset[17]{};
  uint8_t values[256]{};
  static constexpr unsigned kLookupBits = 11;
  static constexpr unsigned kLookupSize = 1u << kLookupBits;
  uint16_t fast[kLookupSize]{};
  static constexpr unsigned kGroupBits = 14;
  static constexpr unsigned kGroupSize = 1u << kGroupBits;
  std::vector<uint16_t> groups;

  // Group complete AC codes (including their amplitudes) under a single
  // prefix. Each entry stores the bit count, EOB flag and number of DCT
  // positions advanced. Only active tables without restart cuts need this.
  void group_codes() {
    if (!groups.empty())
      return;
    groups.resize(kGroupSize);
    for (unsigned a = 0; a < kGroupSize; ++a) {
      unsigned used = 0, advance = 0;
      while (used < kGroupBits) {
        const unsigned key =
            ((a << used) & (kGroupSize - 1)) >> (kGroupBits - kLookupBits);
        const uint16_t part = fast[key];
        const unsigned s = part & 255;
        if (!part || (s & 15) > 10 || (!(s & 15) && s && s != 240))
          break;
        const unsigned length = part >> 8;
        if (used && used + length > kGroupBits)
          break;
        used += length;
        if (!s) {
          advance |= 128;
          break;
        }
        advance += 1 + (s >> 4);
        if (advance >= 64)
          break;
      }
      groups[a] = uint16_t((used << 8) | advance);
    }
  }

  bool valid = false;
};
// Read entropy bytes without JPEG stuffing and track unread lookahead bits.
struct Bits {
  const uint8_t *base, *p, *end;
  uint64_t bits = 0;
  unsigned count = 0;

  // A Huffman symbol and its following amplitude occupy at most 27 bits.
  // Fetch four entropy bytes per refill when no JPEG stuffing is present.
  void refill() {
    if (end - p >= 4) {
      const uint32_t v = (uint32_t(p[0]) << 24) | (uint32_t(p[1]) << 16) |
                         (uint32_t(p[2]) << 8) | p[3];
      if (!((~v - 0x01010101u) & v & 0x80808080u)) {
        bits = (bits << 32) | v;
        count += 32;
        p += 4;
        return;
      }
    }
    while (count < 27 && p < end) {
      const uint8_t v = *p;
      if (v == 255) {
        if (end - p < 2 || p[1] != 0)
          break;
        ++p;
      }
      ++p;
      bits = (bits << 8) | v;
      count += 8;
    }
  }

  int symbol(const Huffman &h) {
    if (count < 27)
      refill();
    if (count >= Huffman::kLookupBits) {
      const unsigned index =
          (bits >> (count - Huffman::kLookupBits)) & (Huffman::kLookupSize - 1);
      const uint16_t v = h.fast[index];
      if (v) {
        unsigned used = v >> 8;
        if (used > count)
          return -1;
        count -= used;
        return v & 255;
      }
    }
    int code = 0;
    for (unsigned i = 1; i <= 16 && i <= count; ++i) {
      code = code * 2 + ((bits >> (count - i)) & 1);
      int index = code - h.first[i];
      if (index >= 0 && index < h.count[i]) {
        int s = h.values[h.offset[i] + index];
        const unsigned used = i + (s & 15);
        if (used > count)
          return -1;
        count -= used;
        return s;
      }
    }
    return -1;
  }
  int byte_position() const {
    if (count % 8)
      return -1;
    const uint8_t *q = p;
    for (unsigned n = count; n; n -= 8) {
      --q;
      if (q > base && *q == 0 && q[-1] == 255)
        --q;
    }
    return int(q - base);
  }
};
static unsigned big16(const uint8_t *p) { return unsigned(p[0]) * 256 + p[1]; }
static bool read_huffman_tables(const uint8_t *p, int end,
                                Huffman (&tables)[2][4]) {
  int pos = 0;
  while (pos < end) {
    if (end - pos < 17)
      return false;
    int t = p[pos++];
    if ((t >> 4) > 1 || (t & 15) > 3)
      return false;
    auto &table = tables[t >> 4][t & 15];
    table = Huffman();
    int n = 0, code = 0;
    for (int b = 1; b <= 16; b++) {
      int c = p[pos++];
      table.first[b] = code;
      table.count[b] = c;
      table.offset[b] = n;
      if (code + c > (1 << b) || n + c > 256)
        return false;
      n += c;
      code = (code + c) * 2;
    }
    if (n > end - pos)
      return false;
    memcpy(table.values, p + pos, n);
    pos += n;
    for (unsigned b = 1; b <= Huffman::kLookupBits; b++)
      for (int j = 0; j < table.count[b]; j++) {
        const unsigned shift = Huffman::kLookupBits - b;
        const int a = (table.first[b] + j) << shift;
        const int s = table.values[table.offset[b] + j];
        // Both DC and AC symbols specify the number of additional bits
        // in the low nibble. The row scanner only needs to skip them.
        std::fill_n(table.fast + a, 1 << shift,
                    uint16_t(((b + (s & 15)) << 8) | s));
      }
    table.valid = true;
  }
  return true;
}
struct Scan {
  Huffman tables[2][4];
  unsigned rows = 0, cols = 0, blocks = 0, interval = 0;
  unsigned ids[10]{}, dc[4]{}, ac[4]{};
};

int scan_rows(const uint8_t *p, int size, int *out, int capacity,
              bool &restart_cuts, int &blocks_per_row, Scan &scan,
              bool header_only = false, bool probe_cuts = false) {
  if (size < 10 || p[0] != 255 || p[1] != 216 ||
      (!header_only && (p[size - 2] != 255 || p[size - 1] != 217)) || capacity < 11)
    return 0;
  auto &tables = scan.tables;
  auto &blocks = scan.ids;
  auto &dc = scan.dc;
  auto &ac = scan.ac;
  unsigned ids[4]{}, sub[4]{};
  int restart_interval = 0, nc = 0, block_count = 0, height_pos = 0, width = 0,
      height = 0, hmax = 0, vmax = 0, cursor = 2;
  while (cursor < size - 4 && p[cursor] == 255) {
    int marker = p[cursor + 1], length = big16(p + cursor + 2);
    int start = cursor + 4, end = cursor + 2 + length;
    if (length < 2 || end > size - (header_only ? 0 : 2))
      return 0;
    if (marker == 0xc0) {
      if (nc || length < 11 || p[start] != 8)
        return 0;
      height_pos = start + 1;
      height = big16(p + height_pos);
      width = big16(p + height_pos + 2);
      nc = p[start + 5];
      if (!height || !width || nc < 1 || nc > 4 || length != 8 + 3 * nc)
        return 0;
      for (int i = 0; i < nc; i++) {
        ids[i] = p[start + 6 + 3 * i];
        int sampling = p[start + 7 + 3 * i];
        int h = sampling >> 4, v = sampling & 15;
        if (h < 1 || h > 4 || v < 1 || v > 4)
          return 0;
        hmax = std::max(h, hmax);
        vmax = std::max(v, vmax);
        sub[i] = h * v;
      }
    } else if (marker == 0xc4) {
      if (!read_huffman_tables(p + start, end - start, tables))
        return 0;
    } else if (marker == 0xdd) {
      if (length != 4)
        return 0;
      restart_interval = big16(p + start);
    } else if (marker == 0xda) {
      if (nc < 2 || p[start] != nc || length != 6 + 2 * nc || p[end - 3] ||
          p[end - 2] != 63 || p[end - 1])
        return 0;
      unsigned used = 0;
      for (int i = 0; i < nc; i++) {
        unsigned id = p[start + 1 + 2 * i], sel = p[start + 2 + 2 * i];
        int k = 0;
        while (k < nc && ids[k] != id)
          ++k;
        if (k == nc || used & (1u << k) || (sel >> 4) > 3 || (sel & 15) > 3 ||
            !tables[0][sel >> 4].valid || !tables[1][sel & 15].valid)
          return 0;
        used |= 1u << k;
        dc[k] = sel >> 4;
        ac[k] = sel & 15;
        for (unsigned j = 0; j < sub[k]; j++) {
          if (block_count == 10)
            return 0;
          blocks[block_count++] = k;
        }
      }
      out[0] = height_pos;
      out[1] = end;
      out[2] = height;
      out[3] = vmax * 8;
      int rows = (height + 8 * vmax - 1) / (8 * vmax),
          cols = (width + 8 * hmax - 1) / (8 * hmax);
      if (int64_t(rows) * cols * block_count > 1000000 || rows < 8)
        return 0;
      blocks_per_row = cols * block_count;
      scan.rows = rows;
      scan.cols = cols;
      scan.blocks = block_count;
      scan.interval = restart_interval;
      if (header_only) return end == size ? 4 : 0;
      if (probe_cuts && !restart_interval) return 4;
      if (restart_interval) {
        // An eighth restart resets both predictors and marker numbering.
        // At a row boundary the next scan is itself a standalone JPEG.
        int total = 0, n = 4;
        for (int i = end; i < size - 2; ++i) {
          if (p[i] != 255)
            continue;
          if (++i >= size - 2)
            return 0;
          if (!p[i])
            continue;
          if (p[i] != 0xd0 + (total % 8))
            return 0;
          ++total;
          int64_t mcu = int64_t(total) * restart_interval;
          if (mcu >= int64_t(rows) * cols)
            return 0;
          if (!(total % 8) && !(mcu % cols) && n + 2 <= capacity) {
            out[n++] = int(mcu / cols);
            out[n++] = i + 1;
          }
        }
        if (total != (rows * cols - 1) / restart_interval)
          return 0;
        restart_cuts = true;
        return n;
      }
      for (int i = 0; i < nc; i++)
        tables[1][ac[i]].group_codes();
      Bits bits{p, p + end, p + size - 2};
      int n = 4;
      for (int y = 0; y < rows; y++) {
        for (int x = 0; x < cols; x++)
          for (int b = 0; b < block_count; b++) {
            int k = blocks[b];
            int d = bits.symbol(tables[0][dc[k]]);
            if (d < 0 || d > 11)
              return 0;
            const Huffman &table = tables[1][ac[k]];
            for (int j = 1; j < 64; j++) {
              if (bits.count < 27)
                bits.refill();
              if (bits.count >= 27) {
                const unsigned key = (bits.bits >> (bits.count - Huffman::kGroupBits)) &
                                     (Huffman::kGroupSize - 1);
                const unsigned group = table.groups[key];
                // Never consume a symbol belonging to the next block.
                // The scalar reader handles long codes and boundary cases.
                if (group && j + int(group & 127) < 64) {
                  bits.count -= group >> 8;
                  if (group & 128)
                    break;
                  j += (group & 127) - 1;
                  continue;
                }
              }
              int s = bits.symbol(table);
              if (s == 0)
                break;
              if (s < 0 || (s & 15) > 10 || (!(s & 15) && s != 240))
                return 0;
              j += s >> 4;
              if (j >= 64)
                return 0;
            }
          }
        int pos = bits.byte_position();
        if (pos >= 0 && y + 1 < rows && n + 2 <= capacity) {
          out[n++] = y + 1;
          out[n++] = pos;
        }
      }
      if (bits.p != bits.end || bits.count > 7)
        return 0;
      return n;
    } else if (marker != 0xdb && marker != 0xfe &&
               !(marker >= 0xe0 && marker <= 0xef))
      return 0;
    cursor = end;
  }
  return 0;
}

constexpr size_t kLimit = 64u << 20;
constexpr size_t kMaxHeader = 64u << 10;
constexpr size_t kMaxTail = 1024;
constexpr size_t kStripCount = 6;
constexpr uint8_t kMagic[] = {'N', 'J', 'S', '2'};
constexpr uint8_t kLegacyMagic[] = {'N', 'J', 'S', '1'};
constexpr uint8_t kBrunsli[] = {10, 4, 0x42, 0xd2, 0xd5, 0x4e};
using Bytes = std::vector<uint8_t>;
using Buffer = std::unique_ptr<uint8_t, decltype(&nr_free)>;

void push_word(Bytes &bytes, uint32_t value) {
  for (unsigned i = 0; i < 4; i++)
    bytes.push_back(static_cast<uint8_t>(value >> (8 * i)));
}
uint32_t word(const uint8_t *p) {
  return uint32_t(p[0]) | (uint32_t(p[1]) << 8) | (uint32_t(p[2]) << 16) |
         (uint32_t(p[3]) << 24);
}
struct Cut {
  int row;
  int offset;
};

template <class Job> bool run_strips(size_t count, size_t workers, Job job) {
  workers = std::clamp<size_t>(workers, 1, count);
  auto group = [&](size_t start) {
    for (size_t strip = start; strip < count; strip += workers) {
      if (!job(strip))
        return false;
    }
    return true;
  };
  std::array<std::future<bool>, kStripCount - 1> jobs;
  for (size_t i = 1; i < workers; ++i)
    jobs[i - 1] = std::async(std::launch::async, group, i);
  bool ok = group(0);
  for (size_t i = 1; i < workers; ++i)
    if (!jobs[i - 1].get())
      ok = false;
  return ok;
}

// Choose nearby whole-row boundaries by entropy byte count. On sparse
// cut lists row spacing remains a useful fallback. Check every lane budget
// before launching any of the expensive Brunsli jobs.
bool select_cuts(const int *positions, int n, int end, int blocks_per_row,
                 size_t count, bool by_bytes,
                 std::array<Cut, kStripCount + 1> &cuts, bool dct = false) {
  if (n < int(4 + 2 * (count - 1)))
    return false;
  const int head = positions[1], height = positions[2], row_height = positions[3];
  const int rows = (height + row_height - 1) / row_height;
  cuts[0] = {0, head};
  cuts[count] = {rows, end - 2};
  for (size_t i = 1; i < count; i++) {
    const int target = by_bytes ? head + int((end - 2 - head) * i / count)
                                : int(rows * i / count);
    int best = 4;
    // DCT packets need complete, nonempty rows but do not need independent
    // Brunsli memory estimates. Keep one cut for every remaining packet.
    if (dct)
      while (best < n && positions[best] <= cuts[i-1].row) best += 2;
    int ceiling = dct ? n - 2 * int(count-i-1) : n;
    if (best >= ceiling) return false;
    for (int j = best + 2; j < ceiling; j += 2) {
      if (std::abs(positions[j + by_bytes] - target) <
          std::abs(positions[best + by_bytes] - target))
        best = j;
    }
    cuts[i] = {positions[best], positions[best + 1]};
  }
  int shortest = INT_MAX, longest = 0;
  for (size_t i = 0; i < count; ++i) {
    const int rows_in_strip = cuts[i + 1].row - cuts[i].row;
    const int length = cuts[i + 1].offset - cuts[i].offset;
    if (length <= 2 || rows_in_strip <= 0 ||
        (!dct && size_t(rows_in_strip) * blocks_per_row > (256u << 20) / count / 256))
      return false;
    shortest = std::min(shortest, length);
    longest = std::max(longest, length);
  }
  return dct || count == 4 || longest <= shortest * 3 / 2;
}

int pack_strips(const uint8_t *data, size_t size, size_t end, size_t limit,
                unsigned workers, const int *positions, bool restarts,
                const std::array<Cut, kStripCount + 1> &cuts,
                size_t strip_count, uint8_t **out, size_t *out_size) {
  const int field = positions[0], head = positions[1], height = positions[2],
            row_height = positions[3];
  struct PackedStrip {
    Buffer bytes{nullptr, nr_free};
    uint32_t raw = 0;
    size_t stored = 0;
  };
  std::array<PackedStrip, kStripCount> chunks;
  auto pack = [&](size_t i) -> bool {
    int a = cuts[i].offset, b = cuts[i + 1].offset;
    if (restarts && i + 1 < strip_count)
      b -= 2;
    Bytes jpeg;
    jpeg.reserve(head + (b - a) + 2);
    jpeg.insert(jpeg.end(), data, data + head);
    int strip_height = std::min(height, cuts[i + 1].row * row_height) -
                       cuts[i].row * row_height;
    jpeg[field] = static_cast<uint8_t>(strip_height >> 8);
    jpeg[field + 1] = static_cast<uint8_t>(strip_height);
    jpeg.insert(jpeg.end(), data + a, data + b);
    jpeg.insert(jpeg.end(), {255, 217});
    PackedStrip &chunk = chunks[i];
    chunk.raw = uint32_t(jpeg.size());
    uint8_t *result = nullptr;
    if (!nr_encode(jpeg.data(), jpeg.size(), jpeg.size(), &result,
                   &chunk.stored))
      return false;
    chunk.bytes.reset(result);
    // Apply the same per-job budget at encode and decode.
    return nr_estimate(result, chunk.stored) <= (256u << 20) / strip_count;
  };
  if (!run_strips(strip_count, workers, pack))
    return 0;
  const uint8_t *magic = strip_count == 4 ? kLegacyMagic : kMagic;
  Bytes wire(magic, magic + 4);
  push_word(wire, head);
  push_word(wire, field);
  push_word(wire, height);
  push_word(wire, uint32_t(size - end));
  push_word(wire, restarts ? 1 : 0);
  for (size_t i = 0; i < strip_count; i++) {
    push_word(wire, chunks[i].raw);
    push_word(wire, uint32_t(chunks[i].stored));
  }
  wire.insert(wire.end(), data + end, data + size);
  // Copy the payloads directly into the final allocation. The intermediate
  // vector never holds anything beyond the header and JPEG tail.
  size_t total = wire.size();
  for (const auto &chunk : chunks)
    total += chunk.stored;
  if (total >= size || total > limit)
    return 0;
  auto *result = static_cast<uint8_t *>(malloc(total));
  if (!result)
    return 0;
  memcpy(result, wire.data(), wire.size());
  size_t offset = wire.size();
  for (size_t i = 0; i < strip_count; ++i) {
    memcpy(result + offset, chunks[i].bytes.get(), chunks[i].stored);
    offset += chunks[i].stored;
  }
  *out = result;
  *out_size = total;
  return 1;
}

int encode_strips(const uint8_t *data, size_t size, size_t limit,
                  unsigned workers, uint8_t **out, size_t *out_size) {
  // Restrict parallel work and duplicated metadata on small inputs.
  if (size < 1u << 20 || size > kLimit || !data || !out || !out_size)
    return 0;
  size_t end = size;
  while (end > size - std::min(size, kMaxTail) - 2 &&
         (data[end - 2] != 255 || data[end - 1] != 217))
    --end;
  if (data[end - 2] != 255 || data[end - 1] != 217)
    return 0;
  // At most 8192 MCU rows fit the 16-bit JPEG height. The first four
  // entries describe the original SOF and SOS, followed by (row, offset).
  std::array<int, 4 + 2 * 8192> positions;
  bool restarts = false;
  int blocks_per_row = 0;
  Scan scan;
  int n = scan_rows(data, int(end), positions.data(), int(positions.size()),
                    restarts, blocks_per_row, scan);
  if (n < 10)
    return 0;
  if (static_cast<size_t>(positions[1]) > kMaxHeader)
    return 0;

  // Reuse the same validated scan if six balanced lanes do not fit.
  std::array<Cut, kStripCount + 1> cuts;
  if (select_cuts(positions.data(), n, int(end), blocks_per_row, kStripCount,
                  true, cuts) &&
      pack_strips(data, size, end, limit, workers, positions.data(), restarts,
                  cuts, kStripCount, out, out_size))
    return 1;
  if (!select_cuts(positions.data(), n, int(end), blocks_per_row, 4, true, cuts) &&
      !select_cuts(positions.data(), n, int(end), blocks_per_row, 4, false, cuts))
    return 0;
  return pack_strips(data, size, end, limit, workers, positions.data(), restarts,
                     cuts, 4, out, out_size);
}
} // namespace

extern "C" int nr_encode_auto(const uint8_t *data, size_t size, size_t limit,
                              unsigned workers, uint8_t **output,
                              size_t *output_size) noexcept {
  try {
    if (encode_strips(data, size, limit, workers, output, output_size))
      return 1;
  } catch (...) {
    // Resource-constrained callers can still use the sequential codec.
  }
  return nr_encode(data, size, limit, output, output_size);
}

extern "C" int nr_decode_strips(const uint8_t *data, size_t size,
                                size_t expected, size_t peak, uint8_t **output,
                                size_t *output_size) noexcept {
  const bool legacy = data && size >= 4 && !memcmp(data, kLegacyMagic, 4);
  const size_t strip_count = legacy ? 4 : kStripCount;
  const size_t header_size = 24 + 8 * strip_count;
  if (!data || !output || !output_size || size < header_size ||
      size > expected || expected > kLimit ||
      (!legacy && memcmp(data, kMagic, 4)) ||
      !peak || peak > (256u << 20))
    return 0;
  try {
    const size_t head = word(data + 4), field = word(data + 8),
                 height = word(data + 12), tail = word(data + 16),
                 restart = word(data + 20);
    if (head < 10 || head > kMaxHeader || field < 2 || field + 2 > head ||
        !height || height > 65535 || restart > 1 || tail > kMaxTail ||
        tail > size - header_size || head + tail + 2 > expected)
      return 0;
    const size_t joins = restart * 2 * (strip_count - 1);
    uint64_t output_length = head + 2 + tail + joins;
    size_t pos = header_size + tail;
    std::array<size_t, kStripCount> raw{}, stored{}, offset{};
    for (size_t i = 0; i < strip_count; i++) {
      raw[i] = word(data + 24 + 8 * i);
      stored[i] = word(data + 28 + 8 * i);
      if (raw[i] <= head + 2 || raw[i] > kLimit ||
          stored[i] < sizeof(kBrunsli) || stored[i] > size - pos ||
          memcmp(data + pos, kBrunsli, sizeof(kBrunsli)))
        return 0;
      output_length += raw[i] - head - 2;
      offset[i] = pos;
      pos += stored[i];
    }
    if (pos != size || output_length != expected)
      return 0;
    std::vector<Buffer> strips;
    strips.reserve(strip_count);
    for (size_t i = 0; i < strip_count; ++i)
      strips.emplace_back(nullptr, nr_free);
    auto expand = [&](size_t i) -> bool {
      uint8_t *result = nullptr;
      size_t length = 0;
      if (!nr_decode(data + offset[i], stored[i], raw[i], kLimit,
                     peak / strip_count, &result, &length))
        return false;
      strips[i].reset(result);
      return length == raw[i] && result[0] == 255 && result[1] == 216 &&
             result[length - 2] == 255 && result[length - 1] == 217;
    };
    if (!run_strips(strip_count, strip_count, expand))
      return 0;
    Buffer result(static_cast<uint8_t *>(malloc(expected)), nr_free);
    if (!result)
      return 0;
    uint8_t *dest = result.get();
    memcpy(dest, strips.front().get(), head);
    dest[field] = static_cast<uint8_t>(height >> 8);
    dest[field + 1] = static_cast<uint8_t>(height);
    size_t written = head, decoded_height = 0;
    for (size_t i = 0; i < strip_count; i++) {
      const uint8_t *src = strips[i].get();
      if (memcmp(src, dest, field) ||
          memcmp(src + field + 2, dest + field + 2, head - field - 2))
        return 0;
      decoded_height += big16(src + field);
      size_t count = raw[i] - head - 2;
      memcpy(dest + written, src + head, count);
      written += count;
      if (restart && i + 1 < strip_count) {
        dest[written++] = 255;
        dest[written++] = 0xd7;
      }
    }
    if (decoded_height != height)
      return 0;
    dest[written++] = 255;
    dest[written++] = 217;
    memcpy(dest + written, data + header_size, tail);
    *output = result.release();
    *output_size = expected;
    return 1;
  } catch (...) {
    return 0;
  }
}

#include "nop_jpeg_dct.h"
