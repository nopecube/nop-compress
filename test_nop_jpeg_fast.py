# SPDX-License-Identifier: GPL-3.0-only
"""Cross-check JPEG run coding and escape removal with portable readers."""

import ctypes
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

from nop_codec import JPEG_ESCAPES, decode_block


class EscapeRecords(unittest.TestCase):
    def test_marker_exceptions_and_invalid_extents(self):
        prefix = b"\xff\xd8\xff\xe1"
        compact = prefix + b"\xff\x00abc" * 300 + b"\xff"
        expected = prefix + b"\xff\x00\x00abc" * 300 + b"\xff"
        header = struct.pack("<4sIHIII", b"NJE1", len(compact), 3, 0, 2, len(compact)-1)
        packed = zlib.compress(compact)
        for body in (compact, packed):
            self.assertEqual(decode_block(JPEG_ESCAPES, header + body, len(expected)), expected)
        for bad in (b"", header, header + packed[:-1], header + packed + b".",
                    header + zlib.compress(compact + b"a"), header + compact + b"!",
                    b"XXX1" + header[4:] + packed, header[:8] + b"\xff\xff" + packed,
                    header[:4] + struct.pack("<I", 1 << 31) + header[8:] + packed):
            with self.assertRaises(ValueError):
                decode_block(JPEG_ESCAPES, bad, len(expected))
        for offsets in ((0, 0, 2), (2, 0, 3), (0, 1, 2), (0, 2, 4), (0, 2, len(compact))):
            with self.assertRaises(ValueError):
                decode_block(JPEG_ESCAPES, header[:10] + struct.pack("<III", *offsets)
                             + packed, len(expected))
        for n in (len(expected)-1, len(expected)+1):
            with self.assertRaises(ValueError):
                decode_block(JPEG_ESCAPES, header + packed, n)


@unittest.skipUnless(sys.platform != "win32" and shutil.which("cc"), "requires a Unix C compiler")
class FastJpeg(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        base = Path(folder.name)
        driver = base / "jpeg.c"
        driver.write_text("""
#include "nop_jpeg_fast.h"
size_t pack(const uint8_t *src, size_t n, uint8_t *out) {
    return nop_jpeg_fast_deflate(src, n, out);
}
size_t escapes(const uint8_t *src, size_t n, uint8_t *out) {
    return nop_jpeg_escape_pack(src, n, out);
}
uint32_t checksum(const uint8_t *src, size_t n) {
    return nop_jpeg_adler(src, n);
}
""", encoding="ascii")
        library = base / "jpeg.so"
        subprocess.run(["cc", "-std=c99", "-O2", "-fPIC", "-shared", "-I",
                        str(Path(__file__).resolve().parent), driver,
                        *(["-lz"] if sys.platform == "darwin" else []), "-o", library], check=True)
        native = ctypes.CDLL(str(library))
        cls.checksum = native.checksum
        cls.checksum.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        cls.checksum.restype = ctypes.c_uint32
        cls.pack = native.pack
        cls.pack.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p]
        cls.pack.restype = ctypes.c_size_t
        cls.escapes = native.escapes
        cls.escapes.argtypes = cls.pack.argtypes
        cls.escapes.restype = cls.pack.restype

    def test_escape_map_boundaries_and_incompressible_fallback(self):
        rng = random.Random(5183)
        for n in (4096, 65535, 65536, 65537, (1 << 20)-1, 1 << 20):
            for k in (0, 1, 15, 16, 31, 32, 63, 64, 65):
                data = (b"A" * k + b"\xff\xd9\xff\xff\x00" + b"\xff\x00" * 900
                        + rng.randbytes(n-k-1806).replace(b"\xff", b"\x7f") + b"\xff")
                out = ctypes.create_string_buffer(n + 32)
                stored = self.escapes(data, n, out)
                self.assertGreater(stored, 0)
                self.assertLess(stored, n)
                self.assertEqual(out.raw[n:], bytes(32))
                self.assertEqual(decode_block(JPEG_ESCAPES, out.raw[:stored], n), data)
        for data in (b"\xff\x00" * 2047, b"\xff" * 4096, rng.randbytes(65536),
                     b"\xff\x00" * 3000 + b"\xff\xd1" * 1025, b"\xff" * ((1 << 20)+1)):
            out = ctypes.create_string_buffer(len(data) + 32)
            self.assertEqual(self.escapes(data, len(data), out), 0)
            self.assertEqual(out.raw[len(data):], bytes(32))

    def check(self, data):
        out = ctypes.create_string_buffer(len(data) + 16)
        size = self.pack(data, len(data), out)
        self.assertEqual(out.raw[len(data):], bytes(16))
        if size:
            self.assertLessEqual(size + 128, len(data))
            dec = zlib.decompressobj()
            self.assertEqual(dec.decompress(out.raw[:size]), data)
            self.assertTrue(dec.eof)
            self.assertEqual(dec.unused_data, b"")
        return size

    def test_adler_matches_zlib_at_vector_and_modulus_boundaries(self):
        rng = random.Random(943)
        for n in (0, 1, 63, 64, 65, 5503, 5504, 5505, 11008, 11071, 1 << 20):
            for data in (bytes(n), b"\xff" * n, rng.randbytes(n)):
                self.assertEqual(self.checksum(data, n), zlib.adler32(data))

    def test_all_short_periods_and_length_boundaries(self):
        rng = random.Random(83)
        for period in range(1, 33):
            pattern = bytes(range(period))
            repeated = pattern * 3000
            for size in (28, 34, 35, 66, 67, 114, 115, 130, 131, 193, 226, 227,
                         257, 258, 259, 260, 261, 516, 517, 518, 1024):
                data = (b"\xff\xd8" + rng.randbytes(122) + repeated[:size + period] +
                        b"\xfe" + rng.randbytes(80) + repeated[:1024] + b"\xff\xd9")
                self.assertTrue(self.check(data))

    def test_clusters_of_short_matches_after_a_long_run(self):
        rng = random.Random(128)
        cluster = b"".join(rng.randbytes(33) + b"abc" * 9 for _ in range(160))
        for gap in (0, 65535, 65536, 131073):
            data = bytes(2048) + cluster + rng.randbytes(gap) + bytes(256) + cluster
            size = self.check(data)
            self.assertGreater(size, 0)
            # The short runs should contribute beyond the two solid spans.
            self.assertGreater(len(data) - size, 2048 + 256 + 3000)

    @unittest.skipUnless(sys.platform == "darwin", "uses system zlib on macOS")
    def test_skewed_prefix_and_stored_or_periodic_tail(self):
        rng = random.Random(114)
        for n in (32768, 65536):
            prefix = b"\xff\xd8\xff" + bytes(x & 31 for x in rng.randbytes(n - 3))
            for tail in (b"", b"abcd" * 700, rng.randbytes(65535), rng.randbytes(65536)):
                data = prefix + tail
                size = self.check(data)
                self.assertGreater(size, 0)
                self.assertGreater(len(data) - size, n // 10)
        # Misleading samples must fall back safely when the full block is noisy.
        noisy = bytearray(rng.randbytes(65536))
        for i in range(0, len(noisy), 1024):
            noisy[i:i+32] = bytes(x & 31 for x in noisy[i:i+32])
        self.assertEqual(self.check(bytes(noisy)), 0)

    def test_stored_blocks_and_entropy_data(self):
        rng = random.Random(131)
        for size in (65534, 65535, 65536, 131070, 131071, 488177):
            data = (rng.randbytes(size) + b"\xff\x00\xaa\x00\xbb" * 900 +
                    rng.randbytes(size))
            self.assertTrue(self.check(data))
        self.assertTrue(self.check(bytes(1 << 20)))
        for data in (b"", bytes(255), bytes((1 << 20) + 1), rng.randbytes(1 << 20)):
            self.assertFalse(self.check(data))
