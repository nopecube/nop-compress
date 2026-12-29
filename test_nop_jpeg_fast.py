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
""", encoding="ascii")
        library = base / "jpeg.so"
        subprocess.run(["cc", "-std=c99", "-O2", "-fPIC", "-shared", "-I",
                        str(Path(__file__).resolve().parent), driver, "-o", library], check=True)
        cls.pack = ctypes.CDLL(str(library)).pack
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

    def test_stored_blocks_and_entropy_data(self):
        rng = random.Random(131)
        for size in (65534, 65535, 65536, 131070, 131071, 488177):
            data = (rng.randbytes(size) + b"\xff\x00\xaa\x00\xbb" * 900 +
                    rng.randbytes(size))
            self.assertTrue(self.check(data))
        self.assertTrue(self.check(bytes(1 << 20)))
        for data in (b"", bytes(255), bytes((1 << 20) + 1), rng.randbytes(1 << 20)):
            self.assertFalse(self.check(data))
