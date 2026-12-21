# SPDX-License-Identifier: GPL-3.0-only
"""Compare exact numeric models against the scalar recurrence on the wire."""
import random
import unittest

import nop_codec as codec


def reference(width, seeds, n):
    mask = (1 << (8 * width)) - 1
    value, step = seeds[:2]
    curve = seeds[2] if len(seeds) == 3 else 0
    raw = bytearray()
    for _ in range(n):
        raw.extend(value.to_bytes(width, "little"))
        value = (value + step) & mask
        step = (step + curve) & mask
    return bytes(raw)


class ExactModelTests(unittest.TestCase):
    def check_model(self, width, seeds, n):
        tail = bytes(range(width - 1))
        raw = reference(width, seeds, n) + tail
        packed = (bytes([width, 1, len(seeds) - 1]) +
                  b"".join(x.to_bytes(width, "little") for x in seeds) + tail)
        self.assertEqual(codec._pack_numeric(raw, (width, 1, [1])), packed)
        self.assertEqual(codec.decode_block(codec.NUMERIC, packed, len(raw)), raw)

    def test_boundaries_and_high_bits(self):
        rng = random.Random(3197)
        for width in (1, 2, 4, 8):
            high = (1 << (width * 8)) - 1
            for seeds in ((high, high), (high, high, high), (0, 0, 1),
                          tuple(rng.randrange(1, high + 1) for _ in range(3))):
                for n in (16, 17, 127, 128, 255, 256, 257, 511, 512, 513, 1543):
                    with self.subTest(width=width, seeds=seeds, n=n):
                        self.check_model(width, seeds, n)

    def test_odd_curve_requires_double_period(self):
        self.check_model(2, (65534, 123, 65533), 2 * 65536 + 23)

    def test_one_incorrect_word_never_accepted(self):
        for index in (16, 255, 256, 511, 512, 999):
            data = bytearray(reference(4, (2, 667, 101), 1000))
            data[4 * index + 3] ^= 128
            raw = bytes(data)
            packed = codec._pack_numeric(raw, (4, 1, [2]))
            self.assertEqual(packed[2], 4)
            self.assertEqual(codec.decode_block(codec.NUMERIC, packed, len(raw)), raw)


class ResidualTests(unittest.TestCase):
    def test_all_bit_widths_and_unaligned_fields(self):
        rng = random.Random(49)
        for width in (1, 2, 4, 8):
            sign = 1 << (8 * width - 1)
            mask = 2 * sign - 1
            for bits in range(8 * width + 1):
                for tag in (3, 4):
                    payload = bytearray([width, 1, tag])
                    value = step = mask
                    first = value.to_bytes(width, "little")
                    raw = bytearray(first)
                    payload.extend(first)
                    if tag == 4:
                        payload.extend(first)
                        value = (value + step) & mask
                        raw.extend(value.to_bytes(width, "little"))
                    for count in (64, 11):
                        low = -sign
                        payload.extend(codec._varint(codec._zigzag(low)))
                        payload.append(bits)
                        packed = 0
                        for i in range(count):
                            x = rng.getrandbits(bits) if i else (1 << bits) - 1
                            packed |= x << (bits * i)
                            step = (x + low + (step if tag == 4 else 0)) & mask
                            value = (value + step) & mask
                            raw.extend(value.to_bytes(width, "little"))
                        payload.extend(packed.to_bytes((count * bits + 7) // 8, "little"))
                    result = codec.decode_block(codec.NUMERIC, bytes(payload), len(raw))
                    self.assertEqual(result, raw, (width, bits, tag))

    def test_invalid_group(self):
        for width in (1, 2, 4, 8):
            head = bytes([width, 1, 3]) + bytes(width)
            maximum = (1 << (8 * width - 1)) - 1
            overflow = bytes(codec._varint(2 * maximum)) + b"\1\1"
            for group in (overflow, b"\0\1\x80", b"\0\1", b"\0", b"\x80\0\0", b"\0\xff"):
                with self.assertRaises(ValueError):
                    codec.decode_block(codec.NUMERIC, head + group, width * 2)


if __name__ == "__main__":
    unittest.main()
