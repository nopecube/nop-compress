# SPDX-License-Identifier: GPL-3.0-only
# Bounded little-endian numeric kernels for the Windows build. Unsigned
# arithmetic wraps modulo 2**64. Writing only the low bytes reduces it
# modulo the sample width. Keep memoryview bounds checks enabled.
from cpython.bytes cimport PyBytes_AS_STRING, PyBytes_FromStringAndSize
from libc.stdint cimport int64_t, uint32_t, uint64_t
from libc.math cimport log2

cdef inline void check_width(int w) except *:
    if w != 1 and w != 2 and w != 4 and w != 8:
        raise ValueError("invalid numeric width")


cdef inline uint64_t read_word(const unsigned char[::1] a, Py_ssize_t offset, int w) except? 0:
    cdef int j
    cdef uint64_t value = 0
    for j in range(w):
        value |= (<uint64_t>a[offset+j]) << (8*j)
    return value


cdef inline int put_word(unsigned char[::1] a, Py_ssize_t offset, int w, uint64_t value) except -1:
    cdef int j
    for j in range(w):
        a[offset+j] = <unsigned char>(value >> (8*j))
    return 0


def polynomial(uint64_t first, uint64_t slope, uint64_t curve, Py_ssize_t count, int w):
    check_width(w)
    if not 0 <= count <= (1 << 20) // w:
        raise ValueError("invalid polynomial length")
    data = bytearray(count*w)
    cdef unsigned char[::1] out = data
    cdef Py_ssize_t i
    for i in range(count):
        put_word(out, i*w, w, first)
        first += slope
        slope += curve
    return data


def differences(const unsigned char[::1] src not None, int w, int lag, bint zigzag):
    check_width(w)
    cdef Py_ssize_t size = src.shape[0]
    if size > 1 << 20 or size % w or lag < 1:
        raise ValueError("invalid differences layout")
    if lag >= size // w:
        return b""
    cdef Py_ssize_t skip = w*lag, i
    cdef uint64_t delta, sign
    data = bytearray(size-skip)
    cdef unsigned char[::1] out = data
    for i in range((size-skip) // w):
        delta = read_word(src, i*w+skip, w) - read_word(src, i*w, w)
        if zigzag:
            sign = (delta >> (8*w-1)) & 1
            delta = (delta << 1) ^ (0 - sign)
        put_word(out, i*w, w, delta)
    return bytes(data)


def unfold(const unsigned char[::1] src not None, int w, uint64_t first):
    check_width(w)
    cdef Py_ssize_t size = src.shape[0], i
    if size > (1 << 20)-w or size % w:
        raise ValueError("invalid residual size")
    cdef uint64_t v
    data = bytearray(size+w)
    cdef unsigned char[::1] out = data
    put_word(out, 0, w, first)
    for i in range(size // w):
        v = read_word(src, i*w, w)
        first += (v >> 1) ^ (0 - (v & 1))
        put_word(out, (i+1)*w, w, first)
    return data


def residuals(payload, Py_ssize_t pos, Py_ssize_t n, int w, seeds, read_minimum):
    check_width(w)
    if payload is None:
        raise ValueError("missing residual payload")
    cdef const unsigned char[::1] src = payload
    cdef Py_ssize_t size = src.shape[0], written = len(seeds)
    if written not in (1, 2) or not written <= n <= (1 << 20) // w or not 0 <= pos <= size:
        raise ValueError("invalid residual layout")
    data = bytearray(n*w)
    cdef unsigned char[::1] out = data
    cdef bint second = written == 2
    cdef uint64_t value = seeds[0], slope = 0
    put_word(out, 0, w, value)
    if second:
        slope = seeds[1]
        value += slope
        put_word(out, w, w, value)

    cdef uint64_t maximum = ((<uint64_t>1) << (8*w-1)) - 1
    cdef uint64_t limit, field_mask, offset, delta
    cdef int64_t low
    cdef int count, bits, length, i, bit, shift, span
    cdef Py_ssize_t p
    while written < n:
        count = min(64, n-written)
        # Share the scalar varint reader and its range/canonicality checks.
        low, pos = read_minimum(payload, pos, w)
        if not 0 <= pos < size:
            raise ValueError("missing numeric bit width")
        bits = src[pos]
        pos += 1
        length = (count*bits + 7) // 8
        if bits > 8*w or length > size-pos:
            raise ValueError("invalid numeric bit packing")
        # Compare offsets before adding: signed 64-bit overflow is undefined.
        limit = maximum - <uint64_t>low
        field_mask = <uint64_t>-1
        if bits < 64:
            field_mask = ((<uint64_t>1) << bits) - 1
        for i in range(count):
            bit = bits*i
            shift = bit & 7
            p = pos + (bit >> 3)
            span = (bits + shift + 7) >> 3
            offset = read_word(src, p, min(8, span)) >> shift
            if span == 9:
                # An unaligned field can straddle nine bytes. Here shift > 0.
                offset |= (<uint64_t>src[p+8]) << (64-shift)
            offset &= field_mask
            if offset > limit:
                raise ValueError("numeric residual outside signed word range")
            delta = <uint64_t>low + offset
            if second:
                slope += delta
            else:
                slope = delta
            value += slope
            put_word(out, (written+i)*w, w, value)
        pos += length
        shift = (bits*count) & 7
        if shift and src[pos-1] >> shift:
            raise ValueError("nonzero numeric padding")
        written += count
    return data, pos

def xor_words(const unsigned char[::1] src not None, uint32_t mask):
    """XOR every little-endian 32-bit word in a bounded contiguous span."""
    cdef Py_ssize_t size = src.shape[0], i
    if size > 1 << 20 or size % 4:
        raise ValueError("invalid XOR word span")
    if not size:
        return b""
    cdef bytes result = PyBytes_FromStringAndSize(NULL, size)
    cdef unsigned char* out = <unsigned char*>PyBytes_AS_STRING(result)
    cdef const unsigned char* data = &src[0]
    cdef unsigned char a = <unsigned char>mask, b = <unsigned char>(mask >> 8)
    cdef unsigned char c = <unsigned char>(mask >> 16), d = <unsigned char>(mask >> 24)
    # Both buffers span size bytes, a multiple of four. Byte access also
    # supports unaligned source slices independently of host endianness.
    for i in range(0, size, 4):
        out[i] = data[i] ^ a
        out[i + 1] = data[i + 1] ^ b
        out[i + 2] = data[i + 2] ^ c
        out[i + 3] = data[i + 3] ^ d
    return result


def font_flag_run(const unsigned char[::1] data, Py_ssize_t pos,
                  Py_ssize_t end, unsigned int points):
    cdef unsigned int flag, count, seen = 0, x = 0, y = 0
    if pos < 0 or end > data.shape[0] or points > 65536:
        raise ValueError("Invalid TrueType flag bounds")
    while seen < points:
        if pos >= end:
            raise ValueError("Truncated TrueType flags")
        flag = data[pos]
        pos += 1
        count = 1
        if flag & 8:
            if pos >= end:
                raise ValueError("Truncated TrueType run")
            count += data[pos]
            pos += 1
        seen += count
        x += count * (1 if flag & 2 else 0 if flag & 16 else 2)
        y += count * (1 if flag & 4 else 0 if flag & 32 else 2)
    if seen != points:
        raise ValueError("Invalid TrueType flag count")
    return pos, x, y


def font_split_hints(const unsigned char[::1] data):
    """Distribute TTF PUSH operands without interpreting hint programs."""
    cdef Py_ssize_t pos = 0, i, n, size = data.shape[0]
    cdef unsigned int op
    cdef bytearray ops = bytearray(), counts = bytearray(), values = bytearray()
    cdef bytearray high = bytearray(), low = bytearray()
    while pos < size:
        op = data[pos]
        pos += 1
        ops.append(op)
        if op == 64 or op == 65:
            if pos >= size:
                raise ValueError("Truncated TrueType hint count")
            n = data[pos]
            pos += 1
            counts.append(n)
        elif 176 <= op <= 191:
            n = (op & 7) + 1
        else:
            continue
        if op == 65 or 184 <= op <= 191:
            if 2*n > size-pos:
                raise ValueError("Truncated TrueType word operands")
            for i in range(n):
                high.append(data[pos])
                low.append(data[pos+1])
                pos += 2
        else:
            if n > size-pos:
                raise ValueError("Truncated TrueType byte operands")
            for i in range(n):
                values.append(data[pos])
                pos += 1
    return [ops, counts, values, high, low]



def font_join_hints(lanes):
    """Rebuild TTF PUSH instructions into a single exact-sized buffer."""
    cdef const unsigned char[::1] ops = lanes[0], counts = lanes[1], values = lanes[2]
    cdef const unsigned char[::1] high = lanes[3], low = lanes[4]
    cdef Py_ssize_t size = sum(len(lane) for lane in lanes)
    if size > 64 << 20 or high.shape[0] != low.shape[0]:
        raise ValueError("Invalid TrueType hint lanes")
    result = bytearray(size)
    cdef unsigned char[::1] out = result
    cdef Py_ssize_t pos = 0, ci = 0, vi = 0, wi = 0, oi, j, n
    cdef unsigned int op
    for oi in range(ops.shape[0]):
        op = ops[oi]
        out[pos] = op
        pos += 1
        if op == 64 or op == 65:
            if ci >= counts.shape[0]:
                raise ValueError("Truncated TrueType hint count")
            n = counts[ci]
            ci += 1
            out[pos] = n
            pos += 1
        elif 176 <= op <= 191:
            n = (op & 7) + 1
        else:
            continue
        if op == 65 or 184 <= op <= 191:
            if n > high.shape[0] - wi:
                raise ValueError("Truncated TrueType word operands")
            for j in range(n):
                out[pos] = high[wi]
                out[pos + 1] = low[wi]
                wi += 1
                pos += 2
        else:
            if n > values.shape[0] - vi:
                raise ValueError("Truncated TrueType byte operands")
            for j in range(n):
                out[pos] = values[vi]
                pos += 1
                vi += 1
    if pos != size:
        raise ValueError("Unused TrueType hint data")
    return result


def font_xor_delta(const unsigned char[::1] data not None, bint reverse=False):
    """Apply or undo an adjacent-byte XOR delta in a bounded lane."""
    cdef Py_ssize_t size = data.shape[0], i
    cdef unsigned char previous = 0, value
    if size > 64 << 20:
        raise ValueError("TrueType lane exceeds limit")
    if not size:
        return b""
    cdef bytes result = PyBytes_FromStringAndSize(NULL, size)
    cdef unsigned char *out = <unsigned char *>PyBytes_AS_STRING(result)
    cdef const unsigned char *src = &data[0]
    if reverse:
        for i in range(size):
            previous ^= src[i]
            out[i] = previous
    else:
        for i in range(size):
            value = src[i]
            out[i] = value ^ previous
            previous = value
    return result


def font_xor_delta_is_beneficial(const unsigned char[::1] data not None):
    """Compare byte entropy for the original and adjacent-XOR streams."""
    cdef Py_ssize_t size = data.shape[0], i
    cdef unsigned char previous = 0, value
    cdef uint64_t original[256]
    cdef uint64_t delta[256]
    cdef double original_score = 0.0, delta_score = 0.0
    cdef int j
    if size > 64 << 20:
        raise ValueError("TrueType lane exceeds limit")
    for j in range(256):
        original[j] = 0
        delta[j] = 0
    for i in range(size):
        value = data[i]
        original[value] += 1
        delta[value ^ previous] += 1
        previous = value
    if not size:
        return False
    for j in range(256):
        if original[j]:
            original_score += original[j] * log2(original[j])
        if delta[j]:
            delta_score += delta[j] * log2(delta[j])
    return delta_score > original_score + 0.03 * size


cdef extern from *:
    """
    #include <stdint.h>
    #ifndef _WIN32
    #include <sys/stat.h>
    #include <unistd.h>
    #include <sys/uio.h>
    #include <fcntl.h>
    #include <errno.h>
    static int tiny_same(const struct stat *s, uint64_t dev, uint64_t ino,
                         int size, int64_t modified, int64_t changed) {
    #ifdef __APPLE__
      #define TINY_MTIME st_mtimespec
      #define TINY_CTIME st_ctimespec
    #else
      #define TINY_MTIME st_mtim
      #define TINY_CTIME st_ctim
    #endif
      return S_ISREG(s->st_mode) && (uint64_t)s->st_dev == dev
          && (uint64_t)s->st_ino == ino && s->st_size == size
          && s->TINY_MTIME.tv_sec == modified / 1000000000 - (modified % 1000000000 < 0)
          && s->TINY_MTIME.tv_nsec == (modified % 1000000000 + 1000000000) % 1000000000
          && s->TINY_CTIME.tv_sec == changed / 1000000000 - (changed % 1000000000 < 0)
          && s->TINY_CTIME.tv_nsec == (changed % 1000000000 + 1000000000) % 1000000000;
    }
    #endif
    static int tiny_read(const char *path, uint64_t dev, uint64_t ino, int size,
                         int64_t modified, int64_t changed, char *out) {
    #ifdef _WIN32
      return -1;
    #else
      struct stat st;
      int fd = open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
      if (fd < 0) return -1;
      int ok = fstat(fd, &st) == 0 && tiny_same(&st, dev, ino, size, modified, changed);
      if (ok) {
        char extra;
        struct iovec buffers[2] = {{out, (size_t)size}, {&extra, 1}};
        ssize_t n;
        do { n = readv(fd, buffers, 2); } while (n < 0 && errno == EINTR);
        ok = n == size && fstat(fd, &st) == 0
           && tiny_same(&st, dev, ino, size, modified, changed);
      }
      close(fd);
      return ok && lstat(path, &st) == 0 && tiny_same(&st, dev, ino, size, modified, changed) ? 0 : -1;
    #endif
    }
    """
    int tiny_read(const char *path, uint64_t dev, uint64_t ino, int size,
                  int64_t modified, int64_t changed, char *out) noexcept nogil


def read_tiny(bytes path, uint64_t dev, uint64_t ino, int size, int64_t modified, int64_t changed):
    if not 0 <= size <= 4096 or b"\x00" in path:
        raise ValueError("Invalid small file")
    cdef bytes data = PyBytes_FromStringAndSize(NULL, size)
    cdef char *dest = PyBytes_AS_STRING(data)
    cdef const char *name = path
    cdef int rc
    with nogil:
        rc = tiny_read(name, dev, ino, size, modified, changed, dest)
    if rc:
        raise ValueError("Could not read unchanged regular file: " + path.decode(errors="replace"))
    return data


cdef struct _TinyRead:
    const char *path
    uint64_t dev, ino
    int size
    int64_t modified, changed
    char *out


def read_tiny_batch(tuple entries not None):
    """Read a bounded worker batch under one GIL release, in archive order."""
    cdef _TinyRead jobs[64]
    cdef Py_ssize_t i, count = len(entries)
    cdef bytes path, data
    cdef int rc = 0
    if count > 64:
        raise ValueError("Too many small files")
    # Keep immutable paths and output buffers alive across the native loop.
    paths, rows = [], []
    for i in range(count):
        name, path, identity = entries[i]
        dev, ino, size, modified, changed = identity
        jobs[i].size = size
        if not 0 <= jobs[i].size <= 4096 or path is None or b"\x00" in path:
            raise ValueError("Invalid small file")
        if not (-(1 << 63) <= modified < (1 << 63) and
                -(1 << 63) <= changed < (1 << 63)):
            return None  # Use the existing reader for out-of-range timestamps.
        jobs[i].dev = dev
        jobs[i].ino = ino
        jobs[i].modified = modified
        jobs[i].changed = changed
        paths.append(path)
        jobs[i].path = PyBytes_AS_STRING(path)
        data = PyBytes_FromStringAndSize(NULL, jobs[i].size)
        rows.append((name, data))
        jobs[i].out = PyBytes_AS_STRING(data)
    with nogil:
        for i in range(count):
            rc = tiny_read(jobs[i].path, jobs[i].dev, jobs[i].ino, jobs[i].size,
                           jobs[i].modified, jobs[i].changed, jobs[i].out)
            if rc:
                break
    if rc:
        raise ValueError("Could not read unchanged regular file: " +
                         paths[i].decode(errors="replace"))
    return rows


def font_split_glyphs(const unsigned char[::1] data not None,
                      Py_ssize_t glyf_start, Py_ssize_t glyf_size,
                      offsets):
    """Split validated glyf glyph records into reversible byte lanes."""
    cdef list lanes = [bytearray() for _ in range(9)]
    cdef object heads = lanes[0]
    cdef object ends = lanes[1]
    cdef object lengths = lanes[2]
    cdef object other = lanes[3]
    cdef object flags = lanes[4]
    cdef object xs = lanes[5]
    cdef object ys = lanes[6]
    cdef object padding = lanes[7]
    cdef object hints = lanes[8]
    cdef Py_ssize_t i, left, right, a, b, p, start, pos
    cdef Py_ssize_t points, seen, count, x, y, end
    cdef int nc, hint_size, flag

    if glyf_start < 0 or glyf_size < 0 or glyf_start + glyf_size > data.shape[0]:
        raise ValueError("invalid glyf table bounds")
    if len(offsets) < 2:
        raise ValueError("invalid glyph offsets")
    for i in range(len(offsets) - 1):
        left = offsets[i]
        right = offsets[i + 1]
        if left < 0 or right < left or right > glyf_size:
            raise ValueError("invalid glyph offsets")
        if left == right:
            continue
        a = glyf_start + left
        b = glyf_start + right
        if b - a < 10:
            raise ValueError("short glyph")
        heads.extend(data[a:a + 10])
        nc = (<int>data[a] << 8) | data[a + 1]
        if nc & 0x8000:
            nc -= 0x10000
        if nc <= 0:
            other.extend(data[a + 10:b])
            continue
        p = a + 10 + 2 * nc
        if p + 2 > b:
            raise ValueError("glyph endpoint overrun")
        ends.extend(data[a + 10:p])
        points = ((<int>data[p - 2] << 8) | data[p - 1]) + 1
        hint_size = ((<int>data[p] << 8) | data[p + 1])
        lengths.extend(data[p:p + 2])
        start = p + 2 + hint_size
        if start > b:
            raise ValueError("glyph hint overrun")
        hints.extend(data[p + 2:start])
        pos = start
        seen = 0
        x = 0
        y = 0
        while seen < points:
            if pos >= b:
                raise ValueError("truncated glyph flags")
            flag = data[pos]
            pos += 1
            count = 1
            if flag & 8:
                if pos >= b:
                    raise ValueError("truncated glyph flag repeat")
                count += data[pos]
                pos += 1
            seen += count
            if flag & 2:
                x += count
            elif not flag & 16:
                x += 2 * count
            if flag & 4:
                y += count
            elif not flag & 32:
                y += 2 * count
        if seen != points:
            raise ValueError("invalid glyph flag repeat")
        end = pos + x + y
        if end > b:
            raise ValueError("truncated glyph coordinates")
        flags.extend(data[start:pos])
        xs.extend(data[pos:pos + x])
        ys.extend(data[pos + x:end])
        padding.extend(data[end:b])
    padding.extend(data[glyf_start + offsets[len(offsets) - 1]:glyf_start + glyf_size])
    return lanes


def font_restore_glyphs(unsigned char[::1] out not None,
                        Py_ssize_t glyf_start, Py_ssize_t glyf_size,
                        offsets, const unsigned char[::1] heads not None,
                        const unsigned char[::1] ends not None,
                        const unsigned char[::1] lengths not None,
                        const unsigned char[::1] other not None,
                        const unsigned char[::1] flags not None,
                        const unsigned char[::1] xs not None,
                        const unsigned char[::1] ys not None,
                        const unsigned char[::1] padding not None,
                        const unsigned char[::1] hints not None):
    """Restore glyph records from validated field lanes into the output."""
    cdef Py_ssize_t head_rows, end_rows, hi=0, ei=0, li=0, oi=0
    cdef Py_ssize_t fi=0, xi=0, yi=0, pi=0, hni=0
    cdef Py_ssize_t i, left, right, a, b, p, hint_end, pos, seen, points
    cdef Py_ssize_t count, x, y, end, n
    cdef int nc, hint_size, flag, endpoint

    if glyf_start < 0 or glyf_size < 0 or glyf_start + glyf_size > out.shape[0]:
        raise ValueError("invalid glyf table bounds")
    if len(offsets) < 2 or heads.shape[0] % 10 or ends.shape[0] % 2:
        raise ValueError("invalid glyph lane layout")
    head_rows = heads.shape[0] // 10
    end_rows = ends.shape[0] // 2
    for i in range(len(offsets) - 1):
        left = offsets[i]
        right = offsets[i + 1]
        if left < 0 or right < left or right > glyf_size:
            raise ValueError("invalid glyph offsets")
        if left == right:
            continue
        a = glyf_start + left
        b = glyf_start + right
        if b - a < 10 or hi >= head_rows:
            raise ValueError("truncated glyph headers")
        for n in range(10):
            out[a + n] = heads[n * head_rows + hi]
        hi += 1
        nc = (<int>out[a] << 8) | out[a + 1]
        if nc & 0x8000:
            nc -= 0x10000
        if nc <= 0:
            n = b - a - 10
            if n > other.shape[0] - oi:
                raise ValueError("truncated composite glyph lane")
            for count in range(n):
                out[a + 10 + count] = other[oi + count]
            oi += n
            continue
        n = 2 * nc
        if n > ends.shape[0] - ei or n > 2 * end_rows - ei:
            raise ValueError("truncated glyph endpoint lane")
        p = a + 10 + n
        if p + 2 > b:
            raise ValueError("glyph endpoint overrun")
        for count in range(n):
            out[a + 10 + count] = ends[(ei + count) // 2 + ((ei + count) % 2) * end_rows]
        endpoint = ((<int>out[p - 2] << 8) | out[p - 1])
        ei += n
        if li + 2 > lengths.shape[0]:
            raise ValueError("truncated glyph instruction length lane")
        hint_size = (<int>lengths[li] << 8) | lengths[li + 1]
        out[p] = lengths[li]
        out[p + 1] = lengths[li + 1]
        li += 2
        hint_end = p + 2 + hint_size
        if hint_end > b or hint_size > hints.shape[0] - hni:
            raise ValueError("truncated glyph instructions")
        for count in range(hint_size):
            out[p + 2 + count] = hints[hni + count]
        hni += hint_size
        pos = hint_end
        points = endpoint + 1
        seen = 0
        x = 0
        y = 0
        while seen < points:
            if pos >= b or fi >= flags.shape[0]:
                raise ValueError("truncated glyph flags")
            flag = flags[fi]
            fi += 1
            pos += 1
            count = 1
            if flag & 8:
                if pos >= b or fi >= flags.shape[0]:
                    raise ValueError("truncated glyph flag repeat")
                count += flags[fi]
                fi += 1
                pos += 1
            seen += count
            if flag & 2:
                x += count
            elif not flag & 16:
                x += 2 * count
            if flag & 4:
                y += count
            elif not flag & 32:
                y += 2 * count
        if seen != points or pos + x + y > b:
            raise ValueError("invalid glyph flag or coordinate bounds")
        n = pos - hint_end
        if n > flags.shape[0] - (fi - n):
            raise ValueError("truncated glyph flag lane")
        for count in range(n):
            out[hint_end + count] = flags[fi - n + count]
        if x > xs.shape[0] - xi or y > ys.shape[0] - yi:
            raise ValueError("truncated glyph coordinate lane")
        for count in range(x):
            out[pos + count] = xs[xi + count]
        xi += x
        for count in range(y):
            out[pos + x + count] = ys[yi + count]
        yi += y
        end = pos + x + y
        n = b - end
        if n > padding.shape[0] - pi:
            raise ValueError("truncated glyph padding lane")
        for count in range(n):
            out[end + count] = padding[pi + count]
        pi += n
    n = glyf_size - offsets[len(offsets) - 1]
    if n > padding.shape[0] - pi:
        raise ValueError("truncated trailing glyf padding")
    for count in range(n):
        out[glyf_start + offsets[len(offsets) - 1] + count] = padding[pi + count]
    pi += n
    if (hi != head_rows or ei != ends.shape[0] or li != lengths.shape[0]
            or oi != other.shape[0] or fi != flags.shape[0] or xi != xs.shape[0]
            or yi != ys.shape[0] or pi != padding.shape[0] or hni != hints.shape[0]):
        raise ValueError("unused glyph lane data")


cdef extern from * nogil:
    """
    #include <stdint.h>
    #include <string.h>
    /* Supported desktop targets are little endian. Copying via memcpy keeps
       unaligned rows and the destination's effective type well defined. */
    static void nop_predict_rows(unsigned char *out, uint64_t *a, uint64_t *b,
                                 uint64_t *c, size_t n, size_t w, size_t rows) {
        for (size_t row = 0; row < rows; ++row) {
            for (size_t col = 0; col < n; ++col) {
                switch (w) {
                    case 1: *out = (unsigned char)a[col]; break;
                    case 2: memcpy(out, &a[col], 2); break;
                    case 4: memcpy(out, &a[col], 4); break;
                    case 8: memcpy(out, &a[col], 8); break;
                }
                out += w;
                a[col] += b[col];
                b[col] += c[col];
            }
        }
    }
    """
    void nop_predict_rows(unsigned char*, uint64_t*, uint64_t*, uint64_t*,
                          size_t, size_t, size_t) noexcept


def predict_rows(list state, int width, Py_ssize_t rows):
    cdef uint64_t a[128]
    cdef uint64_t b[128]
    cdef uint64_t c[128]
    cdef Py_ssize_t i, cols = len(state)
    cdef bytes raw
    cdef unsigned char* ptr
    check_width(width)
    if not 1 <= cols <= 128 // width or not 1 <= rows <= ((1 << 20) + 256) // (cols * width):
        raise ValueError("Invalid predictor dimensions")
    for i in range(cols):
        a[i], b[i], c[i] = state[i]
    raw = PyBytes_FromStringAndSize(NULL, cols * width * rows)
    ptr = <unsigned char*>PyBytes_AS_STRING(raw)
    with nogil:
        nop_predict_rows(ptr, a, b, c, cols, width, rows)
    return raw
