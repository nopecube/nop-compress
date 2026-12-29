# SPDX-License-Identifier: GPL-3.0-only
"""Bounded inter-block prediction for aligned and shifted file revisions."""

from bisect import bisect_left
import heapq
import re
import struct
import zlib

from nop_projection import encode_projection, decode_projection


SLOTS = 32
PROJECTION = 252
SPANS = 253
PATCH = 254
REFERENCE = 255
_MAX_COPIES = 512
_MAX_INSTRUCTIONS = 2 * _MAX_COPIES + 1
_CHANGES = re.compile(b"[^\x00]+")


def _signature(data):
    if len(data) < 512:
        return ()
    end = len(data) - 8
    return tuple(data[i * end // 15:i * end // 15 + 8] for i in range(16))


def _sample_bits(data):
    # A wider secondary sample distinguishes several revisions that pass the
    # same short exact probes. int.bit_count compares them in native code.
    width = min(1024, len(data) // 16)
    stride = len(data) - width
    return int.from_bytes(b"".join(data[i * stride // 15:i * stride // 15 + width]
                                   for i in range(16)), "little")


def _xor(left, right):
    return (int.from_bytes(left, "little") ^ int.from_bytes(right, "little")).to_bytes(len(left), "little")


def _put_number(out, value):
    while value >= 128:
        out.append(128 | (value & 127))
        value >>= 7
    out.append(value)


def _get_number(data, pos):
    value = 0
    for shift in (0, 7, 14):
        if pos == len(data):
            break
        byte = data[pos]
        pos += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError("Invalid patch integer")


def _tiny_patch(slot, base, data):
    # Even at one bit per 258-byte DEFLATE token a zlib stream needs
    # 6 + ceil(n/2064) bytes. Try native slice comparisons first: a
    # shorter edit script wins without building/compressing the XOR.
    # Below this limit and for n >= 512 fewer than n/16 bytes changed.
    limit = 8 + (len(data) + 2063) // 2064
    edits = bytearray((slot, 1))
    end = 0
    while end < len(data):
        gap = _extension(data, base, end, end, len(data) - end)
        start = end = end + gap
        if end == len(data):
            break
        stop = min(len(data), start + limit - len(edits))
        while end < stop and data[end] != base[end]:
            end += 1
        _put_number(edits, gap)
        _put_number(edits, end - start)
        edits.extend(data[start:end])
        if len(edits) >= limit:
            return None
    return bytes(edits)


def _encode_patch(slot, base, data, mode):
    if len(data) >= 512:
        tiny = _tiny_patch(slot, base, data)
        if tiny is not None:
            return tiny
    residual = _xor(base, data)
    compressed = zlib.compress(residual, 1 if mode in ("fast", "hybrid") else 6)
    if residual.count(0) * 16 > len(data) * 15:
        # For sparse edits, store literal replacements and the gap since the last edit.
        edits = bytearray((slot, 1))
        end = 0
        for match in _CHANGES.finditer(residual):
            start, stop = match.span()
            _put_number(edits, start - end)
            _put_number(edits, stop - start)
            edits.extend(data[start:stop])
            end = stop
            if len(edits) >= len(compressed) + 2:
                break
        else:
            return bytes(edits)
    return bytes((slot, 0)) + compressed


def _apply_patch(base, payload):
    body = payload[2:]
    if payload[1] == 0:
        reader = zlib.decompressobj()
        try:
            residual = reader.decompress(body, len(base) + 1)
        except zlib.error as exc:
            raise ValueError("Invalid compressed patch") from exc
        if len(residual) != len(base) or not reader.eof or reader.unused_data or reader.unconsumed_tail:
            raise ValueError("Invalid patch length")
        return _xor(base, residual)
    if payload[1] != 1:
        raise ValueError("Unknown patch encoding")
    result = bytearray(base)
    pos = end = 0
    while pos < len(body):
        gap, pos = _get_number(body, pos)
        length, pos = _get_number(body, pos)
        start = end + gap
        end = start + length
        if not length or end > len(base) or pos + length > len(body):
            raise ValueError("Invalid patch range")
        result[start:end] = body[pos:pos + length]
        pos += length
    return bytes(result)


def _extension(data, base, pos, old, limit, backward=False):
    """Extend an exact anchor using native slice comparisons in both directions."""
    length = 0
    step = 64
    while step and length < limit:
        size = min(step, limit - length)
        move = -length - size if backward else length
        a, b = pos + move, old + move
        if data[a:a + size] == base[b:b + size]:
            length += size
            step *= 2
        else:
            # The first mismatch lies inside this slice.
            limit = length + size - 1
            step = size // 2
    return length


def _member_starts(data):
    """ZIP local headers hint where an unchanged member's bytes may begin."""
    pos = 0
    for _ in range(1024):
        pos = data.find(b"PK\x03\x04", pos)
        if pos < 0 or pos + 30 > len(data):
            break
        name, extra = struct.unpack_from("<HH", data, pos + 26)
        start = pos + 30 + name + extra
        if name and start + 32 <= len(data):
            yield start
        pos += 4


def _looks_like_text(data):
    sample = data[:4096]
    return b"\0" not in sample and sample.count(b"\n") >= 4


def _line_starts(data):
    # Spread at most 4,096 anchors across the block, even for tiny lines.
    skip = (len(data) - 1) // 4096
    pos = 0
    while pos + 32 <= len(data):
        yield pos
        newline = data.find(b"\n", pos + skip)
        if newline < 0:
            break
        pos = newline + 1


def _indexed_matches(data, blocks, slots, starts, unique=False):
    # Only exact content is indexed. File metadata merely suggests offsets.
    wanted = {}
    for pos in starts(data):
        wanted.setdefault(data[pos:pos + 32], []).append(pos)
    matches = []
    for slot in slots:
        if not wanted:
            break
        base = blocks[slot]
        for old in starts(base):
            positions = wanted.pop(base[old:old + 32], ())
            if unique and len(positions) > 1:
                continue
            for pos in positions:
                matches.append((pos, slot, old, 32))
    return sorted(matches)


def _dictionary(base):
    """Scheme 2 uses a deterministic 32 KiB sample of a prior block."""
    if len(base) <= 32768:
        return base
    offsets = (i * (len(base) - 1024) // 31 for i in range(32))
    return b"".join(base[pos:pos + 1024] for pos in offsets)


class _SpanSearch:
    """Discover anchors sparsely, then favor the displacement of nearby matches."""

    def __init__(self, data, blocks, next_slot):
        self.data = data
        self.blocks = blocks
        self.slots = []
        for age in range(1, SLOTS + 1):
            slot = (next_slot - age) % SLOTS
            if blocks[slot] is not None and len(blocks[slot]) >= 32:
                self.slots.append(slot)
        self.budget = max(4 << 20, 128 * len(data))
        self.hints = _indexed_matches(data, blocks, self.slots, _member_starts)
        self.text = False

    def anchor(self, start, end, guide):
        if self.hints:
            lo = bisect_left(self.hints, (start,))
            hi = bisect_left(self.hints, (end - 31,))
            if lo < hi:
                return self.hints[(lo + hi) // 2]
        width = 32 if end - start < 512 else 64
        last = end - width
        # The interior probes survive small edits at either edge of the gap.
        inset = min(64, (last - start) // 4)
        positions = dict.fromkeys(((start + last) // 2, start + inset, last - inset,
                                   start, last))
        probes = []
        for pos in positions:
            needle = self.data[pos:pos + width]
            if needle.count(needle[0]) < width:
                probes.append((pos, needle))
        if guide is not None:
            slot, delta = guide
            base = self.blocks[slot]
            for pos, needle in probes:
                center = pos + delta
                if center >= 0 and base.startswith(needle, center):
                    return pos, slot, center, width
                left = max(0, center - 4096)
                right = min(len(base), center + width + 4096)
                if right > left:
                    old = base.find(needle, left, right)
                    if old >= 0:
                        return pos, slot, old, width
            # Small, isolated edits are usually cheaper to keep as literals.
            if end - start < 256:
                return None
        for pos, needle in probes:
            for slot in self.slots:
                base = self.blocks[slot]
                # Favor matching offsets over incidental repetitions elsewhere.
                for old in (pos, pos + len(base) - len(self.data)):
                    if old >= 0 and base.startswith(needle, old):
                        return pos, slot, old, width
                if len(base) > self.budget:
                    continue
                self.budget -= len(base)
                old = base.find(needle)
                if old >= 0:
                    return pos, slot, old, width
        return None

    def matches(self):
        # Split the largest unresolved interval first. Each accepted copy is
        # disjoint, and the heap and the number of local searches stay bounded.
        gaps = [(-len(self.data), 0, len(self.data), None)]
        copies = []
        while gaps and len(copies) < _MAX_COPIES:
            _, start, end, guide = heapq.heappop(gaps)
            hit = self.anchor(start, end, guide)
            if hit is None:
                continue
            pos, slot, old, width = hit
            base = self.blocks[slot]
            left = _extension(self.data, base, pos, old, min(pos - start, old), True)
            right = _extension(self.data, base, pos + width, old + width,
                               min(end - pos, len(base) - old) - width)
            first, last = pos - left, pos + width + right
            delta = old - pos
            # Index lines only after a successful broad probe and only when
            # substantial text remains unexplained. Unrelated files skip it.
            if (not copies and not self.hints and len(self.data) - (last - first) >= 1024
                    and _looks_like_text(self.data) and _looks_like_text(base)):
                slots = [slot]
                for other in self.slots:
                    if other != slot and _looks_like_text(self.blocks[other]):
                        slots.append(other)
                    if len(slots) == 4:
                        break
                self.hints = _indexed_matches(self.data, self.blocks, slots, _line_starts, unique=True)
                self.text = True
            copies.append((first, last, slot, first + delta))
            # At an old block boundary, try its neighbor as the continuation.
            if first - start >= 32:
                prev = (slot - 1) % SLOTS
                hint = (slot, delta)
                if first + delta == 0 and self.blocks[prev] is not None:
                    hint = (prev, delta + len(self.blocks[prev]))
                heapq.heappush(gaps, (start - first, start, first, hint))
            if end - last >= 32:
                following = (slot + 1) % SLOTS
                hint = (slot, delta)
                if last + delta == len(base) and self.blocks[following] is not None:
                    hint = (following, delta - len(base))
                heapq.heappush(gaps, (last - end, last, end, hint))
        return sorted(copies)


def _encode_spans(data, blocks, next_slot):
    search = _SpanSearch(data, blocks, next_slot)
    copies = search.matches()
    if sum(end - start for start, end, _, _ in copies) * 8 < len(data):
        return None
    body = bytearray()
    cursor = 0
    for start, end, slot, offset in copies:
        if start > cursor:
            body.append(SLOTS)
            _put_number(body, start - cursor)
            body.extend(data[cursor:start])
        body.append(slot)
        _put_number(body, offset)
        _put_number(body, end - start)
        cursor = end
    if cursor < len(data):
        body.append(SLOTS)
        _put_number(body, len(data) - cursor)
        body.extend(data[cursor:])
    best = b"\x00" + body
    if len(body) > 32:
        packed = zlib.compress(body)
        if len(packed) < len(body):
            best = b"\x01" + packed
    if search.text and len(body) >= 256:
        copied = [0] * SLOTS
        for start, end, slot, _ in copies:
            copied[slot] += end - start
        slot = copied.index(max(copied))
        writer = zlib.compressobj(level=9, zdict=_dictionary(blocks[slot]))
        packed = writer.compress(body) + writer.flush()
        if len(packed) + 2 < len(best):
            best = bytes((2, slot)) + packed
    return best


def _apply_spans(blocks, payload, size):
    """Kind 253: raw, zlib, or preset-dictionary zlib copy instructions."""
    if not 0 < size <= 1 << 20 or not payload or len(payload) > size:
        raise ValueError("Invalid span block size")
    body = payload[1:]
    if payload[0] in (1, 2):
        if payload[0] == 2:
            if len(body) < 3 or body[0] >= SLOTS or blocks[body[0]] is None:
                raise ValueError("Missing span dictionary slot")
            dictionary = _dictionary(blocks[body[0]])
            body = body[1:]
            if not body[1] & 32:
                raise ValueError("Missing zlib preset dictionary flag")
            stream = zlib.decompressobj(zdict=dictionary)
        else:
            stream = zlib.decompressobj()
        try:
            body = stream.decompress(body, size + 1)
        except zlib.error as exc:
            raise ValueError("Invalid compressed spans") from exc
        if len(body) > size or not stream.eof or stream.unused_data or stream.unconsumed_tail:
            raise ValueError("Invalid span stream size")
    elif payload[0] != 0:
        raise ValueError("Unknown span encoding")
    result = bytearray()
    pos = count = 0
    copied = False
    while pos < len(body):
        count += 1
        tag = body[pos]
        pos += 1
        if tag > SLOTS or count > _MAX_INSTRUCTIONS:
            raise ValueError("Invalid span instruction")
        if tag == SLOTS:
            length, pos = _get_number(body, pos)
            source, offset = body, pos
            pos += length
        else:
            offset, pos = _get_number(body, pos)
            length, pos = _get_number(body, pos)
            source = blocks[tag]
            copied = True
        if (source is None or not length or offset + length > len(source)
                or len(result) + length > size):
            raise ValueError("Invalid span range")
        result.extend(source[offset:offset + length])
    if not copied or len(result) != size:
        raise ValueError("Incorrect span output")
    return bytes(result)


class BlockHistory:
    """Only newly materialized blocks advance the circular window."""

    def __init__(self, encoding=False):
        self.blocks = [None] * SLOTS
        self.next_slot = 0
        self.exact = {} if encoding else None
        self.signatures = [()] * SLOTS
        self.samples = [0] * SLOTS
        self.hard_to_compress = [False] * SLOTS

    def add(self, data, signature=(), hard_to_compress=False, sample=0):
        slot = self.next_slot
        if self.exact is not None:
            previous = self.blocks[slot]
            if previous is not None:
                del self.exact[previous]
            self.exact[data] = slot
        self.blocks[slot] = data
        self.signatures[slot] = signature
        self.samples[slot] = sample
        self.hard_to_compress[slot] = hard_to_compress
        self.next_slot = (slot + 1) % SLOTS

    def _reuse(self, data, mode):
        if mode in ("fast", "hybrid") or not self.exact:
            return None
        projection = encode_projection(data, self.blocks)
        if mode == "smart" and projection and len(projection) * 3 < len(data):
            return PROJECTION, projection
        spans = _encode_spans(data, self.blocks, self.next_slot) if len(data) >= 512 else None
        if spans and (not projection or len(spans) <= len(projection)):
            return SPANS, spans
        if projection:
            return PROJECTION, projection
        return None

    def encode(self, data, mode, encode_block, *, bounded=False):
        slot = self.exact.get(data)
        if slot is not None:
            return REFERENCE, bytes((slot,))
        signature = _signature(data)
        sample = _sample_bits(data) if signature else 0
        best_slot = None
        best_score = (7, 0)
        if signature:
            # Prefer the most recent revision when equally many probes match.
            for age in range(1, SLOTS + 1):
                slot = (self.next_slot - age) % SLOTS
                previous = self.signatures[slot]
                if previous and len(self.blocks[slot]) == len(data):
                    matches = sum(a == b for a, b in zip(signature, previous))
                    if matches >= 8:
                        score = (matches, -(sample ^ self.samples[slot]).bit_count())
                    else:
                        continue
                    if score > best_score:
                        best_slot, best_score = slot, score
                        if score == (len(signature), 0):
                            break
        patch = None
        if best_slot is not None:
            patch = _encode_patch(best_slot, self.blocks[best_slot], data, mode)
            # A sparse update to a previously incompressible base can bypass a
            # full second model search in the two speed-oriented modes.
            if mode != "max" and self.hard_to_compress[best_slot] and len(patch) * 128 < len(data):
                self.add(data, signature, hard_to_compress=True, sample=sample)
                return PATCH, patch
        reuse = self._reuse(data, mode)
        if patch and (not reuse or len(patch) <= len(reuse[1])):
            reuse = PATCH, patch
        if reuse and mode == "smart" and len(reuse[1]) * 3 < len(data):
            self.add(data, signature, sample=sample)
            return reuse
        if reuse and bounded and mode == "max":
            kind, payload = encode_block(data, mode, ceiling=len(reuse[1]))
        else:
            kind, payload = encode_block(data, mode)
        hard_to_compress = len(payload) * 10 >= len(data) * 9
        if reuse and len(reuse[1]) < len(payload):
            kind, payload = reuse
        self.add(data, signature, hard_to_compress, sample)
        return kind, payload

    def decode(self, kind, payload, size, decode_block):
        if kind == PROJECTION:
            data = decode_projection(self.blocks, payload, size)
        elif kind == SPANS:
            data = _apply_spans(self.blocks, payload, size)
        elif kind in (PATCH, REFERENCE):
            if not payload or payload[0] >= SLOTS:
                raise ValueError("Invalid block reference")
            base = self.blocks[payload[0]]
            if base is None or len(base) != size:
                raise ValueError("Block reference has no matching base")
            if kind == REFERENCE:
                if len(payload) != 1:
                    raise ValueError("Invalid reference length")
                return base
            if len(payload) < 3:
                raise ValueError("Truncated patch")
            data = _apply_patch(base, payload)
        else:
            data = decode_block(kind, payload, size)
        self.add(data)
        return data
