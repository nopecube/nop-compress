# SPDX-License-Identifier: GPL-3.0-only
"""Lossless NOP v1 block codecs. A block is at most one MiB.

Numeric blocks use little-endian integer words. Two leading bytes identify the
word width and number of interleaved lanes. Each lane starts with a tag:
0..2 = exact polynomial of that degree; 3..4 = packed differences of order
1..2. Seeds are fixed-width words (value, first difference, second difference,
as required). Packed differences use groups of up to 64: a zigzag ULEB128
minimum, a one-byte bit width, then unsigned offsets packed low bits first.
Trailing bytes that do not make a complete word are copied after all lanes.

A table block is a zlib stream. Its inflated header is <BBIII (little endian):
separator byte, column count, row count, prefix length and suffix length.
The literal prefix and suffix precede the columns. Each column begins with
<BI (tag and payload length). Tag 0 joins the field bytes with LF. Tags 1 and
2 begin with <Bq (word width and signed base) followed by one numeric lane.
Render each word plus the base as a canonical ASCII decimal integer; tag 2
appends CR to each field. Rejoin columns with the separator and rows with LF.

The residual-plane block (kind 8) is one bzip2 stream inflating to raw_size+2.
The first two bytes are word width and lane count. For each lane store the
first little-endian word followed by zigzag first differences modulo the word
width, transposed into byte planes from least to most significant. Each plane
contains exactly one byte per difference. Copy any incomplete final word.
"""

from __future__ import annotations

from array import array
import bz2
from nop_lex import encode_lex, decode_lex
from functools import lru_cache
from itertools import accumulate, pairwise, repeat
import lzma
import re
import struct
import sys
import zlib
from nop_records import decode_records, encode_records
from nop_projection import expand_embedded, fold_embedded

# A native build must also contain the native numeric kernels. Keep the
# standard-library implementation usable without build dependencies.
if __file__.lower().endswith((".pyd", ".so")):
    import nop_numeric as _native
else:
    _native = None


MAX_BLOCK = 1 << 20
RAW, DEFLATE, BZIP2, XZ, NUMERIC, NUMERIC_DEFLATE, PERIOD, TABLE, PLANES = range(9)
RECORDS = 9
EMBEDDED = 10
LEX = 11
JPEG_ESCAPES = 17
_EMBEDDED_HEADER = struct.Struct("<BI")
# Keep the original tie order even if two workers finish in a different order.
_RANK = {kind: i for i, kind in enumerate(
    (RAW, PERIOD, DEFLATE, NUMERIC, NUMERIC_DEFLATE, PLANES, TABLE, BZIP2, XZ, RECORDS, EMBEDDED, LEX,
     JPEG_ESCAPES))}
_TYPE = {1: "B", 2: "H", 4: "I", 8: "Q"}
_CHANNELS = (1, 2, 3, 4, 8)
_GROUP = 64
_TABLE_HEADER = struct.Struct("<BBIII")
_COLUMN_HEADER = struct.Struct("<BI")
_SEPARATORS = (b"\t", b",", b"|", b";", b" ")
_MAX_CELLS = 65536


def _words(data, width):
    values = array(_TYPE[width])
    values.frombytes(data)
    if sys.byteorder != "little":
        values.byteswap()
    return values


def _little_endian_bytes(values):
    if sys.byteorder != "little":
        values = values[:]
        values.byteswap()
    return values.tobytes()


def _packed_differences(raw, width, lag=1, *, zigzag=False):
    """Subtract equally spaced words modulo their width, in one native operation."""
    offset = width * lag
    length = len(raw) - offset
    if length <= 0:
        return b""
    if _native is not None:
        return _native.differences(raw, width, lag, zigzag)
    values = memoryview(raw)
    current = int.from_bytes(values[offset:], "little")
    previous = int.from_bytes(values[:-offset], "little")
    sign_shift = width * 8 - 1
    high = int.from_bytes((bytes(width - 1) + b"\x80") * (length // width), "little")
    low = high - (high >> sign_shift)
    # Set a guard bit in every minuend and clear it in every subtrahend.
    # This isolates borrows. Restore each modular difference's true top bit.
    delta = ((current | high) - (previous & low)) ^ ((current ^ previous ^ high) & high)
    if zigzag:
        signs = (delta & high) >> sign_shift
        delta = ((delta & low) << 1) ^ ((signs << (sign_shift + 1)) - signs)
    return delta.to_bytes(length, "little")


def _differences(values, width, order):
    sign = 1 << (8 * width - 1)
    mask = 2 * sign - 1
    first = (((b - a + sign) & mask) - sign for a, b in pairwise(values))
    if order == 1:
        return first
    return (((b - a + sign) & mask) - sign for a, b in pairwise(first))


def _signed_words(data, width):
    words = array(_TYPE[width].lower())
    words.frombytes(data)
    if sys.byteorder != "little":
        words.byteswap()
    return words


def _zigzag(value):
    return 2 * value if value >= 0 else -2 * value - 1


def _varint(value):
    result = bytearray()
    while value >= 128:
        result.append((value & 127) | 128)
        value >>= 7
    result.append(value)
    return result


def _read_minimum(payload, pos, width):
    value = 0
    for shift in range(0, 8 * width, 7):
        if pos >= len(payload):
            raise ValueError("truncated group minimum")
        digit = payload[pos]
        pos += 1
        value |= (digit & 127) << shift
        if digit < 128:
            if value.bit_length() > 8 * width or (shift and not digit):
                raise ValueError("invalid group minimum")
            return (value >> 1) ^ -(value & 1), pos
    raise ValueError("invalid group minimum")


def _sample_plan(data):
    """Estimate model cost on two aligned interior windows; never trust a fit."""
    if len(data) < 64:
        return None
    best_score = 0.83 * len(data) * 8
    best_plan = None
    for width in _TYPE:
        n = len(data) // width
        count = min(n, 240)
        # 24 is the common multiple of all candidate lane counts.
        starts = {((n - count) * part // 4) // 24 * 24 for part in (1, 3)}
        windows = [data[s * width:(s + count) * width] for s in sorted(starts)]
        for channels in _CHANNELS:
            if count // channels < 12:
                continue
            residuals = []
            for window in windows:
                first = _packed_differences(window, width, channels)
                second = _packed_differences(first, width, channels)
                residuals.append((_signed_words(first, width), _signed_words(second, width)))
            score = 16
            orders = []
            for lane in range(channels):
                choices = []
                for order in (1, 2):
                    total_bits = 0
                    total_count = 0
                    ranges = set()
                    for window_residuals in residuals:
                        series = window_residuals[order - 1][lane::channels]
                        low, high = min(series), max(series)
                        ranges.add((low, high))
                        total_bits += (high - low).bit_length() * len(series)
                        total_count += len(series)
                    if len(ranges) == 1 and low == high:
                        cost = 8 + 8 * width * (order + 1)
                    else:
                        # Minimum + bit width for each 64-sample group.
                        cost = (total_bits / total_count + 0.30) * (n / channels)
                        cost += 8 + 8 * width * order
                    choices.append(cost)
                choice = 0 if choices[0] <= choices[1] else 1
                orders.append(choice + 1)
                score += choices[choice]
                if score >= best_score:
                    break
            else:
                best_score = score
                best_plan = width, channels, orders
    return best_plan


@lru_cache(maxsize=4)
def _polynomial_basis(width):
    stride = width + 2
    ones = int.from_bytes((b"\1" + bytes(stride - 1)) * 256, "little")
    indices = int.from_bytes(b"".join(i.to_bytes(stride, "little")
                                      for i in range(256)), "little")
    triangles = int.from_bytes(b"".join((i * (i - 1) // 2).to_bytes(stride, "little")
                                        for i in range(256)), "little")
    return ones, indices, triangles


def _polynomial_bytes(first, slope, curve, n, width):
    """Evaluate 256 modular polynomial samples per native integer operation."""
    # Sample i is first + i*slope + C(i,2)*curve. For i < 256 the
    # multipliers sum to < 2**16, so two guard bytes isolate every word.
    # After 2*modulus samples the value AND slope repeat, even for odd curves.
    mask = (1 << (8 * width)) - 1
    count = min(n, 2 * (mask + 1))
    if _native is not None:
        raw = _native.polynomial(first, slope, curve, count, width)
        if count < n:
            repeats, tail = divmod(n, count)
            return raw * repeats + raw[:tail * width]
        return raw
    stride = width + 2
    ones, indices, triangles = _polynomial_basis(width)
    linear = slope * indices
    quadratic = curve * triangles
    curve_step = 256 * curve
    advance = (256 * 255 // 2) * curve
    padded = bytearray()
    for _ in range(0, count, 256):
        group = first * ones + linear + quadratic
        padded.extend(group.to_bytes(stride * 256, "little"))
        first = (first + 256 * slope + advance) & mask
        if curve:
            slope = (slope + curve_step) & mask
            linear = slope * indices
    del padded[count * stride:]
    raw = bytearray(count * width)
    for i in range(width):
        raw[i::width] = padded[i::stride]
    if count < n:
        repeats, tail = divmod(n, count)
        return raw * repeats + raw[:tail * width]
    return raw


def _polynomial(values, width):
    """Return shortest verified exact degree and its seeds, if one exists."""
    mask = (1 << (width * 8)) - 1
    first = values[0]
    slope = (values[1] - first) & mask
    curve = (values[2] - values[1] - slope) & mask
    expected = first
    step = slope
    for actual in values[:16]:
        if actual != expected:
            return None
        expected = (expected + step) & mask
        step = (step + curve) & mask
    if len(values) > 16:
        last = len(values) - 1
        if values[last] != (first + last * slope + last * (last - 1) // 2 * curve) & mask:
            return None
        raw = _little_endian_bytes(values)
        if slope or curve:
            model = _polynomial_bytes(first, slope, curve, len(values), width)
        else:
            model = first.to_bytes(width, "little") * len(values)
        if raw != model:
            return None
    if curve:
        return (first, slope, curve)
    if slope:
        return (first, slope)
    return (first,)


def _pack_lane(values, width, order):
    exact = _polynomial(values, width)
    if exact is not None:
        result = bytearray([len(exact) - 1])
        for word in exact:
            result.extend(word.to_bytes(width, "little"))
        return result

    result = bytearray([order + 2])
    result.extend(values[0].to_bytes(width, "little"))
    if order == 2:
        slope = (values[1] - values[0]) % (1 << (width * 8))
        result.extend(slope.to_bytes(width, "little"))
    raw = _packed_differences(_little_endian_bytes(values), width)
    if order == 2:
        raw = _packed_differences(raw, width)
    differences = _signed_words(raw, width)
    for start in range(0, len(differences), _GROUP):
        group = differences[start:start + _GROUP]
        low = min(group)
        bits = (max(group) - low).bit_length()
        result.extend(_varint(_zigzag(low)))
        result.append(bits)
        if bits:
            packed = 0
            for value in reversed(group):
                packed = (packed << bits) | (value - low)
            result.extend(packed.to_bytes((len(group) * bits + 7) // 8, "little"))
    return result


def _pack_numeric(data, plan, ceiling=MAX_BLOCK):
    width, channels, orders = plan
    end = len(data) // width * width
    values = _words(memoryview(data)[:end], width)
    packed = bytearray([width, channels])
    # With a cheap reuse option, prove *both* numeric forms lose before
    # packing the remaining lanes. Respect the original threshold for
    # trying planes, even if it exceeds the reuse ceiling.
    limit = max(64, len(data) // 64, ceiling)
    for lane, order in enumerate(orders):
        packed.extend(_pack_lane(values if channels == 1 else values[lane::channels], width, order))
        if (lane == 0 and channels > 1 and ceiling < MAX_BLOCK
                and len(packed) > max(limit, 16384)):
            emitted = zlib.compressobj(9).compress(packed)
            if len(emitted) > limit:
                return None
    packed.extend(data[end:])
    return bytes(packed)


def _unpack_lane(payload, pos, n, width):
    if pos >= len(payload):
        raise ValueError("missing numeric lane")
    tag = payload[pos]
    pos += 1
    if tag > 4:
        raise ValueError("invalid numeric lane tag")
    seed_count = tag + 1 if tag <= 2 else tag - 2
    if seed_count > n or pos + seed_count * width > len(payload):
        raise ValueError("invalid numeric lane seeds")
    seeds = []
    for _ in range(seed_count):
        seeds.append(int.from_bytes(payload[pos:pos + width], "little"))
        pos += width
    mask = (1 << (width * 8)) - 1
    if tag <= 2:
        if tag == 0:
            return array(_TYPE[width], seeds) * n, pos
        if n >= 128:
            raw = _polynomial_bytes(seeds[0], seeds[1], seeds[2] if tag == 2 else 0, n, width)
            return _words(raw, width), pos
        if tag == 1:
            sequence = accumulate(repeat(seeds[1], n - 1), initial=seeds[0])
        else:
            steps = (seeds[1] + i * seeds[2] for i in range(n - 1))
            sequence = accumulate(steps, initial=seeds[0])
        return array(_TYPE[width], (v & mask for v in sequence)), pos

    if _native is not None:
        raw, pos = _native.residuals(payload, pos, n, width, seeds, _read_minimum)
        return _words(raw, width), pos
    result = array(_TYPE[width], [seeds[0]])
    current = seeds[0]
    slope = 0
    if tag == 4:
        slope = seeds[1]
        current = (current + slope) & mask
        result.append(current)
    sign = (mask + 1) // 2
    while len(result) < n:
        count = min(_GROUP, n - len(result))
        low, pos = _read_minimum(payload, pos, width)
        if pos >= len(payload):
            raise ValueError("missing numeric bit width")
        bits = payload[pos]
        pos += 1
        length = (count * bits + 7) // 8
        if bits > width * 8 or pos + length > len(payload):
            raise ValueError("invalid numeric bit packing")
        packed = int.from_bytes(payload[pos:pos + length], "little")
        pos += length
        field_mask = (1 << bits) - 1
        for _ in range(count):
            delta = low + (packed & field_mask)
            if delta >= sign:
                raise ValueError("numeric residual outside signed word range")
            packed >>= bits
            slope = (slope + delta) & mask if tag == 4 else delta
            current = (current + slope) & mask
            result.append(current)
        if packed:
            raise ValueError("nonzero numeric padding")
    return result, pos


def _unpack_numeric(payload, raw_size):
    if len(payload) < 2:
        raise ValueError("missing numeric header")
    width, channels = payload[:2]
    if width not in _TYPE or channels not in _CHANNELS:
        raise ValueError("invalid numeric layout")
    count, tail = divmod(raw_size, width)
    if count < channels:
        raise ValueError("numeric layout has empty lanes")
    pos = 2
    if channels == 1:
        values, pos = _unpack_lane(payload, pos, count, width)
    else:
        values = array(_TYPE[width], [0]) * count
        for lane in range(channels):
            lane_count = (count - lane + channels - 1) // channels
            values[lane::channels], pos = _unpack_lane(payload, pos, lane_count, width)
    if pos + tail != len(payload):
        raise ValueError("incorrect numeric payload length")
    return _little_endian_bytes(values) + payload[pos:]


def _pack_planes(data, width, channels, ceiling=MAX_BLOCK):
    end = len(data) // width * width
    values = _words(memoryview(data)[:end], width)
    body = bytearray([width, channels])
    for lane in range(channels):
        raw = _little_endian_bytes(values[lane::channels])
        body.extend(raw[:width])
        words = _packed_differences(raw, width, zigzag=True)
        for byte_position in range(width):
            body.extend(words[byte_position::width])
    body.extend(data[end:])
    return _bounded_bzip(body, ceiling) if _possible_bzip(body, ceiling) else None


def _bounded_bzip(data, ceiling):
    """Match bz2.compress unless the stream has already exceeded its budget."""
    compressor = bz2.BZ2Compressor()
    output = bytearray()
    view = memoryview(data)
    for pos in range(0, len(view), 32768):
        output.extend(compressor.compress(view[pos:pos + 32768]))
        if len(output) > ceiling:
            return None
    output.extend(compressor.flush())
    if len(output) > ceiling:
        return None
    return bytes(output)


def _bunzip(payload, limit):
    stream = bz2.BZ2Decompressor()
    data = stream.decompress(payload, max_length=limit + 1)
    if len(data) > limit or not stream.eof or stream.unused_data:
        raise ValueError("invalid or oversized bzip2 stream")
    return data


def _unpack_planes(payload, raw_size):
    body = _bunzip(payload, raw_size + 2)
    if len(body) != raw_size + 2:
        raise ValueError("incorrect residual-plane size")
    width, channels = body[:2]
    if width not in _TYPE or channels not in _CHANNELS or raw_size // width < channels:
        raise ValueError("invalid residual-plane layout")
    count = raw_size // width
    mask = (1 << (width * 8)) - 1
    pos = 2
    values = array(_TYPE[width], [0]) * count
    for lane in range(channels):
        n = (count - 1 - lane) // channels
        first = int.from_bytes(body[pos:pos + width], "little")
        pos += width
        words = bytearray(n * width)
        for byte_position in range(width):
            words[byte_position::width] = body[pos:pos + n]
            pos += n
        if _native is not None:
            values[lane::channels] = _words(_native.unfold(words, width, first), width)
            continue
        folded = _words(words, width)
        deltas = ((v >> 1) ^ -(v & 1) for v in folded)
        series = accumulate(deltas, initial=first)
        values[lane::channels] = array(_TYPE[width], (v & mask for v in series))
    return _little_endian_bytes(values) + body[pos:]


def _inflate(payload, limit):
    stream = zlib.decompressobj()
    data = stream.decompress(payload, limit + 1)
    if len(data) > limit or not stream.eof or stream.unused_data:
        raise ValueError("invalid or oversized DEFLATE stream")
    return data


def _period(data):
    if len(data) < 4:
        return None
    size = min(64, len(data) // 2)
    # A single native substring search and equality check bound the work when
    # a repeating prefix gives way to unrelated data.
    period = data.find(data[:size], 1, len(data) // 2 + size)
    if period > 0 and memoryview(data)[period:] == memoryview(data)[:-period]:
        return data[:period]
    return None


def _canonical_int(field):
    if not 1 <= len(field) <= 20:
        raise ValueError
    number = int(field)
    if str(number).encode("ascii") != field or not -(1 << 63) <= number < 1 << 63:
        raise ValueError
    return number


def _pack_column(fields):
    literal = b"\n".join(fields)
    tag = 1
    if fields[0].endswith(b"\r") and all(f.endswith(b"\r") for f in fields):
        fields = [f[:-1] for f in fields]
        tag = 2
    try:
        for index in (0, len(fields) // 2, -1):
            _canonical_int(fields[index])
        numbers = [_canonical_int(field) for field in fields]
    except ValueError:
        return 0, literal
    low = min(numbers)
    span = max(numbers) - low
    width = next(w for w in _TYPE if span.bit_length() <= 8 * w)
    values = array(_TYPE[width], (n - low for n in numbers))
    sample = values[:128]
    estimates = []
    for order in (1, 2):
        deltas = list(_differences(sample, width, order))
        estimates.append((max(deltas) - min(deltas)).bit_length())
    order = 1 if estimates[0] <= estimates[1] else 2
    numeric = struct.pack("<Bq", width, low) + _pack_lane(values, width, order)
    return (tag, numeric) if len(numeric) < len(literal) else (0, literal)


def _pack_table(data, level):
    # The first and last fragments may begin/end halfway through a record
    # because the enclosing archive chooses block boundaries independently.
    if len(data) < 128 or b"\0" in data[:4096]:
        return None
    first = data.find(b"\n")
    last = data.rfind(b"\n")
    if first < 0 or first >= last:
        return None
    middle = data[first + 1:last]
    rows = middle.count(b"\n") + 1
    if rows < 8 or rows * 2 > _MAX_CELLS:
        return None
    sample = middle[:4096].split(b"\n")[:7]
    if len(sample) < 5:
        return None
    for delimiter in _SEPARATORS:
        cols = sample[0].count(delimiter) + 1
        if not (2 <= cols <= 32 and cols * rows <= _MAX_CELLS):
            continue
        if all(line.count(delimiter) == cols - 1 for line in sample[1:-1]):
            break
    else:
        return None
    columns = [[] for _ in range(cols)]
    for row in middle.split(b"\n"):
        fields = row.split(delimiter, cols)
        if len(fields) != cols:
            return None
        for column, field in zip(columns, fields):
            column.append(field)
    prefix = data[:first + 1]
    suffix = data[last:]
    body = bytearray(_TABLE_HEADER.pack(delimiter[0], cols, rows, len(prefix), len(suffix)))
    body.extend(prefix)
    body.extend(suffix)
    for column in columns:
        kind, encoded = _pack_column(column)
        body.extend(_COLUMN_HEADER.pack(kind, len(encoded)))
        body.extend(encoded)
    return zlib.compress(body, level)


def _unpack_table(payload, raw_size):
    body = _inflate(payload, raw_size + _TABLE_HEADER.size + 32 * _COLUMN_HEADER.size)
    if len(body) < _TABLE_HEADER.size:
        raise ValueError("missing table header")
    sep, cols, rows, pre_size, post_size = _TABLE_HEADER.unpack_from(body)
    delimiter = bytes([sep])
    # Every row contains cols-1 delimiters, with a newline between rows.
    # Reserve those bytes up front and debit each field before retaining it.
    field_budget = raw_size - pre_size - post_size - (rows * cols - 1)
    if (delimiter not in _SEPARATORS or not 2 <= cols <= 32 or rows < 8
            or rows * cols > _MAX_CELLS or field_budget < 0):
        raise ValueError("invalid table dimensions")
    pos = _TABLE_HEADER.size
    prefix = body[pos:pos + pre_size]
    pos += pre_size
    suffix = body[pos:pos + post_size]
    pos += post_size
    columns = []
    for _ in range(cols):
        if pos + _COLUMN_HEADER.size > len(body):
            raise ValueError("missing table column")
        tag, size = _COLUMN_HEADER.unpack_from(body, pos)
        pos += _COLUMN_HEADER.size
        if pos + size > len(body):
            raise ValueError("truncated table column")
        data = body[pos:pos + size]
        pos += size
        if tag == 0 and data.count(b"\n") + 1 == rows:
            field_budget -= size - (rows - 1)
            if field_budget < 0:
                raise ValueError("table fields exceed output size")
            fields = data.split(b"\n")
        elif tag in (1, 2) and size >= 10 and data[0] in _TYPE:
            width, low = struct.unpack_from("<Bq", data)
            values, consumed = _unpack_lane(data, 9, rows, width)
            if consumed != len(data):
                raise ValueError("incorrect numeric column length")
            ending = b"\r" if tag == 2 else b""
            fields = []
            for value in values:
                field = str(low + value).encode("ascii") + ending
                field_budget -= len(field)
                if field_budget < 0:
                    raise ValueError("table fields exceed output size")
                fields.append(field)
        else:
            raise ValueError("invalid table column")
        columns.append(fields)
    if pos != len(body) or field_budget:
        raise ValueError("incorrect table size")
    return prefix + b"\n".join(delimiter.join(row) for row in zip(*columns)) + suffix


def _bounded_deflate(data, ceiling, level=9):
    """Match zlib.compress at this level; abandon only a proven loser."""
    # No RFC 1951 token covers more than 258 input bytes. Even allowing only
    # one bit per token, this plus the zlib header/Adler32 is a lower bound.
    if 6 + (len(data) + 2063) // 2064 > ceiling:
        return None
    if len(data) < 65536 or ceiling >= len(data):
        return zlib.compress(data, level)
    stream = zlib.compressobj(level)
    output = bytearray()
    view = memoryview(data)
    for pos in range(0, len(view), 16384):
        output.extend(stream.compress(view[pos:pos + 16384]))
        if len(output) > ceiling:
            return None
    output.extend(stream.flush())
    if len(output) > ceiling:
        return None
    return bytes(output)


_X86_BRANCH = re.compile(rb"[\xe8\xe9](...[\x00\xff])", re.DOTALL)


def _likely_x86(data):
    # E8/E9 followed by a 32-bit displacement with high byte 00/FF is
    # common in x86 code. Probe eight disjoint KiB, even in interior blocks.
    # Distinct operands exclude most padding and repeated unlinked calls.
    if len(data) < 8192:
        return False
    operands = set()
    for i in range(8):
        start = i * len(data) // 8
        for match in _X86_BRANCH.finditer(data, start, start + 1024):
            operands.add(match[1])
            if len(operands) >= 24:
                return True
    return False


def _raster_stride(data):
    """Look for strong local correlation at RGB or RGBA spacing."""
    if len(data) < 16384:
        return 0
    # Count small changes on a coarse grid. XOR of two bytes is below
    # 16 exactly when they occupy the same 16-value bin. Compare in bulk
    # with Python's native arbitrary-precision integer operations.
    probe = b"".join(data[i*len(data)//8:i*len(data)//8+128] for i in range(8))
    grid = int.from_bytes(probe.translate(_BIN), "little")
    def similarity(d):
        return (grid ^ (grid >> (d * 8))).to_bytes(1024, "little").count(0)
    a, b = similarity(3), similarity(4)
    if (max(a, b) >= 820 and abs(a - b) >= 160 and
            max(a, b) - max(similarity(1), similarity(2)) >= 128 and len(set(probe)) >= 32):
        return 3 if a > b else 4
    return 0


_BIN = bytes(i >> 4 for i in range(256))


def _xz_raster(data, stride):
    aligned = stride == 4
    return lzma.compress(data, filters=[
        {"id": lzma.FILTER_DELTA, "dist": stride},
        {"id": lzma.FILTER_LZMA2, "preset": 6, "dict_size": MAX_BLOCK,
         "lc": 2 if aligned else 3, "lp": 2 if aligned else 0, "pb": 2 if aligned else 0},
    ])


def _xz_x86(data):
    # BCJ normalizes relative calls to the same target. Use more literal
    # context and no fixed position bits for variable-length instructions.
    # XZ carries the filter chain, so this uses the ordinary XZ reader.
    return lzma.compress(data, filters=[
        {"id": lzma.FILTER_X86},
        {"id": lzma.FILTER_LZMA2, "preset": 6, "dict_size": MAX_BLOCK, "lc": 4, "pb": 0},
    ])


def _bounded_xz(data, ceiling, preset=6):
    if ceiling * 2 >= len(data) or len(data) < 65536:
        return lzma.compress(data, preset=preset)
    # Emitted bytes cannot be retracted. Stop only after a verified
    # inter-block representation has already beaten this stream.
    compressor = lzma.LZMACompressor(preset=preset)
    out = bytearray()
    view = memoryview(data)
    for pos in range(0, len(data), 32768):
        out.extend(compressor.compress(view[pos:pos + 32768]))
        if len(out) > ceiling:
            return None
    out.extend(compressor.flush())
    return bytes(out)


def _possible_bzip(data, ceiling):
    """Can an ordinary nonempty bzip2 stream fit, including ties?"""
    # Fixed header, block and end markers, CRCs, BWT index, alphabet and
    # Huffman group/selector counts together occupy at least 32 bytes.
    if ceiling < 32:
        return False
    # In the BWT, rotations with a common k-byte prefix form one interval.
    # Its distinct predecessors force at least that many minus one changes
    # of symbol. Thus changes >= D(k+1)-D(k), with D the number of distinct
    # cyclic words. Sum for k=1..3: changes >= (D(4)-256)/3. Each change
    # yields a nonzero move-to-front index costing at least one Huffman bit.
    target = 256 + 24 * (ceiling - 32)
    size = min(2 * target, 192 << 10, len(data))
    if size - 3 <= target:
        return True
    # bzip2's initial RLE keeps the first four bytes of long runs. Only
    # words crossing their ends can disappear (at most three per run,
    # even when a run is split into chunks). Each such run contributes at
    # least three consecutive equal pairs. Count disjoint triples of these.
    # Allow three extra lost words for a run starting before the sample.
    # A run ending beyond it contributes no crossing words. At most 5:4
    # expansion to the sample end (<692 KiB) fits the first 900k block.
    start = 3 * (len(data) - size) // 5
    window = memoryview(data)[start:start + size]
    delta = int.from_bytes(window[1:], "little") ^ int.from_bytes(window[:-1], "little")
    target += 3 + 3 * delta.to_bytes(size - 1, "little").count(b"\0\0\0")
    if size - 3 <= target:
        return True
    words = set()
    for offset in range(4):
        end = size - (size - offset) % 4
        words.update(window[offset:end].cast("I"))
        if len(words) > target:
            return False
    return True


def encode_block(data: bytes, mode: str = "balanced", *, executor=None,
                 parallel_bzip=False, ceiling=MAX_BLOCK, compatible=False, _trials=None) -> tuple[int, bytes]:
    """Return the smallest payload among the candidates tried for this block."""
    if mode == "hybrid":
        # Keep the speed path for noise. Only an independently compressible
        # sample justifies a deeper search on a bounded ordinary block.
        mode = "fast"
        if not compatible and 4096 <= len(data) <= MAX_BLOCK:
            middle = len(data) // 2
            sample = data[:1024] + data[middle:middle+1024] + data[-1024:]
            if len(zlib.compress(sample, 1)) * 2 < len(sample):
                mode = "max" if len(data) <= 65536 else "balanced"
    if len(data) > MAX_BLOCK or mode not in ("fast", "smart", "balanced", "max"):
        raise ValueError("invalid block size or compression mode")
    if mode != "max":
        ceiling = MAX_BLOCK
    best = (RAW, data)

    def consider(kind, payload):
        nonlocal best
        if payload is not None and (len(payload), _RANK[kind]) < (len(best[1]), _RANK[best[0]]):
            best = kind, payload

    period = _period(data)
    if period is not None:
        consider(PERIOD, period)
        if len(period) <= 4:
            return best
    if len(data) < 16:
        return best

    level = {"fast": 1, "smart": 1, "balanced": 6, "max": 9}[mode]
    plan = _sample_plan(data) if mode != "smart" and len(best[1]) > 12 else None
    if mode in ("fast", "smart") and plan is None and len(data) >= 65536:
        # Three disjoint probes avoid the full DEFLATE pass on apparent noise.
        # Sparse or remote matches outside the probes can still be missed.
        mid = len(data) // 2
        probe = data[:2048] + data[mid:mid + 2048] + data[-2048:]
        if len(zlib.compress(probe, 1)) >= len(probe):
            return best
    if mode != "max":
        consider(DEFLATE, zlib.compress(data, level))
        if (mode == "balanced" and not compatible and len(data) >= 128 << 10
                and len(best[1]) * 100 < len(data) * 88):
            consider(XZ, _bounded_xz(data, min(ceiling, len(best[1])), preset=1))
        elif (mode == "balanced" and not compatible and 4096 <= len(data) < 128 << 10
              and len(best[1]) * 4 < len(data) * 3 and b"\n" in data[:4096]
              and b"\0" not in data[:4096]):
            # A short text can afford a deeper match search with a dictionary
            # bounded by the block length. Keep the smaller representation.
            filters = [{"id": lzma.FILTER_LZMA2, "preset": 6, "dict_size": len(data)}]
            consider(XZ, lzma.compress(data, filters=filters))
        if mode == "smart":
            return best
    # In max mode first get a numeric upper bound. A constant-step block can
    # rule out all heavyweight codecs without launching a worker.
    numeric = None
    structured = len(best[1]) > 12
    if structured and plan is not None:
        numeric = _pack_numeric(data, plan, min(ceiling, len(best[1])))
        consider(NUMERIC, numeric)
    generic = mode == "max" and len(best[1]) > 32
    # Nonempty XZ needs a stream header/footer, block header, CRC64 and index.
    xz = generic and ceiling >= 48
    x86 = xz and _likely_x86(data)
    stride = _raster_stride(data) if xz and not x86 else 0
    def filtered_xz():
        return _xz_x86(data) if x86 else _xz_raster(data, stride)
    filter_future = None
    futures = {}
    if xz and executor is not None and len(data) >= 16384:
        futures[XZ] = executor.submit(_bounded_xz, data, ceiling)
    bzip = generic and _possible_bzip(data, ceiling)
    if futures and parallel_bzip:
        if x86 or stride:
            filter_future = executor.submit(filtered_xz)
        elif bzip:
            futures[BZIP2] = executor.submit(bz2.compress, data)
    inline_bzip = bzip and _trials is None

    def other():
        if structured:
            if plan is not None:
                if numeric is not None and len(numeric) > 20:
                    packed = _bounded_deflate(numeric, len(best[1]), level)
                    consider(NUMERIC_DEFLATE, packed)
                # A good fixed-width fit needs little more work. For a noisy
                # signal a few wide residuals can dominate many adjacent groups.
                plane_ceiling = min(ceiling, len(best[1]))
                if mode != "fast" and plane_ceiling >= 32 and len(best[1]) > max(64, len(data) // 64):
                    consider(PLANES, _pack_planes(data, plan[0], plan[1], plane_ceiling))
            if mode != "fast":
                table = _pack_table(data, level)
                if table is not None:
                    consider(TABLE, table)
        if mode == "max":
            if ceiling >= 32:
                consider(RECORDS, encode_records(data, mode))
            if inline_bzip and BZIP2 not in futures:
                consider(BZIP2, bz2.compress(data))
            consider(DEFLATE, _bounded_deflate(data, min(ceiling, len(best[1]))))
            if not compatible and min(ceiling, len(best[1])) >= 32:
                lex = encode_lex(data)
                if lex is not None and len(lex) < ceiling:
                    consider(LEX, lex)
            # Don't stall the foreground worker on bzip2 while it still
            # has independent work. The rank breaks ties as before.
            if BZIP2 in futures:
                consider(BZIP2, futures[BZIP2].result())
        return best

    if _trials is not None:
        # Independent candidates, in deterministic tie order. Keep plain
        # XZ before BCJ, even when BCJ finishes first. The caller runs other()
        # exactly once. Only that job can mutate the local best.
        if xz:
            _trials.append((len(data), lambda: (XZ, _bounded_xz(data, ceiling))))
            if x86 or stride:
                _trials.append((len(data), lambda: (XZ, filtered_xz())))
        if bzip:
            _trials.append((len(data) // 2, lambda: (BZIP2, bz2.compress(data))))
        _trials.append((len(data) // 3, other))
        return best
    other()
    if mode == "max":
        if xz:
            # With a single spare worker, overlap this trial with plain XZ.
            filtered = None
            if x86 or stride:
                filtered = filter_future.result() if filter_future else filtered_xz()
            consider(XZ, futures[XZ].result() if futures else _bounded_xz(data, ceiling))
            consider(XZ, filtered)
    return best


def encode_embedded(data, mode, ceiling):
    """Return a self-contained projection only if it beats the original block."""
    budget = ceiling - _EMBEDDED_HEADER.size - 1
    if budget < 32 or budget * 64 < len(data):
        return None
    body = fold_embedded(data)
    if body is None:
        return None
    kind, packed = RAW, body
    deflated = zlib.compress(body, 1 if mode in ("smart", "fast") else 6)
    if len(deflated) < len(packed):
        kind, packed = DEFLATE, deflated
    if mode == "max":
        xz = _bounded_xz(body, min(budget, len(packed)))
        if xz is not None and len(xz) < len(packed):
            kind, packed = XZ, xz
    if len(packed) <= budget:
        return _EMBEDDED_HEADER.pack(kind, len(body)) + packed
    return None


def _jpeg_escapes(payload, raw_size):
    """Reinsert JPEG stuffing, excluding the exact recorded marker offsets."""
    if not 10 < len(payload) < raw_size or payload[:4] != b"NJE1":
        raise ValueError("invalid JPEG escape header")
    size, count = struct.unpack_from("<IH", payload, 4)
    header = 10 + 4 * count
    if (not (raw_size + 1) // 2 <= size < raw_size or count > 1024
            or not 0 < len(payload) - header <= size):
        raise ValueError("invalid JPEG escape sizes")
    data = payload[header:]
    if len(data) < size:
        data = _inflate(data, size)
    if len(data) != size or size + data.count(b"\xff") - count != raw_size:
        raise ValueError("incorrect JPEG escape count")
    chunks = []
    pos = 0
    for (i,) in struct.iter_unpack("<I", payload[10:header]):
        if i < pos or i >= size or data[i] != 255 or (i + 1 < size and not data[i + 1]):
            raise ValueError("invalid JPEG marker offset")
        chunks.append(data[pos:i].replace(b"\xff", b"\xff\x00"))
        chunks.append(b"\xff")
        pos = i + 1
    chunks.append(data[pos:].replace(b"\xff", b"\xff\x00"))
    return b"".join(chunks)


def decode_block(kind: int, payload: bytes, raw_size: int) -> bytes:
    """Decode exactly one framed block and reject truncation, overflow and junk."""
    if not 0 <= raw_size <= MAX_BLOCK or len(payload) > MAX_BLOCK:
        raise ValueError("invalid block length")
    try:
        if kind == RAW:
            data = payload
        elif kind == PERIOD:
            if not payload or len(payload) > raw_size:
                raise ValueError("invalid period")
            count, tail = divmod(raw_size, len(payload))
            data = payload * count + payload[:tail]
        elif kind == DEFLATE:
            data = _inflate(payload, raw_size)
        elif kind == JPEG_ESCAPES:
            data = _jpeg_escapes(payload, raw_size)
        elif kind == BZIP2:
            data = _bunzip(payload, raw_size)
        elif kind == XZ:
            stream = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=32 << 20)
            data = stream.decompress(payload, max_length=raw_size + 1)
            if not stream.eof or stream.unused_data:
                raise ValueError("invalid or oversized compressed stream")
        elif kind in (NUMERIC, NUMERIC_DEFLATE):
            if kind == NUMERIC_DEFLATE:
                payload = _inflate(payload, raw_size * 2 + 128)
            data = _unpack_numeric(payload, raw_size)
        elif kind == TABLE:
            data = _unpack_table(payload, raw_size)
        elif kind == PLANES:
            data = _unpack_planes(payload, raw_size)
        elif kind == LEX:
            data = decode_lex(payload, raw_size)
        elif kind == RECORDS:
            data = decode_records(payload, raw_size)
        elif kind == EMBEDDED:
            if len(payload) < _EMBEDDED_HEADER.size:
                raise ValueError("Truncated embedded header")
            codec, size = _EMBEDDED_HEADER.unpack_from(payload)
            if codec not in (RAW, DEFLATE, XZ) or size > raw_size:
                raise ValueError("Invalid embedded header")
            body = decode_block(codec, payload[_EMBEDDED_HEADER.size:], size)
            data = expand_embedded(body, raw_size)
        else:
            raise ValueError("unknown NOP block codec")
    except (OSError, zlib.error, lzma.LZMAError) as exc:
        raise ValueError("invalid compressed block") from exc
    if len(data) != raw_size:
        raise ValueError("incorrect decoded block size")
    return data
