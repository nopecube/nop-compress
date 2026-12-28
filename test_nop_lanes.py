# SPDX-License-Identifier: GPL-3.0-only
"""Reversible byte lanes, prefix coding and native grouped restore."""
import hashlib
import random
import struct
import unittest
from unittest.mock import patch

import nop_repack
import nop_streamcodec as codec


@unittest.skipUnless(hasattr(nop_repack._native, "encode_stream"), "native Brotli codec not built")
class NativeLanes(unittest.TestCase):
    def roundtrip(self, data, width):
        frame = nop_repack._native.encode_stream(data)
        self.assertIsNotNone(frame)
        self.assertEqual(frame[:5], b"NSB1" + bytes([width]))
        self.assertEqual(hashlib.sha256(codec.decode(frame, len(data))).digest(),
                         hashlib.sha256(data).digest())
        for bad in (frame[:-1], frame + b"x", frame[:4] + b"\x41" + frame[5:],
                    frame[:5] + bytes(4) + frame[9:], frame[:5] + b"\xff"*4 + frame[9:]):
            with self.assertRaises(ValueError):
                codec.decode(bad, len(data))
        with self.assertRaises(ValueError):
            codec.decode(frame, len(data) - 1)
        with self.assertRaises(ValueError):
            codec.decode(frame, (8 << 20) + 1)
        with patch.object(nop_repack, "_native", None), self.assertRaises(ValueError):
            codec.decode(frame, len(data))
        return frame

    def test_arbitrary_stride_partial_record(self):
        rng = random.Random(108)
        raw = b"".join(rng.randbytes(9) + b"ABCD" for _ in range(47000)) + b"tail"
        frame = self.roundtrip(raw, 13)
        self.assertEqual(codec.encode(raw, "balanced", 3), frame)

    def test_line_prefixes_preserve_blank_long_duplicate_and_crlf(self):
        raw = b"".join(b"index/name/%06d\r\n" % n for n in range(42000))
        raw += b"x"*180 + b"\n" + b"x"*180 + b"\n\n\nend\n"
        frame = self.roundtrip(raw, 128)
        self.assertLess(struct.unpack_from("<I", frame, 5)[0], len(raw))
        # Invalid prefix on the first line, and a suffix without a marker.
        for decoded in (b"\x81a", b"\x80x\x82", b"abc", b"\x80\n"):
            bad = decoded * 2000
            payload = nop_repack._native.encode_lane(bad)
            with self.assertRaises(ValueError):
                codec.decode(b"NSB1\x80" + struct.pack("<I", len(bad)) + payload, len(raw))

    def test_maximum_compares_prefix_coding_with_the_plain_stream(self):
        raw = b"".join(b"index/name/%06d\r\n" % n for n in range(42000))
        prefix = nop_repack._native.encode_stream(raw)
        self.assertEqual(prefix[:5], b"NSB1\x80")
        plain = codec._encode_fast(raw, "max", 1)
        best = codec.encode(raw, "max", 1)
        self.assertEqual(best, min((prefix, plain), key=len) if plain else prefix)
        self.assertEqual(codec.decode(best, len(raw)), raw)
        with patch.object(codec, "_get_library", return_value=None):
            self.assertEqual(codec.encode(raw, "max", 1), prefix)
        with patch.object(nop_repack, "_native", None):
            self.assertEqual(codec.encode(raw, "max", 1), plain)
        # A larger optional representation must never displace the plain one.
        if plain:
            with patch.object(nop_repack._native, "encode_stream", return_value=prefix + raw):
                self.assertEqual(codec.encode(raw, "max", 1), plain)

    def test_universal_subtypes_keep_header_padding_and_end_bytes(self):
        rng = random.Random(223)
        table = bytearray(struct.pack(">II", 0xcafebabe, 4))
        pieces = []
        offset = 8192
        for i, cpu in enumerate((0x1000007, 0x1000007, 0x100000c, 0x100000c)):
            body = ((b"\xe8\xff\xff\xff\x00\xe9\0\0\0\xff" + rng.randbytes(107))*4800
                    + rng.randbytes(5+i))
            # An unfiltered E8 followed by an overlapping E8 used to change
            # FE to FF, causing the inverse scan to consume the wrong opcode.
            body = b"\xe8\xe8\xff\xff\xfe\x00" + body
            table.extend(struct.pack(">5I", cpu, i, offset, len(body), 0))
            pieces.append(body+bytes(41))
            offset += len(pieces[-1])
        raw = bytes(table).ljust(8192, b"\xbc") + b"".join(pieces)
        frame = self.roundtrip(raw, 129)
        for pos in [9, 13, 25, 9+len(table)]:
            with self.assertRaises(ValueError):
                codec.decode(frame[:pos]+b"\xff"*4+frame[pos+4:], len(raw))
        # Overlap, invalid counts or non-contiguous families decline to
        # normal lanes, never changing or dropping bytes from the original.
        self.roundtrip(raw[:36]+bytes(4)+raw[40:], 1)

    def test_unfiltered_tar_and_full_stream_consumption(self):
        data = bytearray(b"file data\0" * 80000)
        data[257:263] = b"ustar\0"
        self.roundtrip(bytes(data), 1)
        self.assertIsNone(nop_repack._native.encode_stream(b"small"))
        self.assertIsNone(nop_repack._native.encode_stream(random.Random(97).randbytes(530000)))


if __name__ == "__main__":
    unittest.main()
