# SPDX-License-Identifier: GPL-3.0-only
"""Byte-exact sequential JPEG restoration across AC and strip boundaries."""
from __future__ import annotations

import hashlib
import struct
import unittest

import nop_repack


def mixed_coefficients_jpeg() -> bytes:
    """Create legal interleaved scans without requiring any external image library."""
    def marker(tag: int, payload: bytes) -> bytes:
        return bytes((255, tag)) + struct.pack(">H", len(payload) + 2) + payload

    # DC is always zero. The five 3-bit AC codes represent EOB, +/-1,
    # 8-bit amplitudes, a 16-zero run and 14 zeros followed by +/-1.
    dc = bytes([0, 1]) + bytes(15) + bytes([0])
    ac = bytes([16, 0, 0, 5]) + bytes(13) + bytes([0, 1, 8, 240, 225])
    components = bytes.fromhex("01 11 00 02 11 00 03 11 00")
    frame = struct.pack(">BHHB", 8, 1536, 2048, 3) + components
    header = (b"\xff\xd8" + marker(219, bytes(1) + bytes([1]) * 64) +
              marker(192, frame) + marker(196, dc + ac) +
              marker(218, bytes.fromhex("03 01 00 02 00 03 00 00 3f 00")))
    patterns = (
        "0" + "000",                         # empty block
        "0" + "0011" * 63,                   # last coefficient, no EOB
        "0" + "011" * 3 + "1000",            # final -1 after 62 zeros
        "0" + "01011111111" * 4 + "000",     # +255, outside signed byte
        "0" + "01000000000" * 4 + "000",     # -255
        "0" + "0010" * 16 + "011" + "000",  # extra zero run before EOB
    )
    # Whole rows end on byte boundaries, including any FF 00 stuffing.
    row = "".join(patterns) * (3 * (2048 // 8) // len(patterns))
    encoded = int(row, 2).to_bytes(len(row) // 8, "big").replace(b"\xff", b"\xff\0")
    return header + encoded * (1536 // 8) + b"\xff\xd9tail"


@unittest.skipUnless(nop_repack._native is not None, "native JPEG codec not built")
class SequentialJpegTests(unittest.TestCase):
    def test_end_of_block_and_wide_coefficients(self):
        data = mixed_coefficients_jpeg()
        packed = nop_repack.encode(data, "balanced", 6)
        self.assertTrue(packed.startswith(b"NJS2"))
        self.assertEqual(nop_repack.encode(data, "balanced", 1), packed)
        restored = nop_repack.decode(packed, len(data))
        self.assertEqual(hashlib.sha256(restored).digest(), hashlib.sha256(data).digest())
        self.assertEqual(restored, data)
