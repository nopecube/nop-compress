# SPDX-License-Identifier: GPL-3.0-only
"""Cross-check sparse JPEG DEFLATE records using the standard zlib reader."""

import ctypes
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
import zlib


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
