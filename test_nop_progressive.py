# SPDX-License-Identifier: GPL-3.0-only
"""Exact preservation and validation of independent progressive AC scans."""
import random
import struct
from functools import lru_cache
import unittest

import nop_repack
import nop_whole


def marker(tag, data):
    return bytes((255, tag)) + struct.pack(">H", len(data) + 2) + data


@lru_cache(maxsize=1)
def progressive_fixture():
    # A grayscale SOF2 frame with 524,288 blocks, a DC scan and two AC
    # bands. The second band uses an EOB run spanning two blocks.
    table = b"\x10\x00\x03" + bytes(14) + b"\x06\x00\x10"
    prefix = (b"\xff\xd8" + marker(219, b"\x00" + b"\x01" * 64) +
              marker(194, struct.pack(">BHHBBBB", 8, 8192, 4096, 1, 1, 17, 0)) +
              marker(196, b"\x00\x01" + bytes(16) + table) +
              marker(218, bytes((1, 1, 0, 0, 0, 0))) + bytes(65536))
    # Huffman code 00, six amplitude bits, then 01 (EOB) or 100
    # (two-block EOB run). Irregular amplitudes discourage plain deflate.
    rng = random.Random(991)
    def scan(count, tail, width):
        symbols = [(v << width) | tail for v in range(64)]
        data = bytearray()
        for _ in range(count // 8):
            x = 0
            for v in rng.randbytes(8):
                x = (x << (8 + width)) | symbols[v & 63]
            data.extend(x.to_bytes(8 + width, "big"))
        return bytes(data).replace(b"\xff", b"\xff\x00")
    ac = scan(524288, 1, 2)
    second = scan(262144, 4, 3)
    return (prefix + marker(218, bytes((1, 1, 0, 1, 5, 0))) + ac +
            marker(218, bytes((1, 1, 0, 6, 63, 0))) + second + b"\xff\xd9tail")


@unittest.skipUnless(hasattr(nop_repack._native, "encode_dct"), "native JPEG codec not built")
class Progressive(unittest.TestCase):
    def test_multiple_scans_are_byte_exact(self):
        raw = progressive_fixture()
        kind, encode = nop_whole.encoder(raw[:4096], len(raw), "hybrid")
        self.assertEqual(kind, nop_whole.JPEG)
        frame = encode(raw, "hybrid", 6)
        self.assertEqual(frame[:5], b"NJP1\x02")
        self.assertEqual(nop_repack.decode(frame, len(raw)), raw)
        self.assertEqual(encode(raw, "hybrid", 1), frame)
        self.assertIsNone(nop_repack._native.encode_dct(raw, len(frame) - 1))
        self.assertIsNone(nop_whole.encoder(raw[:4096], len(raw), "fast"))

    def test_inconsistent_lengths_and_tables(self):
        raw = progressive_fixture()
        frame = nop_repack._native.encode_dct(raw, len(raw))
        start = 17 + struct.unpack_from("<I", frame, 5)[0]
        self.assertEqual(frame[:4], b"NJP1")
        for pos, bad in ((4, b"\x00"), (4, b"\x07"), (5, b"\xff"*4),
                         (9, b"\x01"*4), (13, b"\xff"*4), (17, b"\x00"),
                         (start, bytes(4)), (start+4, b"\x00"), (start+5, b"\x40"),
                         (start+6, b"\x02"), (start+22, b"\x00")):
            with self.subTest(pos=pos), self.assertRaises(ValueError):
                nop_repack.decode(frame[:pos] + bad + frame[pos+len(bad):], len(raw))
        for bad in (frame[:4], frame[:start+10], frame[:-1], frame+b"x"):
            with self.assertRaises(ValueError):
                nop_repack.decode(bad, len(raw))
