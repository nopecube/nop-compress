// SPDX-License-Identifier: GPL-3.0-only
// Parallel byte planes for large little-endian ICU resource packages.
// The wire permutation carries original byte offsets, so aliases, gaps,
// unknown resource headers and noncanonical physical order are lossless.
#include "nop_icu_planes.h"
#include <brotli/decode.h>
#include <brotli/encode.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <cstring>
#include <memory>
#include <new>
#include <string_view>
#include <thread>
#if defined(__APPLE__)
#include <dispatch/dispatch.h>
#endif
#if defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
#endif
#include <utility>
#include <vector>

namespace {
constexpr size_t kMin = 16u << 20, kMax = 64u << 20, kChunk = 3u << 20;
constexpr size_t kLargeDictionary = 2u << 20;
constexpr size_t kClasses = 4, kHeader = 4 + 2 * kClasses, kRecords = 25001;
using Counts = std::array<size_t, kClasses>;

size_t u16(const uint8_t *p) { return p[0] | (size_t(p[1]) << 8); }
size_t u32(const uint8_t *p) { return u16(p) | (u16(p + 2) << 16); }
void put16(uint8_t *p, size_t v) { p[0] = uint8_t(v); p[1] = uint8_t(v >> 8); }
void put32(uint8_t *p, size_t v) { put16(p, v); put16(p + 2, v >> 16); }

// The format caps inputs at 64 MiB. Keep the sortable index compact.
struct Region {
    std::string_view name, directory;
    uint32_t start = 0, length = 0, type = 0;
    uint8_t group = 0, section = 1, page = 0, layout = 0;
};

// ResB packs keys, 16-bit strings and 32-bit tables into a single item.
// Give similar sections contiguous runs in the existing NSI2 permutation.
// Boundaries are hints only. Moving them down to 16-byte alignment preserves
// every padding byte and requires no resource parser on the decoding side.
void group_sections(const uint8_t *src, std::vector<Region> &rows, Counts &counts) {
    const size_t original = rows.size();
    constexpr size_t minimum = 128;
    for (size_t i = 1; i < original && rows.size() + 2 <= kRecords; ++i) {
        Region row = rows[i];  // push_back may invalidate references
        if (row.group != 1 || row.length < 2 * minimum) continue;
        const uint8_t *p = src + row.start;
        size_t header = u16(p);
        if (p[8] || header < 16 || header > row.length - 32 || p[header + 4] < 7) continue;
        size_t keys = u32(p + header + 8), units = u32(p + header + 28);
        if (keys < 8 || keys > units || units > (row.length - header) / 4) continue;
        size_t body = (header + keys * 4) & ~size_t(15);
        size_t tables = (header + units * 4) & ~size_t(15);
        if (tables < minimum || row.length - tables < minimum) tables = row.length;
        if (tables - body < minimum) body = 0;
        rows[i].length = body ? body : tables;
        if (body) {
            rows[i].section = 0;
            Region part = row;
            part.start += body;
            part.length = tables - body;
            rows.push_back(part);
            ++counts[1];
        }
        if (tables < row.length) {
            row.start += tables;
            row.length -= tables;
            row.section = 2;
            rows.push_back(row);
            ++counts[1];
        }
    }
}

// Related UTF-16 string data can live in distant resources. Cluster string
// sections by the most frequent high byte in a bounded, evenly spaced sample.
// This is only a permutation hint. No Unicode validity or alignment beyond
// the checked NSI2 region boundaries is needed to reconstruct the input.
uint8_t dominant_page(const uint8_t *data, size_t length) {
    std::array<uint8_t, 256> histogram{};
    const size_t step = 2 * std::max<size_t>(1, length / 64);
    uint8_t peak = 0, page = 0;
    for (size_t i = 1; i < length; i += step) {
        uint8_t byte = data[i];
        if (++histogram[byte] > peak) {
            peak = histogram[byte];
            page = byte;
        }
    }
    return page;
}

// Keep MBCS state tables and both directions of character maps near
// their peers. The section offsets are only ordering hints. NSI2 still
// records aligned byte ranges and needs no converter parser on restore.
void group_converters(const uint8_t *src, std::vector<Region> &rows, Counts &counts) {
    const size_t original = rows.size();
    for (size_t i = 1; i < original && rows.size() + 3 <= kRecords; ++i) {
        if (rows[i].group != 3 || rows[i].length < 160) continue;
        const Region row = rows[i];  // Growing the permutation can move its storage.
        const uint8_t *p = src + row.start;
        size_t header = u16(p);
        if (header < 16 || header > row.length - 32 || p[8]) continue;
        size_t info = u32(p + header);
        if (info < 16 || info > row.length - header - 32) continue;
        const size_t base = header + info;
        const uint8_t *table = p + base;
        if (table[0] != 4) continue;  // Only v4 has a fixed 32-byte header.
        const size_t states = u32(table + 4);
        if (states > (row.length - base) / 1024) continue;
        const size_t cuts[] = {
            32 + states * 1024,
            u32(table + 12), u32(table + 16)
        };
        size_t start = 0;
        for (size_t j = 0; j < 3; ++j) {
            if (!cuts[j] || cuts[j] >= row.length - base) continue;
            size_t end = (base + cuts[j]) & ~size_t(15);
            if (end <= start) continue;
            Region part = row;
            part.start += start;
            part.length = end - start;
            part.section = uint8_t(j);
            rows.push_back(part);
            ++counts[3];
            start = end;
        }
        if (!start) continue;
        rows[i].start += start;
        rows[i].length -= start;
        rows[i].section = 3;
    }
}

bool classify(const uint8_t *src, size_t size, std::vector<Region> &rows, Counts &counts,
              bool fast, bool hybrid) {
    if (src[2] != 0xda || src[3] != 0x27 || src[8] || memcmp(src + 12, "CmnD", 4)) return false;
    size_t base = u16(src);
    if (base < 16 || base > size - 4) return false;
    size_t count = u32(src + base);
    if (!count || count >= kRecords || count > (size - base - 4) / 8) return false;
    const size_t toc_end = base + 4 + count * 8;
    size_t names_end = toc_end, names_size = 0;
    rows.reserve(std::min(2 * count + 1, kRecords));
    rows.push_back(Region{});
    bool ordered = true;
    for (size_t i = 0; i < count; ++i) {
        const uint8_t *entry = src + base + 4 + 8 * i;
        size_t key = base + u32(entry), pos = base + u32(entry + 4);
        if (key < toc_end || key >= size || pos < toc_end || pos >= size || (pos & 15)) return false;
        const void *nul = memchr(src + key, 0, std::min<size_t>(1025, size - key));
        if (!nul || nul == src + key) return false;
        size_t end = static_cast<const uint8_t *>(nul) - src;
        names_size += end - key;
        if (names_size > (4u << 20)) return false;
        names_end = std::max(names_end, end + 1);
        Region row{};
        row.start = pos;
        row.name = std::string_view(reinterpret_cast<const char *>(src + key), end - key);
        auto slash = row.name.rfind('/');
        if (slash != std::string_view::npos) row.directory = row.name.substr(0, slash);
        // Adjacent names commonly share a directory. Reuse its view so the
        // section sort can skip repeated prefix comparisons.
        if (row.directory == rows.back().directory) row.directory = rows.back().directory;
        if (pos <= rows.back().start) ordered = false;
        rows.push_back(row);
    }
    // Only a strictly increasing table can skip alias resolution.
    if (!ordered) {
        std::sort(rows.begin() + 1, rows.end(), [](const Region &a, const Region &b) {
            return a.start == b.start ? a.name < b.name : a.start < b.start;
        });
        rows.erase(std::unique(rows.begin(), rows.end(), [](const Region &a, const Region &b) {
            return a.start == b.start;
        }), rows.end());
    }
    if (rows[1].start < names_end) return false;
    for (size_t i = 0; i < rows.size(); ++i) {
        Region &row = rows[i];
        row.length = (i + 1 < rows.size() ? rows[i + 1].start : size) - row.start;
        const uint8_t *data = src + row.start;
        if (i && row.length >= 16 && data[2] == 0xda && data[3] == 0x27) {
            const uint8_t *key = data + 12;
            row.type = uint32_t(key[0]) << 24 | uint32_t(key[1]) << 16 | key[2] << 8 | key[3];
            if (!memcmp(key, "ResB", 4)) row.group = 1;
            else if (!memcmp(key, "Dict", 4)) row.group = 2;
            else if (!memcmp(key, "cnvt", 4)) row.group = 3;
        }
        counts[row.group]++;
    }
    // Require actual resource data, not just a CmnD signature.
    if (counts[0] == rows.size()) return false;
    group_sections(src, rows, counts);
    if (hybrid) group_converters(src, rows, counts);
    if (fast) {
        for (auto &row : rows) {
            if (row.group == 1 && row.section == 1)
                row.page = dominant_page(src + row.start, row.length);
        }
    }
    std::stable_sort(rows.begin() + 1, rows.end(), [fast, hybrid](const Region &a, const Region &b) {
        if (a.group != b.group) return a.group < b.group;
        if (a.section != b.section) return a.section < b.section;
        // Separate long string pools from short locale resources. The
        // latter share more keys when nearby in the history window.
        if (hybrid && a.group == 1 && a.section == 1 &&
            (a.length >= (64u << 10)) != (b.length >= (64u << 10))) return a.length > b.length;
        if (a.type != b.type) return a.type < b.type;
        if (a.page != b.page) return a.page < b.page;
        if (a.directory.data() != b.directory.data() || a.directory.size() != b.directory.size()) {
            const int cmp = a.directory.compare(b.directory);
            if (cmp) return cmp < 0;
        }
        if (fast && a.length != b.length) return a.length < b.length;
        if (a.length / 4096 != b.length / 4096) return a.length < b.length;
        return a.name < b.name;
    });
    return true;
}

enum class Effort { Standard, Quick, Hybrid };

// CmnD contains both byte streams and 16-bit tables. Keep byte streams
// contiguous. In the tables, low bytes with the same high byte commonly
// represent a smaller alphabet (script, table index or dictionary node).
// Decoding uses the layout, never these fallible resource hints.
void choose_layout(const uint8_t *src, Region &row) {
    if (!row.start || row.length < 16) return;
    const uint8_t *p = src + row.start;
    size_t header = u16(p);
    const bool byte_trie = row.group == 2 && header >= 16 &&
        header + 20 <= row.length && !p[8] && (u32(p + header + 16) & 7) == 0;
    const bool byte_table = row.group == 0 && p[2] == 0xda && p[3] == 0x27 &&
        (!memcmp(p + 12, "Brk ", 4) || !memcmp(p + 12, "unam", 4));
    // Keep ResB header and key bytes in order within each half.
    const bool resource_keys = row.group == 1 && row.section == 0;
    // Let short dictionary tries share page buckets with nearby tables.
    // Keep longer opaque byte streams contiguous.
    row.layout = (byte_trie && row.length >= (1u << 20)) || byte_table || resource_keys ? 1 : 2;
    // Neighboring entries in index tables tend to have close offsets
    // within the same page. Retain plain page order for dictionary text.
    const bool resource_table = row.group == 1 && (row.section == 2 ||
        (row.section == 1 && row.page && row.length >= (256u << 10)));
    if (row.layout == 2 && (resource_table || row.group == 0 ||
                            (row.group == 3 && row.section >= 2)))
        row.layout = 3;
}

struct Chunk {
    size_t offset, length;
    const uint8_t *bytes = nullptr;
    size_t stored = 0;
    int quality = 6, quick = 1;
    bool table_high = false, long_history = false;
    uint8_t converter_window = 0;
    bool sample_high = false, dictionary_high = false;
    size_t priority = 0;
    std::unique_ptr<uint8_t[]> encoded;
    size_t cost() const { return length + stored + priority; }
};

// Batch small records and split large records into independent ranges of
// byte pairs. Source and destination never overlap. The validated permutation
// gives each pair exactly one writer, even across class boundaries.
struct Span {
    size_t start, offset, half, length;
};

// Copy the bounds so writes to byte buffers cannot alias loop metadata.
// This lets the compiler vectorize both directions of the permutation.
template<bool Encode>
static void transpose(const uint8_t *__restrict input, uint8_t *__restrict output, Span s) {
    for (size_t j = 0; j < s.length; ++j) {
        if constexpr (Encode) {
            output[s.offset + j] = input[s.start + 2 * j];
            output[s.offset + s.half + j] = input[s.start + 2 * j + 1];
        } else {
            output[s.start + 2 * j] = input[s.offset + j];
            output[s.start + 2 * j + 1] = input[s.offset + s.half + j];
        }
    }
}

// Repeated high bytes let the longer match search skip most of the input.
// Sample at most 512 adjacent pairs in a resource or converter plane.
constexpr size_t kSamplePairs = 512;
size_t matching_pairs(const uint8_t *p, size_t length) {
    if (length < kSamplePairs * 2) return 0;
    size_t equal = 0;
    for (size_t i = 0; i < kSamplePairs; ++i) {
        size_t pos = i * length / kSamplePairs;
        equal += p[pos] == p[pos + 1];
    }
    return equal;
}

struct Lane {
    size_t length = 0;
    uint8_t layout = 0;
    std::vector<Span> spans;
    size_t cost() const { return length; }
};

// Layout 2 is a stable counting sort of the low bytes keyed by their paired
// high bytes. The original sequence of high bytes is sufficient to recreate
// every bucket boundary, with no lengths or untrusted indices on the wire.
template<bool Encode>
static void by_page(const uint8_t *__restrict input, uint8_t *__restrict output,
                    const Lane &lane) {
    const Span &first = lane.spans.front();
    const size_t offset = first.offset;
    const size_t high = offset + first.half;
    // Count four contiguous quarters independently. Each lane holds
    // a multiple of eight pairs, so even a short final lane divides
    // evenly. One temporary byte per pair, at most 512 KiB per worker.
    if (lane.length >= (32u << 10)) {
        std::unique_ptr<uint8_t[]> scratch(new (std::nothrow) uint8_t[lane.length]);
        if (scratch) {
            constexpr size_t streams = 4;
            const size_t step = lane.length / streams;
            uint8_t *const __restrict lows = scratch.get();
            if constexpr (Encode) {
                for (const Span s : lane.spans) {
                    const size_t i = s.offset - offset;
                    for (size_t j = 0; j < s.length; ++j) {
                        lows[i + j] = input[s.start + 2 * j];
                        output[high + i + j] = input[s.start + 2 * j + 1];
                    }
                }
            }
            const uint8_t *keys = (Encode ? output : input) + high;
            uint32_t bins[streams][256]{};
            for (size_t j = 0; j < step; ++j)
                for (size_t i = 0; i < streams; ++i) ++bins[i][keys[step * i + j]];
            // Prefix in page order, then quarter order. Each cursor
            // now addresses its disjoint range in the stable bucket.
            uint32_t pos = static_cast<uint32_t>(offset);
            for (size_t page = 0; page < 256; ++page)
                for (auto &bin : bins) {
                    uint32_t count = bin[page];
                    bin[page] = pos;
                    pos += count;
                }
            for (size_t j = 0; j < step; ++j)
                for (size_t i = 0; i < streams; ++i) {
                    const size_t idx = j + step * i;
                    const size_t at = bins[i][keys[idx]]++;
                    if constexpr (Encode) output[at] = lows[idx];
                    else lows[idx] = input[at];
                }
            if constexpr (!Encode) {
                // Gather complete buckets before the interleave so repeated
                // keys do not serialize the writes into each resource.
                for (const Span s : lane.spans) {
                    const size_t i = s.offset - offset;
                    for (size_t j = 0; j < s.length; ++j) {
                        output[s.start + 2 * j] = lows[i + j];
                        output[s.start + 2 * j + 1] = keys[i + j];
                    }
                }
            }
            return;
        }
    }
    // Short lanes and allocation failures use the direct permutation.
    if constexpr (Encode) {
        for (const auto &s : lane.spans)
            for (size_t j = 0; j < s.length; ++j)
                output[s.offset + s.half + j] = input[s.start + 2 * j + 1];
    }
    const uint8_t *keys = (Encode ? output : input) + high;
    // Four independent histograms avoid serial updates for repeated pages.
    // Every aligned 16-byte region contributes a multiple of eight pairs.
    uint32_t bins[4][256]{};
    for (size_t j = 0; j < lane.length; j += 4) {
        ++bins[0][keys[j]];
        ++bins[1][keys[j + 1]];
        ++bins[2][keys[j + 2]];
        ++bins[3][keys[j + 3]];
    }
    auto *next = bins[0];
    for (size_t j = 0; j < 256; ++j) next[j] += bins[1][j] + bins[2][j] + bins[3][j];
    uint32_t pos = 0;
    for (size_t j = 0; j < 256; ++j) {
        uint32_t count = next[j];
        next[j] = pos;
        pos += count;
    }
    for (const auto s : lane.spans) {
        for (size_t j = 0; j < s.length; j += 8) {
            // In long script runs all eight keys are equal. Advance their
            // shared cursor once and expose a contiguous copy to the compiler.
            uint64_t pages;
            memcpy(&pages, keys + j, sizeof(pages));
            const uint8_t first_page = keys[j];
            if (pages == uint64_t(first_page) * 0x0101010101010101ULL) {
                size_t at = offset + next[first_page];
                next[first_page] += 8;
                for (size_t k = 0; k < 8; ++k) {
                    if constexpr (Encode) output[at + k] = input[s.start + 2 * (j + k)];
                    else {
                        output[s.start + 2 * (j + k)] = input[at + k];
                        output[s.start + 2 * (j + k) + 1] = first_page;
                    }
                }
                continue;
            }
            for (size_t k = j; k < j + 8; ++k) {
                uint8_t page = keys[k];
                size_t at = offset + next[page]++;
                if constexpr (Encode) {
                    output[at] = input[s.start + 2 * k];
                } else {
                    output[s.start + 2 * k] = input[at];
                    output[s.start + 2 * k + 1] = page;
                }
            }
        }
        keys += s.length;
    }
}

template<class Job, class Fn>
bool parallel(std::vector<Job> &chunks, unsigned workers, Fn run);

// Layout 3 keeps the page permutation, then stores low-byte differences.
// Each lane starts from zero and owns a disjoint part of the low plane.
template<bool Encode>
void difference(uint8_t *bytes, size_t length) {
    size_t pos = 0;
    uint8_t prior = 0;
#if defined(__aarch64__) && defined(__ARM_NEON)
    uint8x16_t carry = vdupq_n_u8(0);
    const uint8x16_t zero = vdupq_n_u8(0);
    for (; pos + 16 <= length; pos += 16) {
        uint8x16_t x = vld1q_u8(bytes + pos);
        if constexpr (Encode) {
            vst1q_u8(bytes + pos, vsubq_u8(x, vextq_u8(carry, x, 15)));
            carry = x;
        } else {
            x = vaddq_u8(x, vextq_u8(zero, x, 15));
            x = vaddq_u8(x, vextq_u8(zero, x, 14));
            x = vaddq_u8(x, vextq_u8(zero, x, 12));
            x = vaddq_u8(x, vextq_u8(zero, x, 8));
            carry = vaddq_u8(x, vdupq_laneq_u8(carry, 15));
            vst1q_u8(bytes + pos, carry);
        }
    }
    prior = vgetq_lane_u8(carry, 15);
#endif
    for (; pos < length; ++pos) {
        const uint8_t x = bytes[pos];
        bytes[pos] = uint8_t(Encode ? x - prior : x + prior);
        prior = Encode ? x : bytes[pos];
    }
}

template<bool Encode>
void move_lane(const uint8_t *input, uint8_t *output, const Lane &lane) {
    if (lane.layout >= 2) {
        by_page<Encode>(input, output, lane);
        if constexpr (Encode) {
            if (lane.layout == 3)
                difference<true>(output + lane.spans.front().offset, lane.length);
        }
    } else if (lane.layout == 1) {
        for (const auto &s : lane.spans) {
            if constexpr (Encode) memcpy(output + s.offset, input + s.start, s.length);
            else memcpy(output + s.start, input + s.offset, s.length);
        }
    } else {
        for (const auto &s : lane.spans) transpose<Encode>(input, output, s);
    }
}

void unpack_lane(uint8_t *planes, uint8_t *dst, const Lane &lane) {
    if (lane.layout == 3)
        difference<false>(planes + lane.spans.front().offset, lane.length);
    move_lane<false>(planes, dst, lane);
}

// Every region contributes exactly half its bytes to each plane.
// Brotli piece boundaries are independent of the layout blocks.
template<bool Encode>
bool arrange(const std::vector<Region> &rows, const Counts &counts,
             const uint8_t *input, uint8_t *output, std::vector<Chunk> *chunks,
             unsigned workers = 8, Effort effort = Effort::Standard,
             std::vector<Lane> *prepared = nullptr) {
    // This block size and the restarts at layout and group changes are
    // part of layouts 2 and 3, independent of the worker count.
    constexpr size_t limit = 512u << 10;
    std::vector<Lane> lanes;
    size_t begin = 0, offset = 0;
    for (size_t n : counts) {
        if (!n) continue;
        size_t length = 0;
        for (size_t i = begin; i < begin + n; ++i) length += rows[i].length;
        size_t half = length / 2, pos = offset;
        if (chunks) {
            size_t parts = (half + kChunk - 1) / kChunk;
            for (size_t plane = 0; plane < 2; ++plane) {
                for (size_t i = 0; i < parts; ++i) {
                    size_t start = half * i / parts, end = half * (i + 1) / parts;
                    Chunk c{};
                    c.offset = offset + plane * half + start;
                    c.length = end - start;
                    // Spend the search budget on low bytes. The high bytes
                    // of UTF-16 strings usually repeat over short distances.
                    if constexpr (Encode) {
                        if (rows[begin].section != 1 || rows[begin+n-1].section != 1)
                            c.quality = plane ? 4 : 5;
                        else c.quality = 5;
                        // Converter tables and small, mixed groups benefit
                        // from longer matches. Keep short searches for text.
                        if (rows[begin].group == 3 ||
                            (rows[begin].group == 0 && c.length <= (2u << 20)))
                            c.quick = 2;
                        if (effort != Effort::Standard) {
                            // Prioritize the low plane and the 32-bit table tail.
                            // Sample the remaining high bytes after transposition.
                            const bool table_tail = i + 1 == parts && rows[begin+n-1].section == 2;
                            if (effort == Effort::Hybrid && rows[begin].group == 1) {
                                c.table_high = plane && table_tail;
                                c.long_history = !plane;
                                if (!plane || table_tail) c.quick = 2;
                                else c.sample_high = true;
                            }
                            // The low bytes of large conversion tables have
                            // more distant matches than the repeated high bytes.
                            if (effort == Effort::Hybrid && rows[begin].group == 3 &&
                                c.length >= (1u << 20))
                                c.converter_window = plane ? 20 : 21;
                            // Grouped dictionary codes benefit from a deeper
                            // search. Start these smaller, expensive jobs
                            // alongside the converter high bytes.
                            if (effort == Effort::Hybrid && rows[begin].group == 2 &&
                                length >= kLargeDictionary) {
                                c.dictionary_high = plane != 0;
                                c.quick = plane ? 2 : 4;
                                c.priority = plane ? 0 : 4 * c.length;
                            } else if (c.converter_window == 20)
                                c.priority = 5 * c.length;
                            else if (c.converter_window == 21)
                                c.priority = 0;
                            else if (c.quick == 2 || (!plane && effort == Effort::Quick))
                                c.priority = c.length;
                        }
                    }
                    chunks->push_back(std::move(c));
                }
            }
        }
        if (input || prepared) {
            const size_t before = lanes.size();
            for (size_t i = begin; i < begin + n; ++i) {
                const Region &row = rows[i];
                for (size_t j = 0; j < row.length / 2;) {
                    if (lanes.size() == before || lanes.back().length == limit ||
                        lanes.back().layout != row.layout) {
                        lanes.emplace_back();
                        lanes.back().layout = row.layout;
                    }
                    Lane &lane = lanes.back();
                    size_t take = std::min(row.length / 2 - j, limit - lane.length);
                    if (row.layout == 1) {
                        lane.spans.push_back({row.start + j, pos, half, take});
                        lane.spans.push_back({row.start + row.length / 2 + j, pos + half, half, take});
                    } else {
                        lane.spans.push_back({row.start + 2 * j, pos, half, take});
                    }
                    lane.length += take;
                    j += take;
                    pos += take;
                }
            }
        }
        offset += length;
        begin += n;
    }
    if (prepared) {
        prepared->swap(lanes);
        return true;
    }
    return lanes.empty() || parallel(lanes, workers, [&](const Lane &lane) {
        move_lane<Encode>(input, output, lane);
        return true;
    });
}

template<class Job, class Fn>
bool parallel(std::vector<Job> &chunks, unsigned workers, Fn run) {
    std::atomic<size_t> next{0};
    std::atomic<bool> ok{true};
    // Schedule large chunks first. On decode, include the compressed length
    // so the harder plane of an equal-sized pair does not start last.
    std::vector<Job *> order;
    order.reserve(chunks.size());
    for (Job &c : chunks) order.push_back(&c);
    std::stable_sort(order.begin(), order.end(), [](const Job *a, const Job *b) {
        return a->cost() > b->cost();
    });
    auto work = [&]() {
        try {
            while (ok.load()) {
                size_t i = next.fetch_add(1);
                if (i >= order.size()) break;
                if (!run(*order[i])) ok.store(false);
            }
        } catch (...) { ok.store(false); }
    };
    const size_t limit = std::min<size_t>(workers, chunks.size());
#if defined(__APPLE__)
    // Reuse the system pool between the plane permutation and entropy jobs.
    using Work = decltype(work);
    dispatch_apply_f(limit, DISPATCH_APPLY_AUTO, &work, [](void *ctx, size_t) {
        (*static_cast<Work *>(ctx))();
    });
#else
    std::vector<std::thread> threads;
    threads.reserve(limit);
    try {
        for (size_t i = 1; i < limit; ++i) threads.emplace_back(work);
    } catch (...) { /* The caller and any available threads finish the queue. */ }
    work();
    for (auto &thread : threads) thread.join();
#endif
    return ok.load();
}

template<class Release>
bool expand(const Chunk &c, uint8_t *dst, size_t prefix, Release release) {
    if (!c.stored) {
        memcpy(dst + c.offset, c.bytes, c.length);
        return true;
    }
    // Limit standard Brotli windows to the encoder's 22 bits (4 MiB).
    // Reject nonstandard large-window extensions through the normal decoder.
    if ((c.bytes[0] & 1) && ((c.bytes[0] >> 1) & 7) > 5) return false;
    BrotliDecoderState *s = BrotliDecoderCreateInstance(nullptr, nullptr, nullptr);
    if (!s) return false;
    // For long output, the bounded window is needed in full anyway.
    // Reserve it once to avoid reallocating the intermediate ring.
    if (c.length > (2u << 20))
        BrotliDecoderSetParameter(s, BROTLI_DECODER_PARAM_DISABLE_RING_BUFFER_REALLOCATION, 1);
    const uint8_t *input = c.bytes;
    uint8_t *output = dst + c.offset;
    size_t in = c.stored, out = c.length;
    if (prefix) {
        out = prefix;
        const auto status = BrotliDecoderDecompressStream(s, &in, &input, &out, &output, nullptr);
        if (status != BROTLI_DECODER_RESULT_NEEDS_MORE_OUTPUT || out) {
            BrotliDecoderDestroyInstance(s);
            return false;
        }
        release();
        out = c.length - prefix;
    }
    auto status = BrotliDecoderDecompressStream(s, &in, &input, &out, &output, nullptr);
    BrotliDecoderDestroyInstance(s);
    return status == BROTLI_DECODER_RESULT_SUCCESS && !in && !out;
}
#if defined(__APPLE__)
// A permutation lane covers two contiguous ranges, even when its output
// spans many resources. Its indexed low bytes can only be restored after
// both ranges have been decoded, including any crossed Brotli boundaries.
struct PendingLane {
    const Lane *lane;
    uint8_t *input;
    uint8_t *output;
    uint64_t depends;
};

static void restore_lane(void *context) {
    const auto &job = *static_cast<const PendingLane *>(context);
    unpack_lane(job.input, job.output, *job.lane);
}

struct LaneGroup {
    dispatch_group_t group = dispatch_group_create();
    ~LaneGroup() {
        if (group) {
            dispatch_group_wait(group, DISPATCH_TIME_FOREVER);
            dispatch_release(group);
        }
    }
};

// Call only for at most 32 pieces. Larger, fragmented inputs use the
// ordinary two-pass path so queue overhead stays bounded.
bool pipeline(std::vector<Chunk> &chunks, const std::vector<Lane> &lanes,
              uint8_t *planes, uint8_t *dst) {
    // Give each piece two completion bits. The first releases lanes
    // that fit entirely in the decoded prefix. The second covers every
    // crossing lane and the remainder. Raw pieces use only the second.
    const auto prefix = [](const Chunk &c) -> size_t {
        return c.stored && c.length >= (1u << 20) ? c.length * 3 / 4 : 0;
    };
    std::vector<PendingLane> jobs;
    jobs.reserve(lanes.size());
    for (const Lane &lane : lanes) {
        const Span &first = lane.spans.front();
        const size_t lo = first.offset, hi = lo + first.half;
        uint64_t depends = 0;
        for (size_t i = 0; i < chunks.size(); ++i) {
            const Chunk &c = chunks[i];
            for (size_t start : {lo, hi}) {
                const size_t end = start + lane.length;
                if (c.offset < end && c.offset + c.length > start) {
                    const bool needs_tail = end > c.offset + prefix(c);
                    depends |= uint64_t(1) << (2 * i + needs_tail);
                }
            }
        }
        if (!depends) return false;
        jobs.push_back({&lane, planes, dst, depends});
    }
    // Indexed low bytes require both planes before their final lookup.
    // Favor dense streams on these lanes. Include the stored bytes already
    // counted by cost(), for a weight of length + 4 * stored.
    const bool indexed = std::any_of(lanes.begin(), lanes.end(), [](const Lane &lane) {
        return lane.layout >= 2;
    });
    for (auto &c : chunks) {
        if (indexed) c.priority = 3 * c.stored;
        else if (c.stored * 4 >= c.length) c.priority = 4 * c.length;
        else if (c.stored * 8 > c.length) c.priority = c.length;
    }
    std::atomic<uint64_t> done{0};
    auto queue = dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0);
    // This guard joins all submitted jobs even after a failed stream.
    // It must be destroyed before the stable jobs vector and both buffers.
    LaneGroup pending;
    if (!pending.group) return false;
    return parallel(chunks, 10, [&](const Chunk &c) {
        const uint64_t bit = uint64_t(1) << (2 * (&c - chunks.data()));
        auto notify = [&](uint64_t flag) {
            // Only the final dependency submits the lane. Acquire all prior
            // writers before handing their completed bytes to the queue.
            const uint64_t ready = done.fetch_or(flag, std::memory_order_acq_rel) | flag;
            for (auto &job : jobs)
                if ((job.depends & flag) && (job.depends & ready) == job.depends)
                    dispatch_group_async_f(pending.group, queue, &job, restore_lane);
        };
        if (!expand(c, planes, prefix(c), [&] { notify(bit); })) return false;
        notify(bit << 1);
        return true;
    });
}
#endif
}  // namespace

static size_t encode_planes(const uint8_t *src, size_t size, uint8_t *dst, unsigned workers, Effort effort) {
    const bool fast = effort != Effort::Standard;
    if (!src || !dst || size < kMin || size > kMax || size % 16 || !workers) return 0;
    // Additional independent planes can run together on wider CPUs.
    // Never exceed the caller's budget.
    workers = std::min(workers, effort == Effort::Hybrid ? 10u : 8u);
    try {
        Counts counts{};
        std::vector<Region> rows;
        if (!classify(src, size, rows, counts, fast, effort == Effort::Hybrid)) return 0;
        std::vector<Chunk> chunks;
        std::unique_ptr<uint8_t[]> planes(new uint8_t[size]);
        if (effort == Effort::Hybrid) {
            for (auto &row : rows) choose_layout(src, row);
        }
        if (!arrange<true>(rows, counts, src, planes.get(), &chunks, workers, effort)) return 0;
        // Estimate each plane's match work before scheduling. Resource
        // bytes with few adjacent repeats are more expensive to compress.
        if (effort == Effort::Hybrid) {
            for (auto &c : chunks) {
                if (c.length < (1u << 20) || c.converter_window || c.dictionary_high || c.quick == 4 ||
                    (c.quick == 1 && !c.sample_high)) continue;
                const size_t repeats = matching_pairs(planes.get() + c.offset, c.length);
                if (c.long_history && repeats <= kSamplePairs / 4)
                    c.long_history = false;
                // A long run of identical bytes needs little search. Mixed
                // script pages with frequent but shorter runs benefit from
                // deeper matches, even when zero is the dominant high byte.
                if (c.sample_high && repeats >= kSamplePairs / 2) {
                    c.quick = repeats < kSamplePairs * 3 / 4 ? 4 : 3;
                    if (c.quick == 4) {
                        c.priority = 5 * c.length;
                        continue;
                    }
                }
                if (c.quick > 1)
                    c.priority = (kSamplePairs - repeats) * c.length / (kSamplePairs / 4);
            }
        }
        if (!parallel(chunks, workers, [&](Chunk &c) {
            c.encoded.reset(new uint8_t[c.length]);
            size_t stored = c.length;
            c.bytes = planes.get() + c.offset;
            int window = 22;
            // Bound the deep dictionary search to 512 KiB. Compact mixed
            // tables have fewer long runs and benefit from a wider search.
            if (effort == Effort::Hybrid && (c.quick == 4 || (c.sample_high && c.quick == 3)))
                window = 19;
            else if (effort == Effort::Hybrid && c.quick == 2 && !c.converter_window) {
                // Long byte tries have local repetition in their high bytes.
                // A small history also limits decoder working memory.
                if (c.dictionary_high) window = 17;
                else if (c.length < (2u << 20)) c.quick = 3;
                else window = 20;
            }
            if (c.converter_window && matching_pairs(c.bytes, c.length) >= kSamplePairs / 8) {
                // Sorting the low bytes by page has already brought related
                // entries together. Reserve the deeper search for high bytes.
                if (c.converter_window == 20) c.quick = 4;
                window = c.converter_window;
            }
            // Repetitive resource data can afford a longer history.
            // A shorter window on offsets keeps the final table chunk
            // from dominating the latency of the parallel batch.
            if (c.table_high) { c.quick = 3; window = 20; }
            if (c.long_history) { c.quick = 3; window = 21; }
            if (BrotliEncoderCompress(fast ? c.quick : c.quality, window, BROTLI_MODE_GENERIC, c.length,
                                      c.bytes, &stored, c.encoded.get()) && stored < c.length) {
                c.stored = stored;
                c.bytes = c.encoded.get();
            }
            return true;
        })) return 0;
        memcpy(dst, "NSI2", 4);
        for (size_t i = 0; i < kClasses; ++i) put16(dst + 4 + i * 2, counts[i]);
        size_t pos = kHeader;
        for (const auto &row : rows) {
            put32(dst + pos, row.start | (uint32_t(row.layout) << 28));
            pos += 4;
        }
        for (const auto &c : chunks) {
            size_t n = c.stored ? c.stored : c.length;
            if (size - pos <= n + 4) return 0;
            put32(dst + pos, c.stored);
            memcpy(dst + pos + 4, c.bytes, n);
            pos += n + 4;
        }
        return pos;
    } catch (...) { return 0; }
}

extern "C" size_t nop_planes_encode(const uint8_t *src, size_t size, uint8_t *dst, unsigned workers) {
    return encode_planes(src, size, dst, workers, Effort::Standard);
}

extern "C" size_t nop_planes_quick(const uint8_t *src, size_t size, uint8_t *dst, unsigned workers) {
    return encode_planes(src, size, dst, workers, Effort::Quick);
}

extern "C" size_t nop_planes_hybrid(const uint8_t *src, size_t size, uint8_t *dst, unsigned workers) {
    return encode_planes(src, size, dst, workers, Effort::Hybrid);
}

extern "C" int nop_planes_decode(const uint8_t *src, size_t stored, uint8_t *dst, size_t size) {
    if (!src || !dst || stored < kHeader || stored >= size ||
        size < kMin || size > kMax || size % 16 || memcmp(src, "NSI2", 4)) return 0;
    try {
        Counts counts{};
        size_t n = 0;
        for (size_t i = 0; i < kClasses; ++i) {
            counts[i] = u16(src + 4 + 2 * i);
            n += counts[i];
        }
        if (!counts[0] || n <= counts[0] || n > kRecords || n > (stored - kHeader) / 4) return 0;
        std::vector<Region> rows(n);
        std::vector<Region *> order;
        order.reserve(n);
        size_t pos = kHeader;
        for (auto &row : rows) {
            const uint32_t word = static_cast<uint32_t>(u32(src + pos));
            row.start = word & 0x0fffffffu;
            row.layout = word >> 28;
            if (row.layout > 3) return 0;
            pos += 4;
            if (row.start >= size || row.start % 16) return 0;
            order.push_back(&row);
        }
        if (rows[0].start != 0 || rows[0].layout) return 0;
        if (n < 2048) {
            std::sort(order.begin(), order.end(), [](const Region *a, const Region *b) {
                return a->start < b->start;
            });
        } else {
            // The 16-byte aligned offsets occupy at most 22 significant bits.
            // Two stable passes put them in physical order. Collect the counts
            // on the first read and keep prefix sums within the record cap.
            constexpr size_t width = 11, bins = 1u << width;
            static_assert(kRecords <= UINT16_MAX && kMax <= (16u << (2 * width)));
            std::array<uint16_t, bins> low{}, high{};
            std::vector<Region *> temp(n);
            for (const Region *row : order) {
                ++low[(row->start >> 4) & (bins - 1)];
                ++high[row->start >> (width + 4)];
            }
            uint16_t l = 0, h = 0;
            for (size_t i = 0; i < bins; ++i) {
                const uint16_t count_l = low[i], count_h = high[i];
                low[i] = l;
                high[i] = h;
                l += count_l;
                h += count_h;
            }
            for (Region *row : order) temp[low[(row->start >> 4) & (bins - 1)]++] = row;
            for (Region *row : temp) order[high[row->start >> (width + 4)]++] = row;
        }
        for (size_t i = 0; i < n; ++i) {
            size_t end = i + 1 < n ? order[i+1]->start : size;
            if (order[i]->start >= end) return 0;
            order[i]->length = end - order[i]->start;
        }
        std::vector<Chunk> chunks;
        std::vector<Lane> lanes;
        arrange<false>(rows, counts, nullptr, nullptr, &chunks, 8, Effort::Standard, &lanes);
        for (auto &c : chunks) {
            if (stored - pos < 4) return 0;
            c.stored = u32(src + pos);
            pos += 4;
            size_t length = c.stored ? c.stored : c.length;
            if (c.stored >= c.length || length > stored - pos) return 0;
            c.bytes = src + pos;
            pos += length;
        }
        if (pos != stored) return 0;
        std::unique_ptr<uint8_t[]> planes(new uint8_t[size]);
#if defined(__APPLE__)
        if (chunks.size() <= 32 && lanes.size() <= 128)
            return pipeline(chunks, lanes, planes.get(), dst);
#endif
        if (!parallel(chunks, 8, [&](const Chunk &c) {
                return expand(c, planes.get(), 0, [] {});
            })) return 0;
        return parallel(lanes, 8, [&](const Lane &l) {
            unpack_lane(planes.get(), dst, l);
            return true;
        });
    } catch (...) { return 0; }
}
