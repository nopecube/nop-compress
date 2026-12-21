# SPDX-License-Identifier: GPL-3.0-only
import bz2
import lzma
import random
import struct
import unittest
import zlib
from unittest.mock import patch

import nop_codec as codec


class BlockCodecTests(unittest.TestCase):
    def check_roundtrip(self, data, mode="balanced"):
        kind, payload = codec.encode_block(data, mode)
        self.assertLessEqual(len(payload), len(data))
        self.assertEqual(codec.decode_block(kind, payload, len(data)), data)
        return kind, payload

    def test_noise_empty_tiny_and_boundary(self):
        rng = random.Random(157)
        for mode in ("fast", "balanced", "max"):
            for n in (0, 1, 8, 63, 64, 257, 8191):
                with self.subTest(mode=mode, n=n):
                    self.check_roundtrip(rng.randbytes(n), mode)
        self.check_roundtrip(rng.randbytes(codec.MAX_BLOCK), "fast")
        with self.assertRaises(ValueError):
            codec.encode_block(bytes(codec.MAX_BLOCK + 1))
        with self.assertRaises(ValueError):
            codec.encode_block(b"x", "unknown")

    def test_period_with_partial_final_repeat(self):
        data = b"xY\x00\x14" * 784 + b"xY"
        self.assertEqual(self.check_roundtrip(data), (codec.PERIOD, data[:4]))
        self.check_roundtrip(data + b"end")

    def test_noisy_interleaved_integer_series(self):
        rng = random.Random(91)
        data = b"".join(struct.pack("<II", (4294967275 + 457 * i) & 0xFFFFFFFF,
                                    (935 * i + rng.randrange(4)) & 0xFFFFFFFF)
                        for i in range(4096)) + b"xy"
        kind, packed = self.check_roundtrip(data)
        self.assertIn(kind, (codec.NUMERIC, codec.NUMERIC_DEFLATE, codec.PLANES))
        self.assertLess(3 * len(packed), len(zlib.compress(data, 9)))

    def test_numeric_layout_matrix_and_modular_wraparound(self):
        rng = random.Random(93)
        for width in (1, 2, 4, 8):
            mask = (1 << (8 * width)) - 1
            for channels in (1, 2, 3, 4, 8):
                words = []
                for i in range(513):
                    for lane in range(channels):
                        value = (mask - 7, i * 17, i * i * 1781,
                                 (i * 67 + rng.randrange(7)), rng.getrandbits(8 * width))[lane % 5]
                        words.append((value & mask).to_bytes(width, "little"))
                data = b"".join(words) + bytes(range(width - 1))
                for order in (1, 2):
                    plan = (width, channels, [order] * channels)
                    packed = codec._pack_numeric(data, plan)
                    self.assertEqual(codec._unpack_numeric(packed, len(data)), data)

    def test_residual_planes_layout_and_tail(self):
        rng = random.Random(94)
        for width in (1, 2, 4, 8):
            for channels in (1, 2, 3, 4, 8):
                for count in (channels, channels * 33 + 1):
                    for tail in range(width):
                        data = rng.randbytes(width * count + tail)
                        packed = codec._pack_planes(data, width, channels)
                        self.assertEqual(codec.decode_block(codec.PLANES, packed, len(data)), data)
        for body, raw_size in ((b"\1\1", 0), (b"\3\1xyz", 3),
                               (b"\4\4xyz", 3), (b"\1\1xyz", 2)):
            with self.assertRaises(ValueError):
                codec.decode_block(codec.PLANES, bz2.compress(body), raw_size)

    def test_delimited_rows_with_noncanonical_numbers_and_crlf(self):
        rows = ["stamp,x,station,y", *(
            f"{999913 * i},{i:07d},{'a' if i % 3 else 'b'},{-43 * i}"
            for i in range(2048))]
        for delim in (",", "|", ";", "\t", " "):
            for ending in ("\r\n", "\n"):
                text = ending.join(rows).replace(",", delim)
                data = text.encode("ascii")[2:-3]
                kind, packed = self.check_roundtrip(data)
                self.assertEqual(kind, codec.TABLE)
                self.assertLess(len(packed), len(zlib.compress(data, 9)))
        self.check_roundtrip(b"X\n" + b"1,2,3\n" * 50 + b"new,mixed,count,4\n" +
                             b"5,6,7\n" * 17)

    def test_reject_incorrect_or_trailing_generic_streams(self):
        data = b"abcdef" * 1024
        for kind, pack in ((codec.DEFLATE, zlib.compress), (codec.XZ, lzma.compress),
                           (codec.BZIP2, bz2.compress)):
            packed = pack(data)
            self.assertEqual(codec.decode_block(kind, packed, len(data)), data)
            for raw_size, content in ((len(data), packed[:-1]), (len(data), packed + b"!"),
                                      (len(data) - 1, packed), (len(data) + 1, packed)):
                with self.subTest(kind=kind, raw_size=raw_size):
                    with self.assertRaises(ValueError):
                        codec.decode_block(kind, content, raw_size)

    def test_bounded_bzip_matches_stream_and_drops_losing_candidate(self):
        data = (b"font table names and glyph metrics\x00" * 4096) + bytes(range(256))
        expected = bz2.compress(data)
        self.assertEqual(codec._bounded_bzip(data, len(expected)), expected)
        self.assertIsNone(codec._bounded_bzip(data, len(expected) - 1))

    def test_balanced_xz1_is_gated_and_roundtrips(self):
        data = b"".join(
            f"glyph {i:05d}: Arial Unicode sample name and metrics {i % 47}\n".encode()
            for i in range(6000)
        )
        with patch.object(codec, "_bounded_xz", wraps=codec._bounded_xz) as xz:
            kind, payload = codec.encode_block(data, "balanced")
            self.assertTrue(any(call.kwargs.get("preset") == 1 for call in xz.call_args_list))
        self.assertEqual(codec.decode_block(kind, payload, len(data)), data)

        noise = random.Random(812).randbytes(256 << 10)
        with patch.object(codec, "_bounded_xz", wraps=codec._bounded_xz) as xz:
            codec.encode_block(noise, "balanced")
            xz.assert_not_called()
        with patch.object(codec, "_bounded_xz", wraps=codec._bounded_xz) as xz:
            codec.encode_block(data[:64 << 10], "balanced")
            xz.assert_not_called()
        with patch.object(codec, "_bounded_xz", wraps=codec._bounded_xz) as xz:
            codec.encode_block(data, "balanced", compatible=True)
            xz.assert_not_called()

    def test_invalid_metadata_and_bounds(self):
        for kind, payload, raw_size in (
            (codec.RAW, b"x", 0), (255, b"", 0),
            (codec.RAW, b"", codec.MAX_BLOCK + 1), (codec.PERIOD, b"", 16),
            (codec.NUMERIC, bytes([4, 8]), 8),
            (codec.NUMERIC, bytes([1, 1, 3, 0, 0, 9]), 8),
            (codec.NUMERIC, bytes([1, 1, 3, 0, 0, 1, 254]), 2),
            (codec.NUMERIC, bytes([1, 1, 3, 0, 255, 2]), 16),
            (codec.NUMERIC, bytes([1, 1, 0, 0, 5]), 16),
            (codec.NUMERIC_DEFLATE, zlib.compress(bytes(9000)), 12),
            (codec.TABLE, zlib.compress(bytes(42)), 20),
        ):
            with self.subTest(kind=kind, raw_size=raw_size):
                with self.assertRaises(ValueError):
                    codec.decode_block(kind, payload, raw_size)

    def test_table_output_budget(self):
        impossible = struct.pack("<BBIII", ord(","), 32, 2048, 1, 1)
        with self.assertRaisesRegex(ValueError, "table dimensions"):
            codec.decode_block(codec.TABLE, zlib.compress(impossible), 64)
        raw = b"\n".join(f"{10**13 + i},{10**12 - i}".encode() for i in range(150))
        packed = codec._pack_table(raw, 6)
        self.assertEqual(codec.decode_block(codec.TABLE, packed, len(raw)), raw)
        with self.assertRaisesRegex(ValueError, "fields exceed"):
            codec.decode_block(codec.TABLE, packed, len(raw) - 100)


if __name__ == "__main__":
    unittest.main()
