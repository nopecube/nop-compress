// SPDX-License-Identifier: GPL-3.0-only
// Native macOS method-16 transforms. TrueType instructions are never executed.
#include "nop_font_decode.h"

#include <brotli/decode.h>
#include <brotli/encode.h>
#include <dispatch/dispatch.h>
#include <zlib.h>

#if defined(__aarch64__)
#include <arm_neon.h>
#endif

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
using Bytes = std::vector<uint8_t>;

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

// Opcode contexts predict the next instruction from the last byte or a
// frequent pair. Only the model selector and normalized intervals travel
// with the stream. There is no dependency between the six packets.
constexpr uint32_t kOpcodeAns = UINT32_C(1) << 29;
constexpr uint32_t kTriples = UINT32_C(1) << 28;
constexpr unsigned kExtra = 256;
constexpr unsigned kScale = 1024;
constexpr unsigned kLower = 65536;
constexpr unsigned kTripleMethod = 5;
constexpr unsigned kAnsMethod = 4;  // Internal tag, never a method field.

unsigned get16(const uint8_t* p) { return p[0] | (unsigned(p[1]) << 8); }

void put16(uint8_t* p, unsigned v) {
  p[0] = static_cast<uint8_t>(v);
  p[1] = static_cast<uint8_t>(v >> 8);
}

// Four consecutive slices, earlier slices taking any remainder.
size_t slice(size_t n, size_t j) { return n / 4 * j + std::min(j, n % 4); }

struct OpcodeModels {
  uint16_t index[65536];
  OpcodeModels() {
    for (unsigned i = 0; i < 65536; ++i) index[i] = uint8_t(i);
  }
};

// A 16-bit context blends the two older opcodes while preserving the
// immediate predecessor for the backoff model. Collisions share a model.
uint16_t hint_key(uint32_t history) {
  return uint16_t(history + ((history >> 8) & 0xff00) * 197u);
}

bool pack_opcodes(const uint8_t* data, size_t size, uint8_t* output, size_t& capacity) {
  // Sample a bounded number of transitions, with an odd step to avoid
  // locking on the same instruction in common even-length sequences.
  // The stride is at least floor(size / 32768) and at least one.
  // Even a single repeated key receives fewer than 65536 samples.
  const size_t stride = (size / 32768) | 1;
  auto pairs = std::make_unique<uint16_t[]>(65536);
  for (size_t i = 3; i < size; i += stride) {
    const unsigned history = (unsigned(data[i - 3]) << 16) | be16(data + i - 2);
    ++pairs[hint_key(history)];
  }
  // Each extra table costs space. Limit both its minimum usage and the
  // number of tables, even for input with uniformly distributed pairs.
  // Large packets amortize more tables. Use smaller steps there while
  // retaining the original cutoff search for the small selection probe.
  unsigned threshold = unsigned(size / stride / 4096 + 1);
  while (std::count_if(pairs.get(), pairs.get() + 65536,
                       [threshold](unsigned n) { return n >= threshold; }) > int(kExtra))
    threshold += size >= (256u << 10) ? (threshold + 1) / 2 : threshold;
  if (capacity < 2 + 2 * kExtra) return false;
  auto models = std::make_unique<OpcodeModels>();
  unsigned used = 256;
  uint8_t* p = output + 2;
  for (unsigned i = 0; i < 65536; ++i) {
    if (pairs[i] < threshold) continue;
    *p++ = uint8_t(i >> 8);
    *p++ = uint8_t(i);
    models->index[i] = uint16_t(used++);
  }
  put16(output, used - 256);
  using Histogram = std::array<uint32_t, 256>;
  auto tables = std::make_unique<Histogram[]>(used);
  for (unsigned j = 0; j < 4; ++j) {
    uint32_t key = 0;
    for (size_t i = slice(size, j), end = slice(size, j+1); i < end; ++i) {
      ++tables[models->index[hint_key(key)]][data[i]];
      key = (key << 8) | data[i];
    }
  }
  for (unsigned i = 0; i < used; ++i) {
    unsigned total = 0, symbols = 0;
    for (unsigned count : tables[i]) {
      total += count;
      symbols += count != 0;
    }
    if (size_t(output + capacity - p) < 2 + symbols * 3) return false;
    put16(p, symbols); p += 2;
    unsigned sum = 0, start = 0;
    for (unsigned c = 0; c < 256; ++c) {
      unsigned count = tables[i][c];
      if (!count) continue;
      sum += count;
      unsigned end = std::clamp<unsigned>((uint64_t(sum) * kScale + total / 2) / total,
                                          start + 1, kScale - --symbols);
      *p++ = uint8_t(c);
      put16(p, end - start); p += 2;
      tables[i][c] = ((end - start) << 16) | start;
      start = end;
    }
  }
  if (size_t(output + capacity - p) < 16) return false;
  uint8_t* words = output + capacity;
  uint32_t states[4] = {kLower, kLower, kLower, kLower};
  size_t starts[4] = {0, slice(size, 1), slice(size, 2), slice(size, 3)};
  auto put = [&](unsigned j, size_t at) {
    const uint8_t* src = data + starts[j] + at;
    const uint32_t code = at >= 3 ? be32(src - 3) :
        at == 2 ? (be16(src - 2) << 8) | src[0] :
        at == 1 ? be16(src - 1) : *src;
    const unsigned cell = tables[models->index[hint_key(code >> 8)]][uint8_t(code)];
    const unsigned freq = cell >> 16;
    uint32_t x = states[j];
    // Reserve the four terminal states. Stage the low word when room
    // permits and advance the stream only for states that need it.
    const bool emit = (x >> 22) >= freq;
    if (size_t(words - p) >= 18) {
      put16(words - 2, x);
    } else if (emit) {
      return false;
    }
    words -= 2 * emit;
    x = emit ? x >> 16 : x;
    states[j] = (x / freq << 10) + x % freq + (cell & 65535);
    return true;
  };
  for (unsigned j = size % 4; j-- > 0;) if (!put(j, size / 4)) return false;
  for (size_t i = size / 4; i-- > 0;) {
    if (!put(3, i) || !put(2, i) || !put(1, i) || !put(0, i)) return false;
  }
  for (unsigned x : states) {
    put16(p, x); put16(p + 2, x >> 16); p += 4;
  }
  size_t n = output + capacity - words;
  std::memmove(p, words, n);
  capacity = size_t(p - output) + n;
  return true;
}

// Compare the complete model and state overhead on a middle sample.
// Repetitive programs with a small set of instructions tend to favor
// Brotli. Leave a margin for differences across the rest of the font.
bool prefer_opcode_ans(const Bytes& ops) {
  constexpr size_t sample = 48u << 10;
  if (ops.size() < sample) return false;
  const uint8_t* src = ops.data() + (ops.size() - sample) / 2;
  size_t ans = sample, brotli = BrotliEncoderMaxCompressedSize(sample);
  auto tmp = std::make_unique<uint8_t[]>(brotli);
  return pack_opcodes(src, sample, tmp.get(), ans) &&
         BrotliEncoderCompress(2, 17, BROTLI_MODE_GENERIC, sample, src, &brotli, tmp.get()) &&
         ans * 16 < brotli * 15;
}

template<bool triples>
bool unpack_opcodes(const Lane& lane) try {
  const uint8_t* p = lane.src;
  const uint8_t* end = p + lane.stored;
  if (lane.stored < 2) return false;
  unsigned count = get16(p); p += 2;
  if (count > kExtra || size_t(end - p) < 2 * count) return false;
  auto models = std::make_unique<OpcodeModels>();
  for (unsigned i = 0; i < count; ++i) {
    unsigned key = be16(p); p += 2;
    if (models->index[key] >= 256) return false;
    models->index[key] = uint16_t(i + 256);
  }
  // At most two MiB per packet. All-zero entries mark absent contexts.
  auto table = std::make_unique<uint32_t[]>((256 + count) * kScale);
  for (unsigned i = 0; i < 256 + count; ++i) {
    if (end - p < 2) return false;
    unsigned n = get16(p); p += 2;
    if (n > 256 || size_t(end - p) < n * 3) return false;
    unsigned start = 0, last = 0;
    for (unsigned j = 0; j < n; ++j) {
      unsigned c = p[0], freq = get16(p + 1); p += 3;
      if (!freq || freq > kScale - start || (j && c <= last)) return false;
      std::fill_n(table.get() + i * kScale + start, freq, (freq << 18) | (start << 8) | c);
      last = c;
      start += freq;
    }
    if (n && start != kScale) return false;
  }
  if (end - p < 16 || (end - p) % 2) return false;
  uint32_t states[4];
  uint32_t keys[4]{};
  uint8_t* dst[4];
  for (unsigned j = 0; j < 4; ++j) {
    states[j] = le32(p); p += 4;
    if (states[j] < kLower) return false;
    dst[j] = lane.data + slice(lane.size, j);
  }
  auto symbol = [&](unsigned j, size_t at) {
    const uint32_t x = states[j], slot = x & (kScale - 1);
    uint16_t key = triples ? hint_key(keys[j]) : uint16_t(keys[j]);
    const unsigned cell = table[models->index[key] * kScale + slot];
    if (!cell) return false;
    keys[j] = (keys[j] << 8) | uint8_t(cell);
    dst[j][at] = uint8_t(cell);
    uint32_t next = (x >> 10) * (cell >> 18) + slot - ((cell >> 8) & (kScale - 1));
    if (next < kLower) {
      if (end - p < 2) return false;
      next = (next << 16) | get16(p); p += 2;
    }
    states[j] = next;
    return true;
  };
  size_t rounds = lane.size / 4;
  for (size_t i = 0; i < rounds; ++i) {
    if (!symbol(0, i) || !symbol(1, i) || !symbol(2, i) || !symbol(3, i)) return false;
  }
  for (unsigned j = 0; j < lane.size % 4; ++j) if (!symbol(j, rounds)) return false;
  for (unsigned state : states) if (state != kLower) return false;
  return p == end;
} catch (...) { return false; }

bool decode(const Lane& lane) {
  if (lane.method == kAnsMethod) return unpack_opcodes<false>(lane);
  if (lane.method == kTripleMethod) return unpack_opcodes<true>(lane);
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
    size_t i = 0;
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
    // Inclusive prefix XOR over eight consecutive bytes, carrying the
    // last decoded byte into the next word. No alignment assumption.
    for (; i + 8 <= lane.size; i += 8) {
      uint64_t word;
      std::memcpy(&word, lane.data + i, 8);
      word ^= word << 8;
      word ^= word << 16;
      word ^= word << 32;
      word ^= prev * UINT64_C(0x0101010101010101);
      std::memcpy(lane.data + i, &word, 8);
      prev = static_cast<uint8_t>(word >> 56);
    }
#endif
    for (; i < lane.size; ++i) lane.data[i] = (prev ^= lane.data[i]);
  }
  return true;
}

// The offset's high bit identifies the grouped layout. All transforms
// conserve byte counts. Header offsets in either layout are under 32 MiB.
constexpr uint32_t kGrouped = UINT32_C(1) << 31;

// Deinterleave complete records after differencing each column modulo
// 256. The last incomplete record, if any, is copied literally.
template<bool restore>
void columns(const uint8_t* src, uint8_t* dst, size_t n, size_t width) {
  const size_t count = n / width;
  for (size_t j = 0; j < width; ++j) {
    uint8_t prev = 0;
    for (size_t i = 0; i < count; ++i) {
      const size_t row = i * width + j, col = j * count + i;
      if (restore) {
        dst[row] = (prev += src[col]);
      } else {
        dst[col] = src[row] - prev;
        prev = src[row];
      }
    }
  }
  for (size_t i = count * width; i < n; ++i) dst[i] = src[i];
}

#if defined(__aarch64__) && defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
// Four independent (short, same) pairs fit in one table index. The
// forward permutation sends low bytes to the front and high bytes to
// the back. The inverse gathers from the same positions.
struct CoordinateShuffle {
  uint8_t split[16]{};
  uint8_t join[8]{};
  uint8_t low = 0, high = 0;
};
constexpr std::array<CoordinateShuffle, 256> coordinate_shuffles() {
  std::array<CoordinateShuffle, 256> table{};
  for (unsigned key = 0; key < table.size(); ++key) {
    auto& entry = table[key];
    unsigned p = 0;
    for (unsigned j = 0; j < 4; ++j) {
      const unsigned pair = (key >> (2 * j)) & 3;
      if (pair == 2) continue;  // Repeated coordinate.
      if (pair == 0) {
        const unsigned dst = 15 - entry.high++;
        entry.split[dst] = p;
        entry.join[p++] = dst;
      }
      entry.split[entry.low] = p;
      entry.join[p++] = entry.low++;
    }
  }
  return table;
}
constexpr auto kShuffle = coordinate_shuffles();
#endif

// All short magnitudes and the low bytes of long coordinates appear at
// the front in point order. High bytes fill the back in reverse order.
// Flags already describe every width, so no extra split points are needed.
template<bool restore>
bool coordinates(const uint8_t* src, uint8_t* dst, size_t n,
                 const uint8_t* flags, size_t count, unsigned axis) {
  size_t p = 0, front = 0, back = n;
  for (size_t i = 0; i < count; ++i) {
    const unsigned f = flags[i];
#if defined(__aarch64__) && defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
    // Only process runs of four single flags. Sixteen remaining bytes
    // guarantee disjoint 8-byte accesses at both ends of the lane.
    if (count - i >= 4 && n - p >= 16) {
      uint32_t word;
      std::memcpy(&word, flags + i, 4);
      if (!(word & 0x08080808u)) {
        word >>= axis;
        const uint32_t pairs = ((word >> 1) & 0x01010101u) | ((word >> 3) & 0x02020202u);
        const auto& shuffle = kShuffle[(pairs * 0x01041040u) >> 24];
        if (restore) {
          const auto data = vcombine_u8(vld1_u8(src + front), vld1_u8(src + back - 8));
          vst1_u8(dst + p, vqtbl1_u8(data, vld1_u8(shuffle.join)));
        } else {
          const auto data = vqtbl1q_u8(vld1q_u8(src + p), vld1q_u8(shuffle.split));
          vst1_u8(dst + front, vget_low_u8(data));
          vst1_u8(dst + back - 8, vget_high_u8(data));
        }
        front += shuffle.low;
        back -= shuffle.high;
        p += shuffle.low + shuffle.high;
        i += 3;
        continue;
      }
    }
#endif
    unsigned run = 1;
    if (f & 8) {
      if (++i >= count) return false;
      run += flags[i];
    }
    if (f & (2u << axis)) {
      if (run > n - p) return false;
      do {
        if (restore) dst[p++] = src[front++];
        else dst[front++] = src[p++];
      } while (--run);
    } else if (!(f & (16u << axis))) {
      if (2 * run > n - p) return false;
      do {
        if (restore) {
          dst[p++] = src[--back];
          dst[p++] = src[front++];
        } else {
          dst[--back] = src[p++];
          dst[front++] = src[p++];
        }
      } while (--run);
    }
  }
  return p == n;
}

template<bool restore>
bool transform(unsigned idx, const uint8_t* src, uint8_t* dst, size_t len,
               const uint8_t* flags, size_t count) {
  if (idx == 6 || idx == 7)
    return coordinates<restore>(src, dst, len, flags, count, idx - 6);
  columns<restore>(src, dst, len, idx == 0 ? 4 : idx == 2 ? 1 : 2);
  return true;
}

// Each call uses at most eight codec instances, standard Brotli windows only.
// Schedule long lanes first and let the last workers drain the smaller jobs.

// Bit 30 of a grouped offset enables six standalone streams per hint
// lane (9 and 11). Each stores the first five compressed sizes. Its
// final stream consumes the rest. Divide raw bytes at floor(n*j/6).
constexpr uint32_t kPackets = UINT32_C(1) << 30;
constexpr unsigned kSections = 6;
constexpr size_t kPacketMin = 2u << 20;
constexpr unsigned kSectionHeader = (kSections - 1) * 4;

struct Jobs {
  std::array<Lane, kLanes + 2 * (kSections - 1)> lanes;
  unsigned count = 0;
  std::atomic<unsigned> next{0};
  std::atomic<bool> ok{true};
};

void store32(uint8_t* p, uint32_t n) {
  for (unsigned j = 0; j < 4; ++j) p[j] = static_cast<uint8_t>(n >> (8 * j));
}

// Encode independent Brotli streams. The caller concatenates them in field
// order, regardless of which jobs finish first.
struct EncodePart {
  unsigned lane;
  size_t offset, length, stored;
  int quality, window;
  bool independent;
  std::unique_ptr<uint8_t[]> packed;

  size_t cost() const {
    // The longer match search on flags and tables can outweigh a larger
    // coordinate lane. Start those jobs early enough to overlap them.
    if (lane == 12) return 4 * length;
    // Low PUSHW bytes have few short matches. Start this deep search
    // alongside coordinates instead of leaving it to the last worker.
    if (lane == 13 && quality == 4) return 7 * length;
    return length * (quality >= 4 ? 4 : quality >= 2 ? 2 : 1);
  }
};

// Flags may occupy two pieces. Opcode searches are more expensive than
// plain coordinates, so give them up to six independently scheduled jobs.
constexpr unsigned kOpcodeParts = kSections;
constexpr unsigned kMaxParts = kLanes + 1 + (kOpcodeParts - 1) + (kSections - 1);

struct EncodeJobs {
  bool grouped = false;
  bool xor_packets = false;
  bool opcode_ans = false;
  bool word_ans = false;
  std::array<Bytes, kLanes> raw;
  std::array<EncodePart, kMaxParts> parts;
  std::array<EncodePart*, kMaxParts> order;
  unsigned count = 0;
  std::atomic<unsigned> next{0};
  std::atomic<bool> ok{true};
};

bool encode_part(EncodePart& part, const Bytes& lane) {
  const uint8_t* input = lane.data() + part.offset;
  uint8_t* output = part.packed.get();
  if (part.independent || part.length == lane.size()) {
    const size_t capacity = part.stored;
    // The compact table lane retains its original font layout. Other
    // lanes have already been transformed into independent byte streams.
    const auto mode = part.lane == 0 && part.quality == 4
                          ? BROTLI_MODE_FONT : BROTLI_MODE_GENERIC;
    return BrotliEncoderCompress(part.quality, part.window, mode,
                                 part.length, input, &part.stored, output) &&
           part.stored && part.stored <= capacity;
  }
  // FLUSH byte-aligns every non-final part. STREAM_OFFSET omits all
  // subsequent headers. Both readers see one ordinary Brotli stream.
  const bool last = part.offset + part.length == lane.size();
  auto* state = BrotliEncoderCreateInstance(nullptr, nullptr, nullptr);
  if (!state) return false;
  size_t avail = part.length, left = part.stored;
  const bool ok = BrotliEncoderSetParameter(state, BROTLI_PARAM_QUALITY, part.quality) &&
      BrotliEncoderSetParameter(state, BROTLI_PARAM_LGWIN, part.window) &&
      BrotliEncoderSetParameter(state, BROTLI_PARAM_STREAM_OFFSET, part.offset) &&
      BrotliEncoderCompressStream(state, last ? BROTLI_OPERATION_FINISH : BROTLI_OPERATION_FLUSH,
                                  &avail, &input, &left, &output, nullptr) &&
      !avail && !BrotliEncoderHasMoreOutput(state) && (!last || BrotliEncoderIsFinished(state));
  BrotliEncoderDestroyInstance(state);
  part.stored -= left;
  return ok && part.stored;
}

// Compute in reverse so each byte still sees the original predecessor.
// Start every independently decoded piece with a literal.
void xor_differences(uint8_t* bytes, size_t i) {
  if (!i) return;
  while (i > 8) {
    i -= 8;
    uint64_t current, previous;
    std::memcpy(&current, bytes + i, 8);
    std::memcpy(&previous, bytes + i - 1, 8);
    current ^= previous;
    std::memcpy(bytes + i, &current, 8);
  }
  while (--i) bytes[i] ^= bytes[i - 1];
}

// Budget one deeper search for the packet whose XOR deltas are the
// least concentrated. Sample equally many adjacent byte pairs per packet,
// excluding each packet's initial literal. Count equal pairs online.
unsigned diffuse_operands(const Bytes& values) {
  constexpr size_t samples = 2048;
  unsigned best = 0, minimum = samples * samples;
  for (unsigned j = 0; j < kSections; ++j) {
    const size_t start = values.size() * j / kSections;
    const size_t size = values.size() * (j + 1) / kSections - start;
    unsigned counts[256]{}, collisions = 0;
    for (size_t k = 0; k < samples; ++k) {
      const size_t i = start + 1 + k * (size - 1) / samples;
      collisions += counts[values[i] ^ values[i - 1]]++;
    }
    if (collisions < minimum) {
      minimum = collisions;
      best = j;
    }
  }
  return best;
}

void encode_worker(void* ctx, size_t) try {
  auto& jobs = *static_cast<EncodeJobs*>(ctx);
  while (jobs.ok.load(std::memory_order_relaxed)) {
    const unsigned index = jobs.next.fetch_add(1, std::memory_order_relaxed);
    if (index >= jobs.count) return;
    auto& part = *jobs.order[index];
    const unsigned idx = part.lane;
    // These lanes each occupy one job. They can transform in place of
    // a separate pass while other workers compress flags and opcodes.
    if (jobs.grouped && (idx == 0 || idx == 2 || idx == 3 || idx == 6 || idx == 7)) {
      auto& lane = jobs.raw[idx];
      const auto& flags = jobs.raw[5];
      Bytes temp(lane.size());
      if (!transform<false>(idx, lane.data(), temp.data(), lane.size(), flags.data(), flags.size())) {
        jobs.ok.store(false, std::memory_order_relaxed);
        return;
      }
      lane.swap(temp);
    }
    if (jobs.xor_packets && idx == 11)
      xor_differences(jobs.raw[idx].data() + part.offset, part.length);
    // The high byte of each PUSH word has a smaller alphabet than the
    // rest of its operands. Only one worker owns this lane. Decide there,
    // and read the selected method only after all workers have returned.
    if (idx == 12 && jobs.opcode_ans && part.length >= (256u << 10) &&
        prefer_opcode_ans(jobs.raw[12])) {
      // A compressible sample can overstate the savings on the full lane.
      // Keep its Brotli budget intact if the entropy tables do not fit.
      size_t size = part.stored;
      if (pack_opcodes(jobs.raw[idx].data(), part.length, part.packed.get(), size)) {
        part.stored = size;
        jobs.word_ans = true;
        continue;
      }
    }
    if (jobs.opcode_ans && idx == 9) {
      if (pack_opcodes(jobs.raw[idx].data() + part.offset, part.length, part.packed.get(), part.stored))
        continue;
      jobs.ok.store(false, std::memory_order_relaxed);
      return;
    }
    if (!encode_part(part, jobs.raw[part.lane])) {
      jobs.ok.store(false, std::memory_order_relaxed);
      return;
    }
  }
} catch (...) {
  static_cast<EncodeJobs*>(ctx)->ok.store(false, std::memory_order_relaxed);
}

void worker(void* ctx, size_t) {
  auto& jobs = *static_cast<Jobs*>(ctx);
  while (jobs.ok.load(std::memory_order_relaxed)) {
    unsigned n = jobs.next.fetch_add(1, std::memory_order_relaxed);
    if (n >= jobs.count) return;
    if (!decode(jobs.lanes[n])) jobs.ok.store(false, std::memory_order_relaxed);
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

void append(Bytes& lane, const uint8_t* p, size_t n) {
  lane.insert(lane.end(), p, p + n);
}

// A zero entry is an ordinary opcode. Fixed PUSH instructions carry a count
// in the low nibble. NPUSHB and NPUSHW read it from the following byte.
constexpr unsigned kWord = 16;
constexpr unsigned kVariable = 32;
constexpr std::array<uint8_t, 256> push_widths() {
  std::array<uint8_t, 256> table{};
  table[64] = kVariable;
  table[65] = kVariable | kWord;
  for (unsigned i = 0; i < 8; ++i) {
    table[176 + i] = i + 1;
    table[184 + i] = kWord | (i + 1);
  }
  return table;
}
constexpr auto kPush = push_widths();

// A PUSH can straddle glyph boundaries. Compact the entire stream in place.
// The write offset never overtakes the read offset.
bool split_hints(Bytes& hints, Bytes* fields) {
  fields[11].resize(hints.size());
  size_t values = 0;
  fields[10].reserve(hints.size() / 32);
  fields[12].reserve(hints.size() / 16);
  fields[13].reserve(hints.size() / 16);
  size_t pos = 0, ops = 0;
  auto* opcodes = hints.data();
  auto* output = fields[11].data();
  const size_t size = hints.size();
  while (pos < size) {
    uint8_t op = opcodes[pos++];
    opcodes[ops++] = op;
    const unsigned width = kPush[op];
    if (!width) continue;
    size_t n = width & 15;
    if (width & kVariable) {
      if (pos == size) return false;
      n = opcodes[pos++];
      fields[10].push_back(static_cast<uint8_t>(n));
    }
    if (width & kWord) {
      if (2 * n > size - pos) return false;
      for (size_t j = 0; j < n; ++j) {
        fields[12].push_back(opcodes[pos++]);
        fields[13].push_back(opcodes[pos++]);
      }
    } else {
      if (n > size - pos) return false;
      // Fixed byte pushes are at most eight bytes. The destination is
      // size bytes and values <= pos. Future pushes overwrite
      // any unused suffix, and the final resize drops the remainder.
      if (n <= 8 && size - pos >= 8)
        std::memcpy(output + values, opcodes + pos, 8);
      else
        std::memcpy(output + values, opcodes + pos, n);
      pos += n;
      values += n;
    }
  }
  fields[11].resize(values);
  hints.resize(ops);
  fields[9].swap(hints);
  return true;
}

void transpose(Bytes& bytes, size_t width) {
  Bytes columns(bytes.size());
  const size_t rows = bytes.size() / width;
  for (size_t j = 0; j < width; ++j) {
    for (size_t i = 0; i < rows; ++i) columns[j * rows + i] = bytes[i * width + j];
  }
  bytes.swap(columns);
}

// Reconstruct the single continuous instruction stream, including original
// count bytes and the two byte planes of every big-endian word operand.
bool join_hints(const Lane* fields, uint8_t* out) {
  const Lane& ops = fields[0];
  const Lane& counts = fields[1];
  const Lane& values = fields[2];
  const Lane& hi = fields[3];
  const Lane& lo = fields[4];
  if (hi.size != lo.size) return false;
  // Each output byte consumes one input byte, so sum(fields[9:]) is exact.
  size_t ci = 0, vi = 0, wi = 0;
  for (size_t i = 0; i < ops.size; ++i) {
    uint8_t op = ops.data[i];
    *out++ = op;
    const unsigned width = kPush[op];
    if (!width) continue;
    size_t n = width & 15;
    if (width & kVariable) {
      if (ci >= counts.size) return false;
      n = counts.data[ci++];
      *out++ = static_cast<uint8_t>(n);
    }
    if (width & kWord) {
      if (n > hi.size - wi) return false;
      for (size_t j = 0; j < n; ++j, ++wi) {
        *out++ = hi.data[wi];
        *out++ = lo.data[wi];
      }
    } else {
      if (n > values.size - vi) return false;
      // Each remaining value contributes one byte to this output range.
      // An eight-byte copy therefore stays inside both bounds.
      if (n <= 8 && values.size - vi >= 8)
        std::memcpy(out, values.data + vi, 8);
      else
        std::memcpy(out, values.data + vi, n);
      out += n;
      vi += n;
    }
  }
  return ci == counts.size && vi == values.size && wi == hi.size;
}

struct HintRange {
  std::array<Lane, 5> part{};
  uint8_t* dst = nullptr;
  bool ok = false;
};

// The byte counts for variable-length pushes follow opcode order. Assign
// them first, then compute independent operand and output intervals.
void operand_sizes(void* context, size_t index) {
  auto* lanes = static_cast<HintRange*>(context)[index].part.data();
  const Lane& ops = lanes[0];
  const Lane& counts = lanes[1];
  size_t ci = 0, values = 0, words = 0;
  size_t i = 0;
#if defined(__aarch64__) && defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
  // Table lookups map fixed pushes to 1..8 and everything else to zero.
  // The sum over 16 opcodes fits in a byte. Narrow the NPUSH comparison
  // into one nibble per opcode to consume their counts in stream order.
  const uint8x16_t widths = {1, 2, 3, 4, 5, 6, 7, 8};
  for (; ops.size - i >= 16; i += 16) {
    const uint8x16_t op = vld1q_u8(ops.data + i);
    values += vaddvq_u8(vqtbl1q_u8(widths, vsubq_u8(op, vdupq_n_u8(176))));
    words += vaddvq_u8(vqtbl1q_u8(widths, vsubq_u8(op, vdupq_n_u8(184))));
    const auto eq = vceqq_u8(vshrq_n_u8(op, 1), vdupq_n_u8(32));
    const auto nibbles = vshrn_n_u16(vreinterpretq_u16_u8(eq), 4);
    uint64_t mask = vget_lane_u64(vreinterpret_u64_u8(nibbles), 0);
    while (mask) {
      const unsigned bit = __builtin_ctzll(mask);
      const unsigned n = counts.data[ci++];
      if (ops.data[i + (bit >> 2)] == 64) values += n;
      else words += n;
      mask &= ~(uint64_t(15) << bit);
    }
  }
#endif
  for (; i < ops.size; ++i) {
    const unsigned width = kPush[ops.data[i]];
    const unsigned n = (width & kVariable) ? counts.data[ci++] : (width & 15);
    values += (width & kWord) ? 0 : n;
    words += (width & kWord) ? n : 0;
  }
  lanes[2].size = values;
  lanes[3].size = lanes[4].size = words;
}

void restore_range(void* context, size_t index) {
  auto& item = static_cast<HintRange*>(context)[index];
  item.ok = join_hints(item.part.data(), item.dst);
}

constexpr size_t kParallelOps = 1u << 20;
using HintRanges = std::array<HintRange, 6>;

void count_pushes(const Lane& ops, HintRanges& ranges, size_t i) {
  auto& part = ranges[i].part;
  const size_t start = ops.size * i / ranges.size();
  const size_t end = ops.size * (i + 1) / ranges.size();
  part[0].data = ops.data + start;
  part[0].size = end - start;
  size_t pushes = 0;
  for (size_t j = start; j < end; ++j) pushes += (ops.data[j] >> 1) == 32;
  part[1].size = pushes;
}

bool restore_parallel_hints(const Lane* fields, uint8_t* out, HintRanges& ranges) {
  size_t count = 0;
  for (auto& range : ranges) {
    auto& part = range.part;
    const size_t pushes = part[1].size;
    if (pushes > fields[1].size - count) return false;
    part[1].data = fields[1].data + count;
    count += pushes;
  }
  if (count != fields[1].size) return false;
  dispatch_apply_f(ranges.size(), DISPATCH_APPLY_AUTO, ranges.data(), operand_sizes);
  // Validate every slice before launching a writer. Each output byte
  // consumes exactly one byte from its corresponding input range.
  size_t used[5] = {};
  for (auto& range : ranges) {
    range.dst = out;
    for (size_t j = 0; j < range.part.size(); ++j) {
      auto& part = range.part[j];
      if (part.size > fields[j].size - used[j]) return false;
      part.data = fields[j].data + used[j];
      used[j] += part.size;
      out += part.size;
    }
  }
  for (size_t j = 0; j < 5; ++j) if (used[j] != fields[j].size) return false;
  dispatch_apply_f(ranges.size(), DISPATCH_APPLY_AUTO, ranges.data(), restore_range);
  for (auto& range : ranges) if (!range.ok) return false;
  return true;
}

// Count variable pushes alongside the independent transforms. Launch the
// two range passes from the caller to avoid serializing nested dispatch_apply.
struct RestoreGroup {
  uint8_t* source;
  uint8_t* target;
  Lane* lanes;
  HintRanges& ranges;
  bool ok[6] = {};
};

void restore_group(void* ctx, size_t i) {
  auto& group = *static_cast<RestoreGroup*>(ctx);
  const Lane& ops = group.lanes[9];
  const bool parallel = ops.size >= kParallelOps;
  if (parallel) count_pushes(ops, group.ranges, i);
  constexpr unsigned order[] = {6, 7, 0, 2, 3, 9};
  const unsigned idx = order[i];
  Lane& lane = group.lanes[idx];
  uint8_t* dst = group.target + (lane.data - group.source);
  if (idx == 9) {
    group.ok[i] = parallel || join_hints(group.lanes + 9, dst);
    return;
  }
  const Lane& flags = group.lanes[5];
  group.ok[i] = transform<true>(idx, lane.data, dst, lane.size, flags.data, flags.size);
  lane.data = dst;
}

// A coordinate needs one byte when short, otherwise zero for a repeated
// coordinate or two for a signed delta. The ignored low bit is on-curve.
constexpr std::array<uint8_t, 32> coordinate_widths() {
  std::array<uint8_t, 32> table{};
  for (unsigned i = 0; i < 32; ++i) {
    const unsigned x = (i & 1) ? 1 : (i & 8) ? 0 : 2;
    const unsigned y = (i & 2) ? 1 : (i & 16) ? 0 : 2;
    table[i] = x | (y << 4);
  }
  return table;
}

bool coordinate_lengths(const uint8_t* flags, size_t available, size_t points,
                        size_t& k, size_t& x, size_t& y) {
  static constexpr auto sizes = coordinate_widths();
#if defined(__aarch64__)
  const uint8x16x2_t lookup = vld1q_u8_x2(sizes.data());
#endif
  while (points) {
#if defined(__aarch64__)
    // A run introduces an extra byte. Only batch complete groups of
    // sixteen individual flags. A repeat falls back to scalar parsing.
    if (points >= 16 && available - k >= 16) {
      const auto input = vld1q_u8(flags + k);
      if (!vmaxvq_u8(vandq_u8(input, vdupq_n_u8(8)))) {
        const auto keys = vandq_u8(vshrq_n_u8(input, 1), vdupq_n_u8(31));
        const auto bytes = vqtbl2q_u8(lookup, keys);
        x += vaddvq_u8(vandq_u8(bytes, vdupq_n_u8(15)));
        y += vaddvq_u8(vshrq_n_u8(bytes, 4));
        points -= 16;
        k += 16;
        continue;
      }
    }
#endif
    if (k >= available) return false;
    const unsigned f = flags[k++];
    unsigned count = 1;
    if (f & 8) {
      if (k >= available) return false;
      count += flags[k++];
      if (count > points) return false;
    }
    points -= count;
    const unsigned bytes = sizes[(f >> 1) & 31];
    x += count * (bytes & 15);
    y += count * (bytes >> 4);
  }
  return true;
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
    if (!coordinate_lengths(flags.data, available, points, k, x, y)) return false;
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

namespace {
// A worker receives a complete glyph range. Instructions can span glyph
// boundaries. If a group ends mid-PUSH, recompute as a single stream.
bool split_range(const uint8_t* glyf, const Layout& font, size_t first,
                 size_t last, Bytes* fields) {
  const size_t length = font.offset(last);
  const size_t span = length - font.offset(first);
  fields[1].reserve((last - first) * 10);
  for (unsigned j = 5; j <= 7; ++j) fields[j].reserve(span / 8);
  Bytes hints;
  hints.reserve(span);
  size_t left = font.offset(first);
  for (size_t i = first + 1; i <= last; ++i) {
    const size_t right = font.offset(i);
    if (right == left) continue;
    if (right < left || right > length || right - left < 10) return false;
    const uint8_t* p = glyf + left;
    const uint8_t* end = glyf + right;
    left = right;
    const unsigned contours = be16(p);
    append(fields[1], p, 10);
    p += 10;
    if (!contours || contours >= 0x8000) {
      append(fields[4], p, end - p);
      continue;
    }
    if (2 * contours + 2 > size_t(end - p)) return false;
    append(fields[2], p, 2 * contours);
    p += 2 * contours;
    size_t points = be16(p - 2) + 1;
    size_t n = be16(p);
    append(fields[3], p, 2);
    p += 2;
    if (n > size_t(end - p)) return false;
    append(hints, p, n);
    p += n;
    const uint8_t* flags = p;
    size_t k = 0, x = 0, y = 0;
    if (!coordinate_lengths(flags, end - p, points, k, x, y)) return false;
    p += k;
    if (x + y > size_t(end - p)) return false;
    append(fields[5], flags, p - flags);
    append(fields[6], p, x);
    append(fields[7], p + x, y);
    append(fields[8], p + x + y, end - p - x - y);
  }
  return split_hints(hints, fields);
}

struct SplitGroups {
  const uint8_t* glyf;
  const Layout* layout;
  size_t count;
  std::array<std::array<Bytes, kLanes>, 6> part;
  std::array<bool, 6> ok{};
  std::array<size_t, 7> bounds{};
  Bytes* fields = nullptr;
};

void split_group(void* context, size_t i) try {
  auto& groups = *static_cast<SplitGroups*>(context);
  const auto& layout = *groups.layout;
  groups.ok[i] = split_range(groups.glyf, layout, groups.bounds[i],
                             groups.bounds[i + 1], groups.part[i].data());
} catch (...) {
  // Leave this group invalid. Exceptions must not cross the dispatch callback.
}

// Merge disjoint channels concurrently, preserving the original glyph
// order inside each channel regardless of the dispatch order.
void merge_group(void* context, size_t worker) try {
  auto& groups = *static_cast<SplitGroups*>(context);
  // Distribute the large instruction streams and glyph data first.
  constexpr unsigned order[] = {9, 11, 5, 6, 7, 1, 2, 12, 13, 4, 3, 10, 8};
  for (size_t job = worker; job < kLanes - 1; job += groups.count) {
    const unsigned lane = order[job];
    size_t total = 0;
    for (size_t i = 0; i < groups.count; ++i) total += groups.part[i][lane].size();
    groups.fields[lane].reserve(total);
    for (size_t i = 0; i < groups.count; ++i) {
      const auto& part = groups.part[i][lane];
      if (!part.empty()) append(groups.fields[lane], part.data(), part.size());
    }
    if (lane == 1 || lane == 2) transpose(groups.fields[lane], lane == 1 ? 10 : 2);
  }
} catch (...) {
  static_cast<SplitGroups*>(context)->ok[worker] = false;
}

bool split_all(const uint8_t* data, size_t size, size_t start, size_t length,
               Bytes* fields, unsigned workers) {
  if (!data || !fields || size > kLimit || !length || length > size || start > size - length)
    return false;
  Layout font;
  if (!layout(data, size, start, length, font)) return false;
  const uint8_t* glyf = data + start;
  // Bound each group before starting any parallel work or reserving space.
  size_t left = 0;
  for (size_t i = 1; i <= font.count; ++i) {
    size_t right = font.offset(i);
    if (right < left || right > length) return false;
    left = right;
  }
  fields[0].reserve(size - length);
  append(fields[0], data, start);
  append(fields[0], glyf + length, size - start - length);
  bool complete = false;
  if (workers > 1 && length >= (4u << 20) && font.count >= 256) {
    SplitGroups groups{glyf, &font, std::min(workers, 6u), {}, {}};
    // Divide by byte offset so empty or simple glyphs do not overload
    // workers processing the denser part of a font.
    size_t index = 0;
    for (size_t i = 1; i < groups.count; ++i) {
      while (index < font.count && font.offset(index) < left * i / groups.count) ++index;
      groups.bounds[i] = index;
    }
    groups.bounds[groups.count] = font.count;
    dispatch_apply_f(groups.count, DISPATCH_APPLY_AUTO, &groups, split_group);
    complete = std::all_of(groups.ok.begin(), groups.ok.begin() + groups.count,
                           [](bool ok) { return ok; });
    if (complete) {
      groups.fields = fields;
      dispatch_apply_f(groups.count, DISPATCH_APPLY_AUTO, &groups, merge_group);
      if (!std::all_of(groups.ok.begin(), groups.ok.begin() + groups.count,
                       [](bool ok) { return ok; })) return false;
    }
  }
  if (!complete && !split_range(glyf, font, 0, font.count, fields)) return false;
  size_t hints = 0;
  for (unsigned i = 9; i < kLanes; ++i) hints += fields[i].size();
  if (hints < size / 16) return false;
  append(fields[8], glyf + left, length - left);
  if (!complete) {
    transpose(fields[1], 10);
    transpose(fields[2], 2);
  }
  return true;
}
}  // namespace

bool nop_font_split(const uint8_t* data, size_t size, size_t start, size_t length,
                    std::vector<uint8_t>* fields) {
  return split_all(data, size, start, length, fields, 1);
}

static size_t encode_font(const uint8_t* data, size_t size, uint8_t* dst,
                          unsigned workers, bool hybrid) try {
  if (!data || !dst || !workers || size < (256u << 10) || size > kLimit ||
      be32(data) != 0x00010000) return 0;
  const size_t count = be16(data + 4);
  if (!count || count > 4096 || 12 + 16 * count > size) return 0;
  size_t start = 0, length = 0;
  for (size_t i = 0; i < count; ++i) {
    const uint8_t* p = data + 12 + 16 * i;
    if (be32(p) == 0x676c7966) {
      start = be32(p + 8);
      length = be32(p + 12);
      break;
    }
  }

  EncodeJobs jobs;
  if (!split_all(data, size, start, length, jobs.raw.data(), workers)) return 0;
  const bool grouped = hybrid && size >= (1u << 20);
  jobs.grouped = grouped;
  // Sample across the lane: early glyphs can have very different operands
  // from the rest. Prefer XOR only for a more concentrated distribution.
  auto& values = jobs.raw[11];
  const bool packets = grouped && values.size() >= kPacketMin &&
                       jobs.raw[9].size() >= kPacketMin;
  jobs.opcode_ans = packets && prefer_opcode_ans(jobs.raw[9]);
  bool use_xor = false;
  if (values.size() >= 4096) {
    uint64_t plain[256] = {}, delta[256] = {};
    uint64_t a = 0, b = 0;
    const size_t stride = (values.size() + 65535) / 65536;
    for (size_t i = 1; i < values.size(); i += stride) {
      ++plain[values[i]];
      ++delta[values[i] ^ values[i-1]];
    }
    for (unsigned i = 0; i < 256; ++i) {
      a += plain[i] * plain[i];
      b += delta[i] * delta[i];
    }
    use_xor = b > a + a / 32;
    jobs.xor_packets = use_xor && packets;
    if (use_xor && !packets) xor_differences(values.data(), values.size());
  }
  const unsigned deep_packet = jobs.opcode_ans && jobs.xor_packets &&
                               values.size() <= kSections * (1u << 20)
                                   ? diffuse_operands(values) : kSections;
  size_t raw = 0;
  for (unsigned i = 0; i < kLanes; ++i) {
    const size_t n = jobs.raw[i].size();
    raw += n;
    if (!n) continue;
    // Use fast searches by default on coordinates and operands.
    // Hybrid uses stronger searches on flags, opcodes and compact tables.
    int quality = i == 9 ? 0 : (i == 0 || i == 2 || i == 4) ? 2 : 1;
    int window = (i == 0 || i == 1 || i == 13) ? 16 : 20;
    unsigned parts = 1;
    if (hybrid) {
      const bool compact_table = (i == 0 || (grouped && i == 1)) && n <= (1u << 20);
      if (i == 5 || compact_table) quality = 4;
      // The eight-job opcode path leaves room for deeper searches on
      // compact composite glyphs and the low bytes of PUSHW operands.
      if (jobs.opcode_ans && i == 4 && n <= (512u << 10)) quality = 4;
      if (jobs.opcode_ans && i == 13 && n <= (1u << 20)) quality = 4;
      if (i == 5 && n >= (1u << 20)) parts = 2;
      if (i == 9 && n >= (256u << 10)) {
        // PUSH operands have already been removed. Repeated instruction
        // sequences tend to be local. Use a 128 KiB history and a target
        // of 1 MiB per job, with the same cuts for all worker counts.
        quality = 2;
        window = 17;
        constexpr size_t target = 1u << 20;
        parts = std::min<size_t>(kOpcodeParts, (n + target - 1) / target);
      }
      // Transposed contour ends favor short matches. Keep more history
      // for the grouped table lane, coordinates, flags and byte operands.
      if (grouped && i == 2) {
        quality = 1;
        window = 18;
      }
      if (i == 0) window = grouped ? 20 : 15;
      if (i == 5 || i == 6 || i == 7 || (grouped && i == 11)) window = 21;
    }
    const bool independent = packets && (i == 9 || i == 11);
    if (packets && (i == 6 || i == 7)) quality = 2;
    if (independent) {
      parts = kSections;
      if (i == 11) {
        window = 20;
        quality = 2;
      }
    }
    for (unsigned j = 0; j < parts; ++j) {
      auto& part = jobs.parts[jobs.count];
      jobs.order[jobs.count++] = &part;
      part.lane = i;
      part.independent = independent;
      part.offset = n * j / parts;
      part.length = n * (j + 1) / parts - part.offset;
      // The first flags often span more distinct glyph shapes. Give
      // that search a smaller share of the stream. FLUSH boundaries
      // remain internal to Brotli and require no extra archive field.
      if (jobs.opcode_ans && i == 5 && parts == 2) {
        const size_t split = n * 2 / 5;
        part.offset = j ? split : 0;
        part.length = j ? n - split : split;
      }
      part.quality = i == 11 && j == deep_packet ? 4 : quality;
      part.window = window;
      part.stored = BrotliEncoderMaxCompressedSize(part.length) + (parts > 1 ? 64 : 0);
      part.packed.reset(new uint8_t[part.stored]);
    }
  }
  if (raw != size) return 0;
  std::sort(jobs.order.begin(), jobs.order.begin() + jobs.count,
            [hybrid](const EncodePart* a, const EncodePart* b) {
              return hybrid ? a->cost() > b->cost() : a->length > b->length;
            });
  if (workers > 1 && size >= (1u << 20)) {
    dispatch_apply_f(std::min(jobs.opcode_ans ? 8u : 6u, workers),
                     DISPATCH_APPLY_AUTO, &jobs, encode_worker);
  } else {
    encode_worker(&jobs, 0);
  }
  if (!jobs.ok.load(std::memory_order_relaxed)) return 0;
  store32(dst, start | (jobs.opcode_ans ? kOpcodeAns | kTriples : 0) |
               (grouped ? kGrouped : 0) | (packets ? kPackets : 0));
  store32(dst + 4, length);
  size_t pos = kHeader;
  unsigned next = 0;
  for (unsigned i = 0; i < kLanes; ++i) {
    const size_t begin = pos;
    if (packets && (i == 9 || i == 11)) {
      if (kSectionHeader >= size - pos) return 0;
      for (unsigned j = 0; j + 1 < kSections; ++j)
        store32(dst + pos + 4 * j, jobs.parts[next + j].stored);
      pos += kSectionHeader;
    }
    while (next < jobs.count && jobs.parts[next].lane == i) {
      const auto& part = jobs.parts[next++];
      if (part.stored >= size - pos) return 0;
      std::memcpy(dst + pos, part.packed.get(), part.stored);
      pos += part.stored;
    }
    const size_t n = pos - begin;
    uint32_t method = n ? ((i == 11 && use_xor) ? 3u : 1u) : 0;
    if ((jobs.opcode_ans && i == 9) || (jobs.word_ans && i == 12)) method = 0;
    store32(dst + 8 + 8 * i, jobs.raw[i].size());
    store32(dst + 12 + 8 * i, (method << 30) | n);
  }
  return pos;
} catch (...) {
  // No allocation failure may cross the C interface.
  return 0;
}

extern "C" size_t nop_font_quick(const uint8_t* data, size_t size, uint8_t* dst,
                                 unsigned workers) {
  return encode_font(data, size, dst, workers, false);
}

extern "C" size_t nop_font_hybrid(const uint8_t* data, size_t size, uint8_t* dst,
                                  unsigned workers) {
  return encode_font(data, size, dst, workers, true);
}

extern "C" int nop_font_decode(const uint8_t* data, size_t stored, uint8_t* dst, size_t expected) {
  if (!data || !dst || stored < kHeader || stored > expected || expected > kLimit) return 0;
  const bool grouped = le32(data) & kGrouped;
  const bool packets = le32(data) & kPackets;
  const bool opcode_ans = le32(data) & kOpcodeAns;
  const bool triples = le32(data) & kTriples;
  if ((packets && !grouped) || (opcode_ans && !packets) || (triples && !opcode_ans)) return 0;
  size_t start = le32(data) & ~(kGrouped | kPackets | kOpcodeAns | kTriples), length = le32(data + 4);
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
    if (packets && (i == 9 || i == 11)) {
      const bool entropy = opcode_ans && i == 9;
      const unsigned method = word >> 30;
      if (size < kPacketMin || n <= kSectionHeader ||
          (method != (entropy ? 0u : 1u) && !(i == 11 && method == 3))) return 0;
      size_t used = kSectionHeader;
      for (unsigned j = 0; j < kSections; ++j) {
        const size_t part = j + 1 == kSections ? n - used : le32(data + pos + 4 * j);
        if (!part || part > n - used) return 0;
        const size_t from = size * j / kSections, to = size * (j + 1) / kSections;
        jobs.lanes[jobs.count++] = {data + pos + used, fields[i].data + from,
                                    part, to - from, entropy ? (triples ? kTripleMethod : kAnsMethod) : method};
        used += part;
      }
    } else {
      if (triples && i == 12 && size && (word >> 30) == 0) {
        if (size < (256u << 10)) return 0;
        fields[i].method = kTripleMethod;
      }
      jobs.lanes[jobs.count++] = fields[i];
    }
    raw += size;
    pos += n;
    if (i >= 9) hint_size += size;
  }
  if (raw != expected || pos != stored) return 0;
  if (grouped && (expected < (1u << 20) || fields[3].size % 2)) return 0;
  if (expected >= 4u << 20) {
    std::sort(jobs.lanes.begin(), jobs.lanes.begin() + jobs.count,
              [](const Lane& a, const Lane& b) { return a.stored > b.stored; });
    dispatch_apply_f(opcode_ans ? 8 : 6, DISPATCH_APPLY_AUTO, &jobs, worker);
  } else {
    worker(&jobs, 0);
  }
  if (!jobs.ok.load(std::memory_order_relaxed)) return 0;

  Buffer scratch(nullptr, std::free);
  uint8_t* hints = nullptr;
  HintRanges ranges;
  if (grouped) {
    scratch.reset(static_cast<uint8_t*>(std::malloc(expected)));
    if (!scratch) return 0;
    RestoreGroup group{buffer.get(), scratch.get(), fields, ranges};
    dispatch_apply_f(ranges.size(), DISPATCH_APPLY_AUTO, &group, restore_group);
    for (bool ok : group.ok) if (!ok) return 0;
    hints = scratch.get() + expected - hint_size;
  }

  std::memcpy(dst, fields[0].data, start);
  std::memcpy(dst + start + length, fields[0].data + start, expected - start - length);
  Layout font;
  if (!layout(dst, expected, start, length, font)) return 0;

  if (!grouped) {
    scratch.reset(static_cast<uint8_t*>(std::malloc(std::max<size_t>(1, hint_size))));
    hints = scratch.get();
    if (!hints) return 0;
    if (fields[9].size >= kParallelOps) {
      for (size_t i = 0; i < ranges.size(); ++i) count_pushes(fields[9], ranges, i);
    } else if (!join_hints(fields + 9, hints)) return 0;
  }
  if (fields[9].size >= kParallelOps &&
      !restore_parallel_hints(fields + 9, hints, ranges)) return 0;
  return glyphs(font, fields, {nullptr, hints, 0, hint_size, 0}, dst + start, length);
}
