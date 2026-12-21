# SPDX-License-Identifier: GPL-3.0-only
"""The NSI2 permutation must reconstruct arbitrary ICU byte layouts exactly."""
import hashlib
import random
import struct
import unittest
from unittest.mock import patch

import nop_repack
import nop_streamcodec as codec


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
