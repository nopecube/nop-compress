# SPDX-License-Identifier: GPL-3.0-only
"""Bounded per-file XOR-normalized grammar encoder for NOP.

This module returns only a codec payload. NOP owns the containing block header,
mode byte, and content hash. Grammar payloads contain a rule count, compact
rules, power-of-two roots, and a literal tail.
"""
import struct
from collections import OrderedDict
from functools import lru_cache

try:
    from nop_numeric import xor_words as _native_xor
except ImportError:
    _native_xor = None


TILE = 256
CHUNK = 1 << 20
PAGE_TILES = 64
PAGE_SIZE = TILE * PAGE_TILES
PAGE_CACHE_ENTRIES = 16
MAX_PAYLOAD = 1 << 20
MAX_RULES = 32768
U64_MAX = (1 << 64) - 1
ROOT_RESERVE = 4 + 56 * 7 + (TILE - 1)
U32 = struct.Struct("<I")
SIX_U32 = struct.Struct("<6I")

# A four-byte word is repeated 64 times in a normalized tile.
_TILE_MASK = ((1 << (8 * TILE)) - 1) // 0xffffffff
_SHORT_SENTINELS = (
    b"\xff\xd8\xff",                    # JPEG
    b"\x89PNG\r\n\x1a\n",              # PNG
    b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08",  # ZIP
    b"wOFF", b"wOF2", b"RIFF",         # web / font containers
    b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00", b"\x28\xb5\x2f\xfd",
    b"7z\xbc\xaf\x27\x1c", b"Rar!", b"%PDF", b"\x7fELF", b"MZ",
)


class TableFull(Exception):
    """The bounded rule table cannot hold another record."""


def _xor_tile(data, mask):
    if not mask:
        return bytes(data)
    return (int.from_bytes(data, "little") ^ (mask * _TILE_MASK)).to_bytes(TILE, "little")


@lru_cache(maxsize=16)
def _repeat_mask(length):
    if length < 0 or length % 4:
        raise ValueError("XOR span must be a nonnegative multiple of four bytes")
    return ((1 << (8 * length)) - 1) // 0xffffffff if length else 0


def _xor_bytes(data, mask):
    if not mask:
        return bytes(data)
    if len(data) >= PAGE_SIZE and _native_xor is not None:
        try:
            result = _native_xor(data, mask)
            if isinstance(result, bytes) and len(result) == len(data):
                return result
        except (TypeError, ValueError, BufferError):
            pass
    return (int.from_bytes(data, "little") ^ (mask * _repeat_mask(len(data)))).to_bytes(len(data), "little")


def _normalize(tile):
    anchor = U32.unpack_from(tile)[0]
    return _xor_tile(tile, anchor), anchor


def _has_short_period(data):
    if len(data) < 256:
        return True
    sample = data[:4096]
    for period in range(1, 65):
        if sample[period:] == sample[:-period]:
            return True
    return False


def candidate(first, size):
    """Cheaply decide whether a member may benefit from XOR grammar coding.

    Inspect at most the first 64 KiB of the caller's first read. Known
    compressed/container signatures and short-period data are left to existing
    codecs. A positive result requires repeated, byte-identical normalized
    256-byte tiles; CRC equality alone is never used as a match.
    """
    if type(size) is not int or size < 64 * 1024 or size > U64_MAX:
        return False
    if not isinstance(first, (bytes, bytearray, memoryview)):
        return False
    if len(first) < 64 * 1024:
        return False
    sample = memoryview(first)[:64 * 1024]
    if any(sample[:len(magic)] == magic for magic in _SHORT_SENTINELS):
        return False
    probe = bytes(sample)
    if _has_short_period(probe):
        return False

    seen = {}
    largest = 0
    complete = len(probe) // TILE
    for pos in range(0, complete * TILE, TILE):
        normalized, _ = _normalize(probe[pos:pos + TILE])
        count = seen.get(normalized, 0) + 1
        seen[normalized] = count
        if count > largest:
            largest = count
    # A handful of accidental matches is not enough to pay the grammar search
    # cost. Repeated normalized tiles are strong evidence for XOR structure.
    return largest >= 64


def _put_varint(value):
    if value < 0 or value >= MAX_RULES:
        raise ValueError("rule index out of range")
    out = bytearray()
    while value >= 0x80:
        out.append((value & 0x7f) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _affine_coefficients(tile):
    """Return six LE32 XOR basis words if tile words are index-affine."""
    words = struct.unpack("<64I", tile)
    coefficients = tuple(words[1 << bit] for bit in range(6))
    for index, word in enumerate(words):
        expected = 0
        bit = 0
        while index:
            if index & 1:
                expected ^= coefficients[bit]
            index >>= 1
            bit += 1
        if word != expected:
            return None
    return coefficients


def _record(key):
    tag = key[0]
    if tag == "L":
        return b"L" + key[1][4:]
    if tag == "A":
        return b"A" + SIX_U32.pack(*key[1])
    if tag == "D":
        return b"D" + _put_varint(key[1]) + U32.pack(key[2])
    if tag == "J":
        return b"J" + _put_varint(key[1]) + _put_varint(key[2]) + U32.pack(key[3])
    raise ValueError("unknown grammar rule")


class Grammar:
    """Incrementally encode a uint64-sized raw member into a bounded table."""
    def __init__(self):
        self._ids = {}
        self._rules = []
        self._records = bytearray()
        self._stack = []
        self._tail = b""
        self._page_tail = b""
        self._pages = OrderedDict()
        self._length = 0
        self._failed = False
        self._finished = False
        self._encoded = None

    def _intern(self, key):
        rule = self._ids.get(key)
        if rule is not None:
            return rule
        if len(self._rules) >= MAX_RULES:
            self._failed = True
            raise TableFull("grammar rule limit reached")
        encoded = _record(key)
        if len(self._records) + len(encoded) > MAX_PAYLOAD - ROOT_RESERVE - 4:
            self._failed = True
            raise TableFull("grammar payload limit reached")
        rule = len(self._rules)
        self._ids[key] = rule
        self._rules.append(key)
        self._records.extend(encoded)
        return rule

    def _leaf(self, normalized):
        rule = self._ids.get(("L", normalized))
        if rule is not None:
            return rule
        coefficients = _affine_coefficients(normalized)
        if coefficients is not None:
            affine_key = ("A", coefficients)
            rule = self._ids.get(affine_key)
            if rule is None:
                rule = self._intern(affine_key)
            self._ids[("L", normalized)] = rule
            return rule
        return self._intern(("L", normalized))

    def _append(self, stack, level, rule, anchor):
        while stack and stack[-1][0] == level:
            _, left, left_anchor = stack.pop()
            delta = left_anchor ^ anchor
            if left == rule:
                rule = self._intern(("D", left, delta))
            else:
                rule = self._intern(("J", left, rule, delta))
            anchor = left_anchor
            level += 1
        stack.append((level, rule, anchor))

    def _tile(self, tile, stack=None):
        if stack is None:
            stack = self._stack
        normalized, anchor = _normalize(tile)
        rule = self._leaf(normalized)
        self._append(stack, 0, rule, anchor)

    def _page(self, page):
        anchor = U32.unpack_from(page)[0]
        normalized = _xor_bytes(page, anchor)
        rule = self._pages.get(normalized)
        if rule is not None:
            self._pages.move_to_end(normalized)
            self._append(self._stack, PAGE_TILES.bit_length() - 1, rule, anchor)
            return
        page_stack = []
        for offset in range(0, PAGE_SIZE, TILE):
            self._tile(page[offset:offset + TILE], page_stack)
        if len(page_stack) != 1 or page_stack[0][0] != PAGE_TILES.bit_length() - 1:
            raise ValueError("invalid cached grammar page")
        rule = page_stack[0][1]
        self._pages[normalized] = rule
        if len(self._pages) > PAGE_CACHE_ENTRIES:
            self._pages.popitem(last=False)
        self._append(self._stack, PAGE_TILES.bit_length() - 1, rule, anchor)

    def feed(self, data):
        if self._failed:
            raise TableFull("grammar table is already full")
        if self._finished:
            raise ValueError("grammar is already finalized")
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("grammar input must be bytes-like")
        try:
            view = memoryview(data).cast("B")
        except (TypeError, ValueError) as exc:
            raise TypeError("grammar input must be contiguous bytes-like data") from exc
        if self._length + len(view) > U64_MAX:
            self._failed = True
            raise TableFull("raw input exceeds uint64 size")
        self._length += len(view)
        position = 0
        if self._page_tail:
            needed = PAGE_SIZE - len(self._page_tail)
            if len(view) < needed:
                self._page_tail += view.tobytes()
                return
            self._page(self._page_tail + view[:needed].tobytes())
            position = needed
            self._page_tail = b""
        while position + PAGE_SIZE <= len(view):
            self._page(view[position:position + PAGE_SIZE])
            position += PAGE_SIZE
        self._page_tail = view[position:].tobytes()

    def encode(self, size):
        if self._failed:
            return None
        if self._finished:
            return self._encoded
        if type(size) is not int or size != self._length or not 0 <= size <= U64_MAX:
            raise ValueError("declared grammar size does not match fed bytes")
        self._finished = True
        if self._page_tail:
            complete = len(self._page_tail) - len(self._page_tail) % TILE
            for offset in range(0, complete, TILE):
                self._tile(self._page_tail[offset:offset + TILE])
            self._tail = self._page_tail[complete:]
            self._page_tail = b""
        if size < 2 * TILE or len(self._tail) != size % TILE:
            return None
        tile_count = size // TILE
        root_rows = sorted(self._stack, reverse=True)
        roots = bytearray()
        expected_levels = [level for level in reversed(range(tile_count.bit_length()))
                           if tile_count & (1 << level)]
        if [row[0] for row in root_rows] != expected_levels:
            raise ValueError("invalid internal grammar roots")
        for level, rule, anchor in root_rows:
            roots.extend(_put_varint(rule))
            roots.extend(U32.pack(anchor))
        payload = U32.pack(len(self._rules)) + self._records + roots + self._tail
        if len(payload) > MAX_PAYLOAD or len(payload) >= size:
            return None
        self._encoded = bytes(payload)
        return self._encoded


def _read_varint(view, position):
    value = shift = 0
    start = position
    for _ in range(3):
        if position >= len(view):
            raise ValueError("truncated grammar varint")
        byte = view[position]
        position += 1
        value |= (byte & 0x7f) << shift
        if not byte & 0x80:
            if position - start > 1 and byte == 0:
                raise ValueError("noncanonical grammar varint")
            if value >= MAX_RULES:
                raise ValueError("grammar rule index out of range")
            return value, position
        shift += 7
    raise ValueError("oversized grammar varint")


def _parse(payload, size):
    if type(size) is not int or not 0 < size <= U64_MAX:
        raise ValueError("invalid decoded grammar size")
    if not isinstance(payload, (bytes, bytearray, memoryview)):
        raise ValueError("grammar payload must be bytes-like")
    view = memoryview(payload)
    if not 4 <= len(view) <= MAX_PAYLOAD:
        raise ValueError("invalid grammar payload size")
    rule_count = U32.unpack_from(view)[0]
    tile_count = size // TILE
    if not tile_count or rule_count == 0 or rule_count > MAX_RULES or rule_count > 2 * tile_count:
        raise ValueError("invalid grammar rule count")
    position = 4
    rules = []
    levels = []

    def take(length):
        nonlocal position
        if length < 0 or position + length > len(view):
            raise ValueError("truncated grammar rule")
        result = view[position:position + length]
        position += length
        return result

    for rule_id in range(rule_count):
        tag = take(1)[0]
        if tag == ord("L"):
            rules.append(("L", b"\0\0\0\0" + bytes(take(TILE - 4))))
            levels.append(0)
        elif tag == ord("A"):
            coefficients = SIX_U32.unpack(take(SIX_U32.size))
            words = []
            for index in range(TILE // 4):
                word = 0
                for bit, coefficient in enumerate(coefficients):
                    if index & (1 << bit):
                        word ^= coefficient
                words.append(word)
            rules.append(("A", coefficients, struct.pack("<64I", *words)))
            levels.append(0)
        elif tag == ord("D"):
            child, position = _read_varint(view, position)
            delta = U32.unpack(take(4))[0]
            if child >= rule_id:
                raise ValueError("grammar double child is not topological")
            level = levels[child] + 1
            if level >= tile_count.bit_length():
                raise ValueError("grammar double exceeds decoded size")
            rules.append(("D", child, delta))
            levels.append(level)
        elif tag == ord("J"):
            left, position = _read_varint(view, position)
            right, position = _read_varint(view, position)
            delta = U32.unpack(take(4))[0]
            if left >= rule_id or right >= rule_id or levels[left] != levels[right]:
                raise ValueError("grammar join children are invalid")
            level = levels[left] + 1
            if level >= tile_count.bit_length():
                raise ValueError("grammar join exceeds decoded size")
            rules.append(("J", left, right, delta))
            levels.append(level)
        else:
            raise ValueError("unknown grammar rule tag")

    roots = []
    for level in reversed(range(tile_count.bit_length())):
        if tile_count & (1 << level):
            rule, position = _read_varint(view, position)
            anchor = U32.unpack(take(4))[0]
            if rule >= rule_count or levels[rule] != level:
                raise ValueError("grammar root is invalid")
            roots.append((rule, anchor))
    tail_size = size % TILE
    tail = bytes(take(tail_size))
    if position != len(view):
        raise ValueError("trailing grammar payload")
    return rules, levels, roots, tail


def expand(payload, size):
    """Validate and yield decoded bytes in chunks no larger than CHUNK."""
    if isinstance(payload, (bytes, bytearray, memoryview)) and payload[:4] == b"NPQ1":
        from nop_predict import expand as predict
        yield from predict(payload, size)
        return
    rules, levels, roots, tail = _parse(payload, size)

    @lru_cache(maxsize=64)
    def small_tree(rule_id):
        rule = rules[rule_id]
        if rule[0] == "L":
            return rule[1]
        if rule[0] == "A":
            return rule[2]
        if rule[0] == "D":
            child = small_tree(rule[1])
            return child + _xor_bytes(child, rule[2])
        left = small_tree(rule[1])
        right = small_tree(rule[2])
        return left + _xor_bytes(right, rule[3])

    def visit(rule_id, anchor):
        if levels[rule_id] <= 8:
            yield _xor_bytes(small_tree(rule_id), anchor)
            return
        rule = rules[rule_id]
        if rule[0] == "D":
            _, child, delta = rule
            yield from visit(child, anchor)
            yield from visit(child, anchor ^ delta)
        else:
            _, left, right, delta = rule
            yield from visit(left, anchor)
            yield from visit(right, anchor ^ delta)

    try:
        for rule, anchor in roots:
            for block in visit(rule, anchor):
                if len(block) > 1 << 16:
                    raise ValueError("grammar expansion chunk exceeds 64 KiB")
                yield block
        if tail:
            yield tail
    finally:
        small_tree.cache_clear()
