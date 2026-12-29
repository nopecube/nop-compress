// SPDX-License-Identifier: GPL-3.0-only
/* Reversible layout for fat Mach-O binaries with two CPU families.
   Each family gets an independent stream. Weave consecutive subtypes
   (including their padding) so related bytes share a short Brotli window. */
#ifndef NOP_SLICES_H
#define NOP_SLICES_H
#if defined(__APPLE__) || defined(__linux__)
#include <pthread.h>
#endif
#if defined(__APPLE__)
#include <dispatch/dispatch.h>
#endif
#if defined(__aarch64__) && defined(__ARM_NEON) && defined(__AARCH64EL__)
#include <arm_neon.h>
#endif
#define SLICES 129u
#define STRIPE (512u << 10)

typedef struct {
    size_t off[33], count, split, table;
    unsigned x86[32];
} slice_layout;

static uint32_t be32(const uint8_t *p) {
    return (uint32_t)p[0]<<24 | (uint32_t)p[1]<<16 | (uint32_t)p[2]<<8 | p[3];
}

static int layout(const uint8_t *src, size_t available, size_t size, slice_layout *s) {
    if (available < 8 || be32(src) != 0xcafebabe) return 0;
    s->count = be32(src+4);
    if (s->count < 2 || s->count > 32) return 0;
    s->table = 8 + s->count*20;
    if (available < s->table || s->table >= size) return 0;
    size_t previous = s->table;
    uint32_t family = 0;
    s->split = 0;
    for (size_t i=0; i<s->count; ++i) {
        const uint8_t *p = src + 8 + i*20;
        uint32_t cpu = be32(p);
        if (i && cpu != family) {
            if (s->split) return 0;
            s->split = i;
        }
        family = cpu;
        s->x86[i] = cpu == 7 || cpu == 0x01000007;
        s->off[i] = be32(p+8);
        size_t length = be32(p+12);
        if (s->off[i] < previous || s->off[i] >= size ||
            length < 4096 || length > size - s->off[i]) return 0;
        previous = s->off[i]+length;
    }
    s->off[s->count] = size;
    return s->split != 0;
}

/* Always consume five bytes at an E8/E9, including when the high byte
   excludes the transform. Otherwise a later overlapping displacement could
   change the high byte of a skipped instruction during the inverse scan. */
static void branch_offsets(uint8_t *p, size_t n, size_t offset, int reverse) {
    for (size_t i=0; i+4<n; ++i) {
#if defined(__aarch64__) && defined(__ARM_NEON) && defined(__AARCH64EL__)
        if (n-i >= 16) {
            uint8x16_t op = vshrq_n_u8(vld1q_u8(p+i), 1);
            uint8x16_t hits = vceqq_u8(op, vdupq_n_u8(0xe8u >> 1));
            /* One nibble per input byte, in little-endian address order. */
            uint8x8_t pairs = vshrn_n_u16(vreinterpretq_u16_u8(hits), 4);
            uint64_t mask = vget_lane_u64(vreinterpret_u64_u8(pairs), 0);
            if (!mask) {
                i += 15;
                continue;
            }
            i += (size_t)__builtin_ctzll(mask) >> 2;
            if (i + 4 >= n) break;
        }
#endif
        if (p[i] != 0xe8 && p[i] != 0xe9) continue;
        if (p[i+4] == 0 || p[i+4] == 255) {
            uint32_t v = p[i+1] | (p[i+2]<<8) | (p[i+3]<<16);
            uint32_t pos = (uint32_t)(offset+i);
            v = reverse ? v-pos : v+pos;
            p[i+1]=(uint8_t)v; p[i+2]=(uint8_t)(v>>8); p[i+3]=(uint8_t)(v>>16);
        }
        i+=4;
    }
}

typedef struct {
    const slice_layout *s;
    size_t first, last, raw, packed;
    const uint8_t *src;
    uint8_t *dst;
    int decode, success, quality;
    unsigned workers;
} slice_task;

#if defined(__APPLE__)
/* Flush nonfinal segments at byte boundaries and omit subsequent Brotli
   headers. Existing readers see one normal stream. */
typedef struct {
    const uint8_t *src;
    uint8_t *dst;
    size_t start, size, capacity, stored;
    unsigned postfix, hint, quality;
    BrotliEncoderOperation op;
} slice_segment;

static void encode_segment(void *context, size_t index) {
    slice_segment *part = (slice_segment *)context + index;
    BrotliEncoderState *state = BrotliEncoderCreateInstance(NULL, NULL, NULL);
    if (!state) return;
    const uint8_t *src = part->src + part->start;
    uint8_t *dst = part->dst + part->start;
    size_t left = part->size, available = part->capacity;
    /* Bound the encoder's ring while keeping multiple subtypes in reach. */
    int ok = BrotliEncoderSetParameter(state, BROTLI_PARAM_QUALITY, part->quality) &&
             BrotliEncoderSetParameter(state, BROTLI_PARAM_NPOSTFIX, part->postfix) &&
             BrotliEncoderSetParameter(state, BROTLI_PARAM_LGWIN, 21) &&
             BrotliEncoderSetParameter(state, BROTLI_PARAM_LGBLOCK, 17) &&
             BrotliEncoderSetParameter(state, BROTLI_PARAM_SIZE_HINT, part->hint) &&
             BrotliEncoderSetParameter(state, BROTLI_PARAM_STREAM_OFFSET, (uint32_t)part->start) &&
             BrotliEncoderCompressStream(state, part->op, &left, &src, &available, &dst, NULL) &&
             !left && !BrotliEncoderHasMoreOutput(state) &&
             (part->op == BROTLI_OPERATION_FLUSH || BrotliEncoderIsFinished(state));
    if (ok) part->stored = part->capacity - available;
    BrotliEncoderDestroyInstance(state);
}

typedef struct {
    slice_segment *parts;
    size_t count, workers;
} segment_jobs;

static void segment_worker(void *context, size_t index) {
    const segment_jobs *jobs = (const segment_jobs *)context;
    for (; index < jobs->count; index += jobs->workers)
        encode_segment(jobs->parts, index);
}

static size_t encode_segments(const uint8_t *buf, size_t size, uint8_t *dst,
                              size_t cap, size_t group, size_t count, unsigned workers,
                              unsigned postfix, unsigned hint, unsigned quality) {
    slice_segment parts[64];
    if (!workers || count < 2 || count > 64 ||
        (count - 1) * group >= cap || (count - 1) * group >= size) return 0;
    /* Record columns can contain incompressible bytes. Allow a few
       extra bytes per segment, then check the combined stream size. */
    uint8_t *scratch = count > 8 ? malloc(size + 128 * count) : NULL;
    if (count > 8 && !scratch) return 0;
    for (size_t i = 0; i < count; ++i) {
        int last = i + 1 == count;
        size_t start = i * group;
        size_t length = last ? size - start : group;
        if (scratch) {
            /* A final partial record adds a byte to each leading column. */
            const size_t remainder = size % count;
            start = i * (size / count) + (i < remainder ? i : remainder);
            length = size / count + (i < remainder);
        }
        /* In wide records the full table can find longer matches in
           low-alphabet columns. Keep smaller match tables for noisy
           columns, where the larger lookup costs memory without benefit. */
        unsigned span = hint;
        if (scratch && quality == 4 && length >= (32u << 10)) {
            uint8_t seen[256] = {0};
            unsigned distinct = 0;
            for (size_t j = 0; j < 512; ++j) {
                uint8_t value = buf[start + j];
                distinct += !seen[value];
                seen[value] = 1;
            }
            if (distinct <= 64) span = (unsigned)size;
        }
        parts[i] = (slice_segment){
            buf, scratch ? scratch + 128*i : dst, start, length,
            scratch ? length + 128 : (last ? cap - start : group), 0,
            postfix, span, quality,
            last ? BROTLI_OPERATION_FINISH : BROTLI_OPERATION_FLUSH
        };
    }
    /* The larger Q4 match table needs 4 MiB per active job. Bound the
       number in flight without changing the emitted column boundaries. */
    if (scratch && quality == 4 && workers > 8) workers = 8;
    /* Keep identical segment boundaries even for a single worker. */
    segment_jobs jobs = {parts, count, workers < count ? workers : count};
    if (jobs.workers == 1) segment_worker(&jobs, 0);
    else dispatch_apply_f(jobs.workers, DISPATCH_APPLY_AUTO, &jobs, segment_worker);
    size_t total = 0;
    for (size_t i = 0; i < count; ++i) {
        if (!parts[i].stored || parts[i].stored > cap - total) {
            free(scratch);
            return 0;
        }
        if (scratch || i)
            memmove(dst + total, parts[i].dst + parts[i].start, parts[i].stored);
        total += parts[i].stored;
    }
    free(scratch);
    return total;
}

static int parallel_slices(slice_task *t, const uint8_t *buf) {
    const size_t group = STRIPE * (t->last - t->first);
    /* Merge short tails to retain context and cap the number of encoders. */
    const size_t count = (t->raw + group - 1 - (group >> 2)) / group;
    /* ARM's four-byte-aligned instructions benefit from a match table
       sized for one stripe. Use the full group for variable-width x86.
       Keep all Brotli parameters except the offset constant per family. */
    if (count > 4) return 0;
    int x86 = t->s->x86[t->first];
    size_t stored = encode_segments(buf, t->raw, t->dst, t->packed, group, count, t->workers,
                                    x86 ? 0 : 2, x86 ? (unsigned)group : STRIPE, 5);
    if (!stored) return 0;
    t->packed = stored;
    return 1;
}
#endif

static void *slice_work(void *context) {
    slice_task *t = (slice_task *)context;
    const slice_layout *s = t->s;
    uint8_t *buf = (uint8_t *)malloc(t->raw);
    if (!buf) return NULL;
    if (t->decode && !lane_inflate(t->src, t->packed, buf, t->raw)) goto done;
    size_t pos = 0;
    for (size_t step=0; step<t->raw; step+=STRIPE) {
        for (size_t i=t->first; i<t->last; ++i) {
            size_t n = s->off[i+1]-s->off[i];
            if (step >= n) continue;
            n = n-step > STRIPE ? STRIPE : n-step;
            size_t offset = s->off[i]+step;
            if (!t->decode) memcpy(buf+pos, t->src+offset, n);
            if (s->x86[i]) branch_offsets(buf+pos, n, step, t->decode);
            if (t->decode) memcpy(t->dst+offset, buf+pos, n);
            pos += n;
        }
    }
    if (!t->first) {
        size_t gap = s->off[0]-s->table;
        if (t->decode) memcpy(t->dst+s->table, buf+pos, gap);
        else memcpy(buf+pos, t->src+s->table, gap);
        pos += gap;
    }
#if defined(__APPLE__)
    if (pos == t->raw && !t->decode && t->quality == 4 && t->last - t->first >= 2 &&
        parallel_slices(t, buf)) {
        t->success = 1;
        goto done;
    }
#endif
    if (pos == t->raw)
        t->success = t->decode || BrotliEncoderCompress(t->quality, 22, BROTLI_MODE_GENERIC,
                                                        pos, buf, &t->packed, t->dst);
done:
    free(buf);
    return NULL;
}

static size_t slice_streams(const uint8_t *src, size_t stored, uint8_t *dst,
                            size_t expected, int decode, int quality, unsigned workers) {
    slice_layout s;
    if (!workers || !layout(src, stored, expected, &s)) return 0;
    size_t header = s.table + 4;
    if (stored <= header || expected <= header) return 0;
    size_t left = s.off[s.split] - s.table, right = expected-s.off[s.split];
    size_t split = decode ? be32(src+s.table) : left;
    if (split == 0 || split >= stored-header || split > left ||
        (decode && stored-header-split > right)) return 0;
    /* Encoding uses disjoint fixed-capacity output windows. Move the second
       compressed region only after both tasks have finished. */
    unsigned second = workers > 1 ? workers / 2 : 1;
    slice_task a = {&s, 0, s.split, left, split, decode ? src+header : src,
                    decode ? dst : dst+header, decode, 0, quality, workers - workers / 2};
    slice_task b = {&s, s.split, s.count, right, stored-header-split,
                    decode ? src+header+split : src,
                    decode ? dst : dst+header+split, decode, 0, quality, second};
#if defined(__APPLE__) || defined(__linux__)
    pthread_t worker;
    int started = workers > 1 && pthread_create(&worker, NULL, slice_work, &b) == 0;
    if (!started) slice_work(&b);
    slice_work(&a);
    if (started) pthread_join(worker, NULL);
#else
    slice_work(&b);
    slice_work(&a);
#endif
    if (!a.success || !b.success || !a.packed || !b.packed) return 0;
    memcpy(dst, src, s.table);
    if (decode) return expected;
    for (unsigned i=0; i<4; ++i) dst[s.table+i]=(uint8_t)(a.packed>>(24-8*i));
    memmove(dst+header+a.packed, b.dst, b.packed);
    return header+a.packed+b.packed;
}

/* Pair corresponding regions of two subtypes. Keep the first three
   cuts page-aligned across all subtypes so related code stays together.
   Use a smaller tail for trailing tables and signatures. */
#define PAIRED_SLICES 130u
enum { PAIR_PARTS = 4, PAIR_COUNT = 8 };

typedef struct {
    const slice_layout *layout;
    const uint8_t *input;
    uint8_t *output;
    size_t stored;
    int decode, ok;
} pair_job;

typedef struct {
    pair_job jobs[PAIR_COUNT];
    size_t workers, stripe;
} pair_group;

static size_t pair_size(const slice_layout *s, size_t j, size_t stripe,
                        size_t *offset, size_t *length) {
    const size_t first = (j / PAIR_PARTS) * 2, piece = j % PAIR_PARTS;

    size_t total = j == 0 ? s->off[0] - s->table : 0;
    for (size_t i = 0; i < 2; ++i) {
        const size_t n = s->off[first+i+1] - s->off[first+i];
        offset[i] = stripe * piece;
        length[i] = piece + 1 == PAIR_PARTS ? n - offset[i] : stripe;
        total += length[i];
    }
    return total;
}

static void pair_worker(void *context, size_t index) {
    pair_group *group = context;
    for (size_t j = index; j < PAIR_COUNT; j += group->workers) {
        pair_job *part = group->jobs + j;
        const slice_layout *s = part->layout;
        const size_t first = (j / PAIR_PARTS) * 2;
        size_t start[2], length[2];
        const size_t total = pair_size(s, j, group->stripe, start, length);
        uint8_t *buf = malloc(total);
        if (!buf) return;
        if (part->decode && !lane_inflate(part->input, part->stored, buf, total)) {
            free(buf);
            return;
        }
        size_t pos = 0;
        for (size_t i = 0; i < 2; ++i) {
            const size_t off = s->off[first+i] + start[i];
            if (!part->decode) memcpy(buf+pos, part->input+off, length[i]);
            if (s->x86[first+i]) branch_offsets(buf+pos, length[i], start[i], part->decode);
            if (part->decode) memcpy(part->output+off, buf+pos, length[i]);
            pos += length[i];
        }
        if (!j && total > pos) {
            if (part->decode) memcpy(part->output+s->table, buf+pos, total-pos);
            else memcpy(buf+pos, part->input+s->table, total-pos);
        }
        if (part->decode) part->ok = 1;
#if defined(__APPLE__)
        else {
            slice_segment enc = {buf, part->output, 0, total, part->stored, 0,
                s->x86[first] ? 0u : 2u, STRIPE, 6, BROTLI_OPERATION_FINISH};
            encode_segment(&enc, 0);
            part->stored = enc.stored;
            part->ok = enc.stored != 0;
        }
#endif
        free(buf);
    }
}

static size_t paired_streams(const uint8_t *src, size_t stored, uint8_t *dst,
                             size_t expected, int decode, unsigned workers) {
    slice_layout s;
    if (!workers || !layout(src, stored, expected, &s) || s.count != 4 || s.split != 2) return 0;
    const size_t header = s.table + 4 * PAIR_COUNT;
    if (stored <= header || expected <= header) return 0;
    size_t shortest = expected, longest = 0;
    for (unsigned i = 0; i < 4; ++i) {
        const size_t n = s.off[i+1] - s.off[i];
        if (n < shortest) shortest = n;
        if (n > longest) longest = n;
    }
    if (shortest < (1u << 20) || longest - shortest > shortest / 8) return 0;
    pair_group group = {0};
    /* Even after rounding up, 3 * stripe < shortest for spans >= 1 MiB. */
    group.stripe = (shortest * 4 / 15 + 16383) & ~(size_t)16383;
    size_t p = header;
    for (unsigned j = 0; j < PAIR_COUNT; ++j) {
        size_t start[2], length[2], raw = pair_size(&s, j, group.stripe, start, length);
        size_t n = decode ? be32(src+s.table+4*j) : raw;
        if (!decode && n > stored - p) n = stored - p;
        if (!n || n > raw || n > stored - p) return 0;
        group.jobs[j] = (pair_job){&s, decode ? src+p : src,
                                  decode ? dst : dst+p, n, decode, 0};
        p += n;
    }
    if (decode && p != stored) return 0;
#if defined(__APPLE__)
    group.workers = workers < PAIR_COUNT ? workers : PAIR_COUNT;
    if (group.workers > 1) dispatch_apply_f(group.workers, DISPATCH_APPLY_AUTO, &group, pair_worker);
    else
#endif
    {
        group.workers = 1;
        pair_worker(&group, 0);
    }
    for (unsigned j = 0; j < PAIR_COUNT; ++j)
        if (!group.jobs[j].ok) return 0;
    memcpy(dst, src, s.table);
    if (decode) return expected;
    p = header;
    for (unsigned j = 0; j < PAIR_COUNT; ++j) {
        const pair_job *part = group.jobs + j;
        for (unsigned k = 0; k < 4; ++k)
            dst[s.table + 4*j + k] = (uint8_t)(part->stored >> (24 - 8*k));
        memmove(dst+p, part->output, part->stored);
        p += part->stored;
    }
    return p;
}
#endif
