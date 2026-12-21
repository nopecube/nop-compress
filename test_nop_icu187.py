# SPDX-License-Identifier: GPL-3.0-only
"""Lossless NSI2 section hints for well-formed and irregular ResB offsets."""
import struct
import unittest

import nop_repack
from test_nop_icu_planes import fixture


@unittest.skipUnless(hasattr(nop_repack._native, "encode_planes"), "native resource codec not built")
class ResourceSections(unittest.TestCase):
    def test_aligned_sections_and_out_of_range_hints(self):
        native = nop_repack._native
        buf = bytearray(fixture())
        start = 1024
        struct.pack_into("<H", buf, start, 32)
        buf[start + 8] = 0
        buf[start + 36] = 7
        # Word offsets are deliberately not multiples of four. Splitting at
        # the preceding aligned byte preserves the intervening bytes.
        for keys, units, expected in [(35, 259, 3), (35, 33, 1), (35, 0xffffffff, 1),
                                      (8, 259, 3), (35, 36, 2)]:
            with self.subTest(keys=keys, units=units):
                struct.pack_into("<I", buf, start + 40, keys)
                struct.pack_into("<I", buf, start + 60, units)
                raw = bytes(buf)
                wire = native.encode_planes(raw, 4)
                self.assertEqual(wire[:4], b"NSI2")
                counts = struct.unpack_from("<4H", wire, 4)
                self.assertEqual(counts[1], expected)
                if keys == 35 and units == 259:
                    offsets = struct.unpack_from(f"<{sum(counts)}I", wire, 12)
                    self.assertIn(start + 160, offsets)
                    self.assertIn(start + 1056, offsets)
                    self.assertEqual(native.encode_planes(raw, 1), wire)
                self.assertEqual(native.decode_planes(wire, len(raw)), raw)
