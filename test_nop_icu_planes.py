# SPDX-License-Identifier: GPL-3.0-only
"""The NSI2 permutation must reconstruct arbitrary ICU byte layouts exactly."""
import hashlib
import random
import struct
import unittest
from unittest.mock import patch

import nop_repack
import nop_streamcodec as codec
import nop_whole


def fixture():
    # The names, offsets and resource kinds are intentionally in different
    # orders. Two aliases share one offset and the final range has noisy data.
    rng = random.Random(186)
    buf = bytearray(16 << 20)
    buf[:2] = struct.pack("<H", 32)
    buf[2:4] = b"\xda\x27"
    buf[12:16] = b"CmnD"
    resources = [(5 << 20, b"cnvt"), (1024, b"ResB"), (13 << 20, b"Dict"),
                 (12 << 20, b"Othr"), (5 << 20, b"cnvt")]
    struct.pack_into("<I", buf, 32, len(resources))
    for i, (start, kind) in enumerate(resources):
        name = 128 + 16 * i
        buf[name:name+7] = b"group/%d" % i
        struct.pack_into("<II", buf, 36 + 8*i, name - 32, start - 32)
        buf[start+2:start+4] = b"\xda\x27"
        buf[start+12:start+16] = kind
        buf[start+16:start+8208] = rng.randbytes(8192)
    buf[-(2 << 20):] = rng.randbytes(2 << 20)
    return bytes(buf)


@unittest.skipUnless(hasattr(nop_repack._native, "encode_planes"), "native resource codec not built")
class ResourcePlanes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = fixture()
        cls.wire = codec.encode(cls.raw, "balanced", 4)

    def test_offsets_aliases_and_padding(self):
        self.assertEqual(self.wire[:4], b"NSI2")
        self.assertEqual(struct.unpack_from("<4H", self.wire, 4), (2, 1, 1, 1))
        self.assertEqual(nop_repack._native.encode_planes(self.raw, 1), self.wire)
        self.assertEqual(hashlib.sha256(codec.decode(self.wire, len(self.raw))).digest(),
                         hashlib.sha256(self.raw).digest())

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_fast"),
                         "fast native resource codec not built")
    def test_fast_planes_preserve_aliases_and_full_file_hash(self):
        sample = self.raw[:codec.SAMPLE_SIZE]
        size = len(self.raw)
        kind, encode = nop_whole.encoder(sample, size, "fast")
        self.assertEqual(kind, nop_whole.STREAM)
        fast = nop_repack._native.encode_stream_fast
        frame = encode(self.raw, "fast", 4)
        self.assertEqual(frame, fast(self.raw, 1))
        self.assertEqual(frame[:4], b"NSI2")
        self.assertEqual(struct.unpack_from("<4H", frame, 4), (2, 1, 1, 1))
        self.assertLess(len(frame), size)
        self.assertEqual(hashlib.sha256(codec.decode(frame, size)).digest(),
                         hashlib.sha256(self.raw).digest())
        with patch.object(nop_repack, "_native", None):
            self.assertIsNone(nop_whole.encoder(sample, size, "fast"))
        for bad in (frame[:-1], frame + b"x"):
            with self.assertRaises(ValueError):
                codec.decode(bad, size)
        self.assertIsNone(fast(self.raw, 0))
        self.assertIsNone(fast(self.raw[:-1], 4))
        invalid = self.raw[:40] + bytes(4) + self.raw[44:]
        self.assertIsNone(fast(invalid, 4))

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_fast"),
                         "fast native resource codec not built")
    def test_record_splits_and_partial_last_lane_are_deterministic(self):
        # Place nonzero bytes across worker boundaries, including the last
        # partial job. Both physical order and plane order differ here.
        data = bytearray(self.raw)
        data.extend(bytes(range(48)))
        for i in range(1 << 20, len(self.raw), 1 << 20):
            data[i-16:i+16] = bytes(range(32))
        raw = bytes(data)
        fast = nop_repack._native.encode_stream_fast
        wire = fast(raw, 1)
        self.assertEqual(wire[:4], b"NSI2")
        self.assertEqual(fast(raw, 8), wire)
        self.assertEqual(codec.decode(wire, len(raw)), raw)

    def test_reject_bad_permutation_truncation_and_trailing_data(self):
        wire = self.wire
        def replace(pos, value):
            return wire[:pos] + struct.pack("<I", value) + wire[pos+4:]
        for bad in (wire[:10], wire[:-1], wire+b"x", replace(4, 0xffffffff),
                    replace(12, 16), replace(16, 0), replace(16, 33), replace(20, len(self.raw)),
                    replace(32, 0xffffffff), replace(32, 0)):
            with self.assertRaises(ValueError):
                codec.decode(bad, len(self.raw))
        for size in (len(self.raw)-1, len(self.raw)+16, (64 << 20)+1):
            with self.assertRaises(ValueError):
                codec.decode(wire, size)
        with patch.object(nop_repack, "_native", None), self.assertRaises(ValueError):
            codec.decode(wire, len(self.raw))

    def test_non_package_and_invalid_toc_fall_back(self):
        for pos, value in [(2, 0), (8, 1), (12, 0), (32, 0xffff), (36, 0xffffffff),
                           (40, 0), (40, 0x12345)]:
            raw = bytearray(self.raw)
            struct.pack_into("<I", raw, pos, value)
            self.assertIsNone(nop_repack._native.encode_planes(bytes(raw), 4))
