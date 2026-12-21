# SPDX-License-Identifier: GPL-3.0-only
"""Streaming quadratic record predictor with sparse literal repairs (NPQ1).

Every column is an unsigned little-endian word. At row r its value is
a + r*b + r*(r-1)/2*c, modulo the lane width. Repairs never feed back into
the model. A chunk can therefore be reconstructed at any row independently.
"""
import struct
import sys

try:
    from nop_numeric import predict_rows as _rows
except ImportError:
    _rows = None

MAGIC = b"NPQ1"
HEADER = struct.Struct("<4sBBH")
PATCH = struct.Struct("<QB")
LIMIT = 4096
CHUNK = 1 << 20
MIN_SIZE = 2 * CHUNK
WIDTHS = (1, 2, 4, 8)
MAX_STRIDE = 128


def _learn(sample, stride, width, row):
    mask = (1 << (width * 8)) - 1
    values = []
    for i in range(0, stride, width):
        offset = i + row * stride
        x, y, z = (int.from_bytes(sample[j:j+width], "little")
                   for j in (offset, offset+stride, offset+stride*2))
        curve = (z - 2*y + x) & mask
        slope = (y - x - row*curve) & mask
        start = (x - row*slope - row*(row-1)//2*curve) & mask
        values.append((start, slope, curve))
    return tuple(values)


def _render(model, width, offset, length):
    stride = len(model) * width
    row, skip = divmod(offset, stride)
    count = (skip + length + stride - 1) // stride
    mask = (1 << (8*width)) - 1
    tri = row * (row-1) // 2
    state = [((a + row*b + tri*c) & mask, (b + row*c) & mask, c)
             for a, b, c in model]
    if all(not b and not c for _, b, c in state):
        data = b"".join(a.to_bytes(width, "little") for a, _, _ in state) * count
    elif _rows is not None and sys.byteorder == "little":
        data = _rows(state, width, count)
    else:
        data = bytearray(count*stride)
        for col, (a, b, c) in enumerate(state):
            for i in range(col*width, len(data), stride):
                data[i:i+width] = a.to_bytes(width, "little")
                a = (a+b) & mask
                b = (b+c) & mask
    return bytes(data[skip:skip+length])


def learn(sample, size):
    """A vanishing third difference is necessary, never sufficient."""
    if size < MIN_SIZE or len(sample) < 65536:
        return None
    # Distributed probes avoid trying models on long, padded binary headers.
    for stride in range(1, MAX_STRIDE + 1):
        misses = 0
        for pos in (34561, 49327, 17911, 45173, 8821, 57991, 101, 20593, 3503, 61227):
            # Only the low byte is independent of carries from other columns.
            i = pos - pos % stride
            if (sample[i] - 3*sample[i+stride] + 3*sample[i+2*stride] - sample[i+3*stride]) & 255:
                misses += 1
                if misses > 1:
                    break
        else:
            for width in WIDTHS:
                if stride % width:
                    continue
                for row in (0, 23, 71):
                    model = _learn(sample, stride, width, row)
                    # Check distant positions before allocating a full chunk.
                    if all(_render(model, width, at, 48) == sample[at:at+48]
                           for at in (1973, 31073, 63149)):
                        return Predictor(model, width)
    return None


def _changes(data, predicted, lo, hi):
    """Find sparse differences via bulk byte comparisons, stop on dense data."""
    if data[lo:hi] == predicted[lo:hi]:
        return
    if hi - lo > 128:
        mid = (lo+hi)//2
        yield from _changes(data, predicted, lo, mid)
        yield from _changes(data, predicted, mid, hi)
    else:
        for i in range(lo, hi):
            if data[i] != predicted[i]:
                yield i


class Predictor:
    def __init__(self, model, width):
        self.model = model
        self.width = width
        self.offset = 0
        self.patches = bytearray()

    def feed(self, data):
        from nop_xor import TableFull
        guess = _render(self.model, self.width, self.offset, len(data))
        if guess != data:
            for i in _changes(data, guess, 0, len(data)):
                if len(self.patches) >= LIMIT * PATCH.size:
                    raise TableFull
                self.patches.extend(PATCH.pack(self.offset+i, data[i]))
        self.offset += len(data)

    def encode(self, size):
        if self.offset != size:
            raise ValueError("Incomplete prediction")
        coeff = b"".join(v.to_bytes(self.width, "little") for col in self.model for v in col)
        return (HEADER.pack(MAGIC, self.width, len(self.model), len(self.patches)//PATCH.size)
                + coeff + self.patches)


def expand(payload, size):
    if type(size) is not int or not MIN_SIZE <= size < (1 << 64) or len(payload) < HEADER.size:
        raise ValueError("Invalid predictor length")
    magic, width, cols, count = HEADER.unpack_from(payload)
    end = HEADER.size + 3 * width * cols
    if (magic != MAGIC or width not in WIDTHS or not 0 < width * cols <= MAX_STRIDE or
            count > LIMIT or end + count * PATCH.size != len(payload)):
        raise ValueError("Invalid predictor dimensions")
    values = iter(int.from_bytes(payload[i:i+width], "little")
                  for i in range(HEADER.size, end, width))
    model = tuple(zip(values, values, values))
    patches = list(PATCH.iter_unpack(payload[end:]))
    previous = -1
    for i, _ in patches:
        if not previous < i < size:
            raise ValueError("Invalid predictor correction")
        previous = i
    p = 0
    for start in range(0, size, CHUNK):
        n = min(CHUNK, size-start)
        raw = _render(model, width, start, n)
        if p < count and patches[p][0] < start+n:
            writable = bytearray(raw)
            while p < count and patches[p][0] < start+n:
                pos, value = patches[p]
                writable[pos-start] = value
                p += 1
            raw = bytes(writable)
        yield raw
