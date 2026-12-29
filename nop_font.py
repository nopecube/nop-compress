# SPDX-License-Identifier: GPL-3.0-only
"""Reversible TrueType field separation for hinted glyf outlines.

All table bytes, original flag runs, instructions and padding are retained.
No hint code is executed. Each lane is decoded to its declared byte count.
"""

from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
import lzma
import struct
import sys
import zlib

_LIMIT = 64 << 20
_GROUPED = 1 << 31  # Stored in the glyph offset, outside its size range.
_GROUPED_MIN = 1 << 20
_PACKETS = 1 << 30
_OPCODE_ANS = 1 << 29
_TRIPLES = 1 << 28
_PACKET_MIN = 2 << 20
_PACKET_HEADER = struct.Struct("<5I")
_LANES = 14
_HEADER = struct.Struct("<II" + "II" * _LANES)
_TABLE = struct.Struct(">4sIII")
_U16 = struct.Struct(">H")
_I16 = struct.Struct(">h")
_FILTERS = [{"id": lzma.FILTER_LZMA2, "preset": 1, "dict_size": 4 << 20}]
_DEFLATE = 1 << 31
_BROTLI = 1 << 30
_BROTLI_XOR = 3 << 30
_SIZE_MASK = _BROTLI - 1
_FAST_LANE = 1 << 20
_HINT_VALUES_LANE = 11
_LONG_MATCH_LANES = (5, 6, 7, 12, 13)  # Flags, coordinates and hint word planes
# File prefetch can run several fonts at once. Share the workspace limit.
_DENSE_SLOTS = BoundedSemaphore(6)


def candidate(first, size):
    return 256 << 10 <= size <= _LIMIT and first.startswith(b"\x00\x01\x00\x00")


def _bounds(ok):
    if not ok:
        raise ValueError("Invalid TrueType frame layout")


def _layout(data):
    _bounds(len(data) >= 12 and data[:4] == b"\x00\x01\x00\x00")
    count = _U16.unpack_from(data, 4)[0]
    end = 12 + count * _TABLE.size
    _bounds(0 < count <= 4096 and end <= len(data))
    tables = {}
    for tag, _, start, length in _TABLE.iter_unpack(data[12:end]):
        _bounds(tag not in tables and end <= start <= len(data) - length)
        tables[tag] = start, length
    _bounds(all(tag in tables for tag in (b"glyf", b"head", b"maxp", b"loca")))
    head, hs = tables[b"head"]
    maxp, ms = tables[b"maxp"]
    g, gs = tables[b"glyf"]
    loc, ls = tables[b"loca"]
    _bounds(hs >= 54 and ms >= 6 and gs > 0)
    for tag, (start, length) in tables.items():
        if tag != b"glyf" and length:
            _bounds(start + length <= g or start >= g + gs)
    fmt = _I16.unpack_from(data, head + 50)[0]
    n = _U16.unpack_from(data, maxp + 4)[0] + 1
    _bounds(fmt in (0, 1) and n * (2 if fmt == 0 else 4) <= ls)
    index = struct.Struct(">H" if fmt == 0 else ">I")
    offsets = [p[0] * (2 if fmt == 0 else 1)
               for p in index.iter_unpack(data[loc:loc + n * index.size])]
    _bounds(offsets[0] == 0 and offsets[-1] <= gs)
    _bounds(all(a <= b for a, b in zip(offsets, offsets[1:])))
    return g, gs, offsets


def _flag_run(data, pos, end, points):
    x = y = seen = 0
    while seen < points:
        _bounds(pos < end)
        flag = data[pos]
        pos += 1
        count = 1
        if flag & 8:
            _bounds(pos < end)
            count += data[pos]
            pos += 1
        seen += count
        x += count * (1 if flag & 2 else 0 if flag & 16 else 2)
        y += count * (1 if flag & 4 else 0 if flag & 32 else 2)
    _bounds(seen == points)
    return pos, x, y


def _split_hints(data):
    lanes = [bytearray() for _ in range(5)]
    ops, counts, bytes_, high, low = lanes
    pos = 0
    while pos < len(data):
        op = data[pos]
        ops.append(op)
        pos += 1
        if op in (64, 65):
            _bounds(pos < len(data))
            n = data[pos]
            counts.append(n)
            pos += 1
        elif 176 <= op <= 191:
            n = 1 + (op & 7)
        else:
            continue
        words = op == 65 or 184 <= op <= 191
        end = pos + n * (2 if words else 1)
        _bounds(end <= len(data))
        if words:
            high.extend(data[pos:end:2])
            low.extend(data[pos + 1:end:2])
        else:
            bytes_.extend(data[pos:end])
        pos = end
    return lanes


def _join_hints(lanes):
    ops, counts, values, high, low = lanes
    i = j = k = 0
    _bounds(len(high) == len(low))
    out = bytearray()
    for op in ops:
        out.append(op)
        if op in (64, 65):
            _bounds(i < len(counts))
            n = counts[i]
            i += 1
            out.append(n)
        elif 176 <= op <= 191:
            n = 1 + (op & 7)
        else:
            continue
        if op == 65 or 184 <= op <= 191:
            _bounds(k + n <= len(high))
            part = bytearray(2 * n)
            part[::2], part[1::2] = high[k:k+n], low[k:k+n]
            out.extend(part)
            k += n
        else:
            _bounds(j + n <= len(values))
            out.extend(values[j:j+n])
            j += n
    _bounds((i, j, k) == (len(counts), len(values), len(high)))
    return out


try:
    from nop_numeric import font_flag_run as _flag_run, font_split_hints as _split_hints
    from nop_numeric import font_join_hints as _join_hints
except ImportError:
    pass

try:
    from nop_numeric import font_split_glyphs as _split_glyphs
except ImportError:
    _split_glyphs = None

try:
    from nop_numeric import font_restore_glyphs as _restore_glyphs
except ImportError:
    _restore_glyphs = None

try:
    from nop_numeric import font_xor_delta as _font_xor_delta
    from nop_numeric import font_xor_delta_is_beneficial as _font_xor_delta_is_beneficial
except ImportError:
    _font_xor_delta = None
    _font_xor_delta_is_beneficial = None


def _transpose(data, width):
    return b"".join(data[i::width] for i in range(width))


def _untranspose(data, width):
    _bounds(len(data) % width == 0)
    rows = len(data) // width
    out = bytearray(len(data))
    for i in range(width):
        out[i::width] = data[i*rows:(i+1)*rows]
    return out


def _split(data, *, balanced=False):
    g, gs, offsets = _layout(data)
    if balanced and sys.platform == "darwin" and len(data) <= 32 << 20:
        from nop_repack import _native
        splitter = getattr(_native, "split_font", None)
        if splitter is not None:
            lanes = splitter(bytes(data), g, gs)
            if lanes is not None:
                return g, gs, lanes
    outer = data[:g] + data[g+gs:]
    if _split_glyphs is not None:
        heads, ends, lengths, other, flags, xs, ys, pad, hints = _split_glyphs(
            data, g, gs, offsets)
        if len(hints) < len(data) // 16:
            return None
        return g, gs, [outer, _transpose(heads, 10), _transpose(ends, 2),
                       lengths, other, flags, xs, ys, pad, *_split_hints(hints)]
    heads, ends, lengths, other, flags, xs, ys, pad, hints = [bytearray() for _ in range(9)]
    for left, right in zip(offsets, offsets[1:]):
        if left == right:
            continue
        a, b = g + left, g + right
        _bounds(b-a >= 10)
        heads.extend(data[a:a+10])
        nc = _I16.unpack_from(data, a)[0]
        if nc <= 0:
            other.extend(data[a+10:b])
            continue
        p = a + 10 + 2 * nc
        _bounds(p + 2 <= b)
        ends.extend(data[a+10:p])
        points = _U16.unpack_from(data, p-2)[0] + 1
        size = _U16.unpack_from(data, p)[0]
        lengths.extend(data[p:p+2])
        start = p + 2 + size
        _bounds(start <= b)
        hints.extend(data[p+2:start])
        end, x, y = _flag_run(data, start, b, points)
        _bounds(end + x + y <= b)
        flags.extend(data[start:end])
        xs.extend(data[end:end+x])
        ys.extend(data[end+x:end+x+y])
        pad.extend(data[end+x+y:b])
    if len(hints) < len(data) // 16:
        return None
    pad.extend(data[g+offsets[-1]:g+gs])
    return g, gs, [outer, _transpose(heads, 10), _transpose(ends, 2), lengths, other,
                   flags, xs, ys, pad, *_split_hints(hints)]


def _brotli(native, data, long_matches):
    # Older optional modules have a one-argument encoder.
    if long_matches and hasattr(native, "decode_font"):
        return native.encode_lane(data, True)
    return native.encode_lane(data)


def _compress(lane, balanced, long_matches=False):
    if balanced and len(lane) >= (_FAST_LANE // 2 if long_matches else _FAST_LANE):
        from nop_repack import _native
        if _native is not None:
            encoded = _brotli(_native, bytes(lane), long_matches)
            if encoded is not None:
                return _BROTLI, encoded
        if len(lane) >= _FAST_LANE:
            return _DEFLATE, zlib.compress(lane, 3)
    if lane:
        return 0, lzma.compress(lane, format=lzma.FORMAT_RAW, filters=_FILTERS)
    return 0, b""


def _compress_hint_values(lane):
    """Apply the reversible hint transform when its byte entropy is lower."""
    from nop_repack import _native
    original = bytes(lane)
    if _font_xor_delta_is_beneficial(original):
        # The delta removes most of the benefit of an extended match search.
        transformed_wire = _native.encode_lane(_font_xor_delta(original))
        if transformed_wire is not None:
            return _BROTLI_XOR, transformed_wire
    return _compress(lane, True)


def _dense_lane(lane):
    """Search a full lane using the existing 4 MiB raw LZMA2 representation."""
    if len(lane) >= 64 << 10:
        from nop_streamcodec import _fl2
        # Lanes are already scheduled in parallel. Use one encoder per job.
        # Only the frame's implicit dictionary is available to old readers.
        with _DENSE_SLOTS:
            encoded = _fl2(bytes(lane), 1, 6, _FILTERS[0]["dict_size"])
        if encoded is not None and len(encoded) - 1 < len(lane):
            return 0, encoded[1:]
    return _compress(lane, False)


def encode(data, mode, workers):
    if not candidate(data[:4], len(data)):
        return None
    try:
        parts = _split(data, balanced=mode == "balanced")
    except ValueError:
        return None
    if parts is None:
        return None
    g, gs, lanes = parts
    def compress(index, lane):
        if mode == "max":
            return _dense_lane(lane)
        if mode == "balanced" and index in (1, 10) and 64 << 10 <= len(lane) < _FAST_LANE:
            # Transposed glyph headers and PUSH counts have short, local matches.
            from nop_repack import _native
            if _native is not None:
                stored = _native.encode_lane(bytes(lane))
                if stored is not None:
                    return _BROTLI, stored
        if (mode == "balanced" and index == _HINT_VALUES_LANE and
                len(lane) >= _FAST_LANE and _font_xor_delta is not None and
                _font_xor_delta_is_beneficial is not None):
            from nop_repack import _native
            if _native is not None:
                return _compress_hint_values(lane)
        return _compress(lane, mode == "balanced", index in _LONG_MATCH_LANES)
    if workers > 1:
        # Start the longest lanes first. The wire order is independent
        # of completion order and stays identical with one or many workers.
        with ThreadPoolExecutor(max_workers=min(6, workers)) as pool:
            order = sorted(range(len(lanes)), key=lambda i: len(lanes[i]), reverse=True)
            jobs = {i: pool.submit(compress, i, lanes[i]) for i in order}
            packed = [jobs[i].result() for i in range(len(lanes))]
    else:
        packed = [compress(i, lane) for i, lane in enumerate(lanes)]
    sizes = []
    for raw, (method, compressed) in zip(lanes, packed):
        sizes.extend((len(raw), method | len(compressed)))
    frame = b"".join([_HEADER.pack(g, gs, *sizes), *(data for _, data in packed)])
    return frame if len(frame) < len(data) else None


def _decode_opcodes(data, size, triples=False):
    """Decode four interleaved rANS states, never executing glyph code."""
    _bounds(len(data) >= 2)
    count = int.from_bytes(data[:2], "little")
    _bounds(count <= 256 and len(data) >= 2 + 2 * count)
    extra = {}
    p = 2
    for index in range(count):
        key = (data[p] << 8) | data[p + 1]
        _bounds(key not in extra)
        extra[key] = 256 + index
        p += 2
    models = []
    for _ in range(256 + count):
        _bounds(p + 2 <= len(data))
        n = int.from_bytes(data[p:p+2], "little")
        p += 2
        _bounds(n <= 256 and p + 3 * n <= len(data))
        table = []
        last = -1
        for _ in range(n):
            c, freq = struct.unpack_from("<BH", data, p)
            p += 3
            _bounds(c > last and 0 < freq <= 1024 - len(table))
            table.extend([(c, freq, len(table))] * freq)
            last = c
        _bounds(not n or len(table) == 1024)
        models.append(table)
    _bounds(p + 16 <= len(data) and (len(data) - p) % 2 == 0)
    states = list(struct.unpack_from("<4I", data, p))
    _bounds(min(states) >= 65536)
    p += 16
    keys = [0] * 4
    result = bytearray(size)
    starts = [j * (size // 4) + min(j, size % 4) for j in range(4)]
    for i in range(size):
        j = i & 3
        history, x = keys[j], states[j]
        # A third history byte changes only the high byte of the model key.
        key = ((history + ((history >> 8) & 0xff00) * 197) & 65535
               if triples else history & 65535)
        table = models[extra.get(key, key & 255)]
        _bounds(table)
        c, freq, start = table[x & 1023]
        result[starts[j] + i // 4] = c
        keys[j] = ((history << 8) | c) & 0xffffff
        x = (x >> 10) * freq + (x & 1023) - start
        if x < 65536:
            _bounds(p + 2 <= len(data))
            x = (x << 16) | data[p] | (data[p + 1] << 8)
            p += 2
        states[j] = x
    _bounds(p == len(data) and states == [65536] * 4)
    return result


def _decode_lane(args):
    raw_size, method, payload = args
    if method in (_OPCODE_ANS, _TRIPLES):
        return _decode_opcodes(payload, raw_size, method == _TRIPLES)
    if not raw_size:
        return b""
    if method == _BROTLI:
        from nop_repack import _native
        if _native is None:
            raise ValueError("Brotli font decoder is unavailable")
        return _native.decode_lane(bytes(payload), raw_size)
    if method == _BROTLI_XOR:
        from nop_repack import _native
        if _native is None:
            raise ValueError("Brotli font decoder is unavailable")
        transformed = _native.decode_lane(bytes(payload), raw_size)
        if _font_xor_delta is not None:
            return _font_xor_delta(transformed, True)
        # Older pure-Python deployments can still read frames that use this
        # transform; the transform itself is byte-for-byte reversible.
        out = bytearray(raw_size)
        previous = 0
        for i, value in enumerate(transformed):
            previous ^= value
            out[i] = previous
        return out
    decoder = (zlib.decompressobj() if method == _DEFLATE else
               lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=_FILTERS))
    try:
        raw = decoder.decompress(payload, max_length=raw_size + 1)
    except (lzma.LZMAError, zlib.error) as exc:
        raise ValueError("Invalid compressed TrueType lane") from exc
    _bounds(len(raw) == raw_size and decoder.eof and not decoder.unused_data)
    return raw


def _restore_columns(data, width):
    """Undo byte deltas within each column, preserving a partial last row."""
    count = len(data) // width
    out = bytearray(len(data))
    for j in range(width):
        prev = 0
        for i in range(count):
            prev = (prev + data[j * count + i]) & 255
            out[i * width + j] = prev
    out[count * width:] = data[count * width:]
    return out


def _restore_coordinates(data, flags, axis):
    """Merge coordinate magnitudes and reversed high bytes using flag runs."""
    out = bytearray(len(data))
    pos = front = i = 0
    back = len(data)
    short, same = 2 << axis, 16 << axis
    while i < len(flags):
        f = flags[i]
        i += 1
        count = 1
        if f & 8:
            _bounds(i < len(flags))
            count += flags[i]
            i += 1
        if f & short:
            _bounds(count <= back - front)
            out[pos:pos+count] = data[front:front+count]
            front += count
            pos += count
        elif not f & same:
            _bounds(2 * count <= back - front)
            for _ in range(count):
                back -= 1
                out[pos] = data[back]
                out[pos + 1] = data[front]
                front += 1
                pos += 2
    _bounds(front == back)
    return out


def decode(payload, size):
    _bounds(0 < size <= _LIMIT and _HEADER.size <= len(payload) <= size)
    if sys.platform == "darwin" and size <= 32 << 20:
        from nop_repack import _native
        decoder = getattr(_native, "decode_font", None)
        if decoder is not None:
            result = decoder(bytes(payload), size)
            if result is not None:
                return result
    g, gs, *lengths = _HEADER.unpack_from(payload)
    grouped = bool(g & _GROUPED)
    packets = bool(g & _PACKETS)
    opcode_ans = bool(g & _OPCODE_ANS)
    triples = bool(g & _TRIPLES)
    if triples:
        _bounds(opcode_ans)
        g &= ~_TRIPLES
    if opcode_ans:
        _bounds(packets)
        g &= ~_OPCODE_ANS
    if packets:
        _bounds(grouped)
        g &= ~_PACKETS
    if grouped:
        g &= ~_GROUPED
        _bounds(size >= _GROUPED_MIN and lengths[6] % 2 == 0)
    _bounds(0 < gs <= size and g <= size - gs and lengths[0] == size - gs)
    _bounds(sum(lengths[::2]) == size and
            sum(n & _SIZE_MASK for n in lengths[1::2]) == len(payload)-_HEADER.size)
    p = _HEADER.size
    fields = []
    packet_starts = []
    view = memoryview(payload)
    for lane, (raw_size, field) in enumerate(zip(lengths[::2], lengths[1::2])):
        stored = field & _SIZE_MASK
        method = field & ~_SIZE_MASK
        _bounds(method in (0, _DEFLATE, _BROTLI, _BROTLI_XOR))
        _bounds((raw_size > 0 and stored > 0) or (not raw_size and not field))
        if packets and lane in (9, _HINT_VALUES_LANE):
            _bounds(raw_size >= _PACKET_MIN and stored > _PACKET_HEADER.size)
            if lane == 9 and opcode_ans:
                _bounds(method == 0)
                method = _TRIPLES if triples else _OPCODE_ANS
            else:
                _bounds(method == _BROTLI or (lane == _HINT_VALUES_LANE and method == _BROTLI_XOR))
            packet_sizes = _PACKET_HEADER.unpack_from(view, p)
            start = p + _PACKET_HEADER.size
            packet_starts.append(len(fields))
            # Each piece is a standalone stream with its own XOR predictor.
            for j, n in enumerate((*packet_sizes, p + stored - start - sum(packet_sizes))):
                _bounds(0 < n <= p + stored - start)
                size_j = raw_size * (j + 1) // 6 - raw_size * j // 6
                fields.append((size_j, method, view[start:start+n]))
                start += n
        else:
            if triples and lane == 12 and raw_size and method == 0:
                _bounds(raw_size >= 256 << 10)
                method = _TRIPLES
            fields.append((raw_size, method, view[p:p+stored]))
        p += stored
    if size >= 4 << 20:
        with ThreadPoolExecutor(max_workers=4) as pool:
            lanes = list(pool.map(_decode_lane, fields))
    else:
        lanes = list(map(_decode_lane, fields))
    for start in reversed(packet_starts):
        lanes[start:start+6] = [b"".join(lanes[start:start+6])]
    if grouped:
        lanes[0] = _restore_columns(lanes[0], 4)
        lanes[2] = _restore_columns(lanes[2], 1)
        lanes[3] = _restore_columns(lanes[3], 2)
        for axis in (0, 1):
            lanes[6 + axis] = _restore_coordinates(lanes[6 + axis], lanes[5], axis)
    out = bytearray(size)
    outer = lanes[0]
    out[:g], out[g+gs:] = outer[:g], outer[g:]
    start, length, offsets = _layout(out)
    _bounds((start, length) == (g, gs))
    if _restore_glyphs is not None:
        _restore_glyphs(out, g, gs, offsets, *lanes[1:9], _join_hints(lanes[9:]))
        return bytes(out)
    lanes[1], lanes[2] = _untranspose(lanes[1], 10), _untranspose(lanes[2], 2)
    lanes[9:] = [_join_hints(lanes[9:])]
    pos = [0] * len(lanes)
    def take(i, n):
        start = pos[i]
        _bounds(0 <= n <= len(lanes[i]) - start)
        pos[i] += n
        return lanes[i][start:start+n]
    for left, right in zip(offsets, offsets[1:]):
        if left == right:
            continue
        a, b = g + left, g + right
        _bounds(b-a >= 10)
        head = take(1, 10)
        out[a:a+10] = head
        nc = _I16.unpack_from(head)[0]
        if nc <= 0:
            out[a+10:b] = take(4, b-a-10)
            continue
        p = a + 10 + nc * 2
        _bounds(p + 2 <= b)
        ends, count = take(2, nc*2), take(3, 2)
        out[a+10:p], out[p:p+2] = ends, count
        n = _U16.unpack_from(count)[0]
        _bounds(p+2+n <= b)
        out[p+2:p+2+n] = take(9, n)
        p += 2 + n
        cursor = pos[5]
        end, x, y = _flag_run(lanes[5], cursor, len(lanes[5]), _U16.unpack_from(ends, len(ends)-2)[0]+1)
        count = end-cursor
        _bounds(count+x+y <= b-p)
        out[p:p+count] = take(5, count)
        p += count
        out[p:p+x], out[p+x:p+x+y] = take(6, x), take(7, y)
        p += x + y
        out[p:b] = take(8, b-p)
    out[g+offsets[-1]:g+gs] = take(8, gs-offsets[-1])
    _bounds(all(pos[i] == len(lanes[i]) for i in range(1, len(lanes))))
    return bytes(out)
