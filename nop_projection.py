# SPDX-License-Identifier: GPL-3.0-only
"""Exact Base64 projections, with shared or self-contained binary assets."""

import base64
import binascii
import struct
import zlib


_BLOCK = 1 << 20
_SLOTS = 32
_MAX_RUNS = 256
_MIN_BINARY = 96
_HEADER = struct.Struct("<BH")  # Literal encoding, number of references
_RUN = struct.Struct("<BIII")  # Direction + slot, literal gap, source offset, binary size
_ALPHABET = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
_SEPARATORS = bytes(int(n not in _ALPHABET) for n in range(256))


def _text_size(n):
    return (n + 2) // 3 * 4


def _sample_text(data):
    # Covers bare Base64 and a data URI continued from the previous block.
    for i in range(8):
        at = i * (len(data) - 64) // 7
        if not data[at:at + 64].translate(None, _ALPHABET):
            return True
    return False


def _runs(data):
    # Search maximal alphabet runs in a byte mask. Separators and any
    # incomplete quartets stay literal in the final representation.
    mask = data.translate(_SEPARATORS)
    minimum = bytes(_text_size(_MIN_BINARY))
    pos = 0
    while (start := mask.find(minimum, pos)) >= 0:
        end = mask.find(b"\1", start + len(minimum))
        if end < 0:
            end = len(data)
        yield start, end
        pos = end


def _aligned(data, start, end):
    extra = (end - start) % 4
    stop = end - extra
    if extra >= 2 and data.startswith(b"=" * (4 - extra), end):
        quartet = data[stop:end + 4 - extra]
        # Strict Base64 decoding alone does not verify zero pad bits.
        if base64.b64encode(base64.b64decode(quartet)) == quartet:
            stop = end + 4 - extra
    return base64.b64decode(data[start:stop])


_ASSET = struct.Struct("<II")  # Literal gap, binary bytes


def fold_embedded(data):
    """Replace complete canonical quartets by bytes, preserving all gaps."""
    if len(data) < 128 or not (_sample_text(data) or b"base64," in data):
        return None
    body = bytearray(2)
    count = pos = 0
    for start, end in _runs(data):
        raw = _aligned(data, start, end)
        body.extend(_ASSET.pack(start - pos, len(raw)))
        body.extend(data[pos:start])
        body.extend(raw)
        pos = start + _text_size(len(raw))
        count += 1
        if count == _MAX_RUNS:
            break
    if not count:
        return None
    body.extend(data[pos:])
    struct.pack_into("<H", body, 0, count)
    return bytes(body)


def expand_embedded(body, size):
    if not 2 <= len(body) <= size <= _BLOCK:
        raise ValueError("Invalid embedded body size")
    count, = struct.unpack_from("<H", body)
    if not 1 <= count <= _MAX_RUNS:
        raise ValueError("Invalid embedded asset count")
    pos = 2
    out = bytearray()
    for _ in range(count):
        if pos + _ASSET.size > len(body):
            raise ValueError("Truncated embedded asset")
        gap, length = _ASSET.unpack_from(body, pos)
        pos += _ASSET.size
        end = pos + gap + length
        if length < _MIN_BINARY or end > len(body) or len(out) + gap + _text_size(length) > size:
            raise ValueError("Invalid embedded asset range")
        out.extend(body[pos:pos + gap])
        out.extend(base64.b64encode(body[pos + gap:end]))
        pos = end
    if len(out) + len(body) - pos != size:
        raise ValueError("Incorrect embedded block size")
    out.extend(body[pos:])
    return bytes(out)


class _Search:
    def __init__(self, blocks):
        self.slots = [(i, block) for i, block in enumerate(blocks)
                      if block is not None and len(block) >= _MIN_BINARY]
        self.budget = 128 * _BLOCK

    def match(self, raw):
        # External files often start at zero. Try all such matches first.
        for slot, block in self.slots:
            if block.startswith(raw):
                return slot, 0, len(raw)
        # Also search inside containers (e.g. GLB) and across block ends.
        anchor = raw[:_MIN_BINARY]
        for slot, block in self.slots:
            if len(block) > self.budget:
                continue
            self.budget -= len(block)
            offset = block.find(anchor)
            if offset < 0:
                continue
            length = min(len(block) - offset, len(raw))
            if block.startswith(raw[:length], offset):
                return slot, offset, length
            # Common image headers can occur more than once in a container.
            if len(block) <= self.budget and len(block) >= len(raw):
                self.budget -= len(block)
                offset = block.find(raw, offset + 1)
                if offset >= 0:
                    return slot, offset, len(raw)
        return None

    def forward(self, data):
        for start, end in _runs(data):
            # A block starting inside a URI can begin anywhere in a quartet.
            for phase in range(4 if start == 0 else 1):
                pos = start + phase
                raw = _aligned(data, pos, end)
                matched = False
                while len(raw) >= _MIN_BINARY:
                    match = self.match(raw)
                    if match is None:
                        # The first anchor can straddle two binary slots.
                        # Try the next if it matches near the start of a slot.
                        if pos < 4 and len(raw) >= 2 * _MIN_BINARY:
                            anchor = raw[_MIN_BINARY:2 * _MIN_BINARY]
                            if any(block.find(anchor, 0, 2 * _MIN_BINARY) >= 0
                                   for _, block in self.slots):
                                pos += _text_size(_MIN_BINARY)
                                raw = raw[_MIN_BINARY:]
                                continue
                        break
                    slot, offset, length = match
                    matched = True
                    if length == len(raw):
                        yield pos, slot, offset, length
                        break
                    # Keep the quartet straddling two binary slots literal.
                    yield pos, slot, offset, length - length % 3
                    pos += _text_size(length)
                    raw = raw[length + (-length % 3):]
                if matched:
                    break

    def inverse(self, data):
        # If text sorted first, look for the complete binary block in it.
        encoded = None
        for slot, block in self.slots:
            if len(block) < _text_size(len(data)) or not _sample_text(block):
                continue
            if encoded is None:
                encoded = base64.b64encode(data)
            offset = block.find(encoded)
            if offset >= 0:
                return _HEADER.pack(0, 1) + _RUN.pack(slot + _SLOTS, 0, offset, len(data))
        return None


def encode_projection(data, blocks):
    """Return a candidate payload or None. All references copy exact bytes."""
    if len(data) < _MIN_BINARY:
        return None
    search = _Search(blocks)
    if not search.slots:
        return None
    instructions = bytearray()
    literals = bytearray()
    end = 0
    if _sample_text(data) or b"base64," in data:
        for pos, slot, offset, length in search.forward(data):
            instructions.extend(_RUN.pack(slot, pos - end, offset, length))
            literals.extend(data[end:pos])
            end = pos + _text_size(length)
            if len(instructions) == _MAX_RUNS * _RUN.size:
                break
    if not instructions:
        return search.inverse(data)
    literals.extend(data[end:])
    compressed = zlib.compress(literals)
    use_zlib = len(compressed) < len(literals)
    header = _HEADER.pack(use_zlib, len(instructions) // _RUN.size)
    return header + instructions + (compressed if use_zlib else literals)


def _parse(payload, size):
    if not 0 < size <= _BLOCK or not _HEADER.size <= len(payload) <= _BLOCK:
        raise ValueError("Invalid projection size")
    encoding, count = _HEADER.unpack_from(payload)
    end = _HEADER.size + count * _RUN.size
    if encoding > 1 or not 1 <= count <= _MAX_RUNS or end > len(payload):
        raise ValueError("Invalid projection header")
    runs = []
    projected = gaps = 0
    for tag, gap, offset, length in _RUN.iter_unpack(payload[_HEADER.size:end]):
        if tag >= 2 * _SLOTS or length == 0:
            raise ValueError("Invalid projection reference")
        source, target = length, _text_size(length)
        if tag >= _SLOTS:
            source, target = target, source
        gaps += gap
        projected += target
        if offset + source > _BLOCK or gaps + projected > size:
            raise ValueError("Projection exceeds block size")
        runs.append((tag, gap, offset, source, target))
    literals = payload[end:]
    expected = size - projected
    if encoding:
        reader = zlib.decompressobj()
        try:
            literals = reader.decompress(literals, expected + 1)
        except zlib.error as exc:
            raise ValueError("Invalid compressed projection literals") from exc
        if not reader.eof or reader.unused_data or reader.unconsumed_tail:
            raise ValueError("Invalid projection literal stream")
    if len(literals) != expected:
        raise ValueError("Invalid projection literal size")
    return runs, literals


def projection_slots(payload, size):
    """Return the history dependencies of a structurally valid payload."""
    runs, _ = _parse(payload, size)
    return {tag % _SLOTS for tag, *_ in runs}


def decode_projection(blocks, payload, size):
    """Reconstruct the declared block using only explicitly referenced slots."""
    runs, literals = _parse(payload, size)
    out = bytearray()
    pos = 0
    for tag, gap, offset, source, target in runs:
        out.extend(literals[pos:pos + gap])
        pos += gap
        try:
            block = blocks[tag % _SLOTS]
        except IndexError as exc:
            raise ValueError("Missing projection base") from exc
        if block is None or offset + source > len(block):
            raise ValueError("Missing or short projection base")
        fragment = block[offset:offset + source]
        if tag < _SLOTS:
            out.extend(base64.b64encode(fragment))
        else:
            try:
                binary = base64.b64decode(fragment, validate=True)
            except binascii.Error as exc:
                raise ValueError("Invalid Base64 projection base") from exc
            if len(binary) != target or base64.b64encode(binary) != fragment:
                raise ValueError("Noncanonical Base64 projection base")
            out.extend(binary)
    out.extend(literals[pos:])
    return bytes(out)
