# SPDX-License-Identifier: GPL-3.0-only
"""Native method-16 reader parity with the portable implementation."""
import struct
import sys
import unittest
import zlib
from types import SimpleNamespace
from unittest.mock import patch

import nop_font
import nop_repack
from test_nop_font import hinted_font


class FontCodecDispatch(unittest.TestCase):
    def test_coordinate_window_and_legacy_optional_module(self):
        calls = []
        def encode(data, coordinates=False):
            calls.append(coordinates)
            return b"encoded"

        old = SimpleNamespace(encode_lane=lambda data: b"legacy")
        new = SimpleNamespace(encode_lane=encode, decode_font=lambda data, size: None)
        with patch.object(nop_font, "_FAST_LANE", 8):
            with patch.object(nop_repack, "_native", old):
                self.assertEqual(nop_font._compress(b"x" * 20, True, True)[1], b"legacy")
            with patch.object(nop_repack, "_native", new):
                nop_font._compress(b"y" * 20, True)
                nop_font._compress(b"z" * 20, True, True)
        self.assertEqual(calls, [False, True])

    def test_declined_native_decode_uses_portable_reader(self):
        original = hinted_font()
        frame = nop_font.encode(original, "max", 1)
        for module in (None, SimpleNamespace(), SimpleNamespace(decode_font=lambda *args: None)):
            with patch.object(nop_repack, "_native", module):
                self.assertEqual(nop_font.decode(frame, len(original)), original)


@unittest.skipUnless(sys.platform == "darwin" and hasattr(nop_repack._native, "decode_font"),
                     "native font decoder requires the macOS codec")
class NativeFontDecode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = hinted_font()
        cls.start, cls.length, cls.lanes = nop_font._split(cls.source)

    def wire(self, overrides=None, extra=None):
        # Use each codec and force XOR on a small operand lane for coverage.
        fields, data = [], []
        for i, lane in enumerate(self.lanes):
            raw = bytes((overrides or {}).get(i, lane))
            method, payload = 0, b""
            if raw:
                if i == 11:
                    delta = raw[:1] + bytes(x ^ y for x, y in zip(raw, raw[1:]))
                    method, payload = 3, nop_repack._native.encode_lane(delta)
                elif i in (1, 5, 9):
                    method, payload = 1, nop_repack._native.encode_lane(raw)
                elif i in (3, 10):
                    method, payload = 2, zlib.compress(raw)
                else:
                    _, payload = nop_font._compress(raw, False)
            if i == extra:
                payload += b"X"
            fields.extend([len(raw), (method << 30) | len(payload)])
            data.append(payload)
        return struct.pack("<30I", self.start, self.length, *fields) + b"".join(data)

    def test_mixed_lanes_match_portable_and_reject_trailing_bytes(self):
        frame, size = self.wire(), len(self.source)
        decode = nop_repack._native.decode_font
        self.assertEqual(decode(frame, size), self.source)
        with patch.object(nop_repack._native, "decode_font", return_value=None):
            self.assertEqual(nop_font.decode(frame, size), self.source)
        for i in (0, 3, 5, 11):
            self.assertIsNone(decode(self.wire(extra=i), size))
        for bad in (frame[:-1], frame + b"X", b"\xff" * 8 + frame[8:]):
            self.assertIsNone(decode(bad, size))
        self.assertIsNone(decode(frame, 1 + (32 << 20)))
        self.assertIsNone(decode(frame, size - 1))

    def test_invalid_tables_hints_and_glyph_shapes(self):
        def change(i, at, data):
            buf = bytearray(self.lanes[i])
            buf[at:at + len(data)] = data
            return self.wire({i: buf})

        for invalid in (
            change(0, 12, b"loca"),                         # duplicate table tag
            change(0, 20, struct.pack(">I", self.start)),   # head overlaps glyf
            change(0, len(self.lanes[0]) - 8, b"\xff" * 4), # out-of-range offset
            change(3, 0, b"\xff\xff"),                      # instruction overrun
            change(5, 1, b"\xff"),                          # excessive flag run
            change(9, 0, b"\xbb"),                          # missing PUSH operands
        ):
            self.assertIsNone(nop_repack._native.decode_font(invalid, len(self.source)))
            with self.assertRaises(ValueError):
                nop_font.decode(invalid, len(self.source))
