# SPDX-License-Identifier: GPL-3.0-only
"""NPQ1 stream, independent numerical reference, fallback and malformed data."""
import hashlib
from pathlib import Path
import random
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import nop_archive as ar
import nop_predict as pred
import nop_xor


class PredictorTests(unittest.TestCase):
    def test_short_and_nonpattern_data_decline(self):
        self.assertIsNone(pred.learn(bytes(65536), pred.MIN_SIZE-1))
        self.assertIsNone(pred.learn(random.Random(25).randbytes(65536), 1 << 30))

    def test_wrapping_lanes_and_unaligned_chunk(self):
        for width in pred.WIDTHS:
            with self.subTest(width=width):
                rng = random.Random(852)
                mod = 1 << (width * 8)
                lanes = [tuple(rng.randrange(mod) for _ in range(3)) for _ in range(3)]
                def reference(i):
                    return b''.join(((a+i*b+i*(i-1)//2*c) % mod).to_bytes(width, 'little')
                                    for a,b,c in lanes)
                stride = width*3
                sample = b''.join(reference(i) for i in range(65536//stride+1))
                model = pred.learn(sample, 1 << 30)
                self.assertIsNotNone(model)
                for start in (0, 1 << 20, (1 << 40)-7):
                    row, skip = divmod(start, stride)
                    oracle = b''.join(reference(i) for i in range(row,row+86))[skip:skip+200]
                    self.assertEqual(pred._render(model.model, model.width, start, 200), oracle)
                    with patch.object(pred, "_rows", None):
                        self.assertEqual(pred._render(model.model, model.width, start, 200), oracle)

    def test_archive_sparse_repairs_and_tail(self):
        # Reference sequence computed without the predictor implementation.
        data = bytearray().join(struct.pack('<III', i, (i*i) & 0xffffffff, 7+3*i)
                                for i in range(175000))
        data += b'END'
        for i in [0, 217, (1<<20)-1, 1<<20, 1<<21]:
            data[i] ^= 207
        with TemporaryDirectory() as work:
            source, archive, out = (Path(work)/n for n in ('in', 'a.nop', 'out'))
            source.write_bytes(data)
            ar.pack(source, archive, mode="balanced")
            packed = archive.read_bytes()
            self.assertEqual(packed[14], 13)
            self.assertEqual(packed[19:23], b"NPQ1")
            self.assertLess(len(packed), 256)
            ar.verify(archive)
            ar.unpack(archive, out)
            self.assertEqual(hashlib.sha256(data).digest(), hashlib.sha256(out.read_bytes()).digest())
            broken = bytearray(packed)
            broken[-33] ^= 255
            archive.write_bytes(broken)
            out.unlink()
            with self.assertRaises(ValueError):
                ar.unpack(archive, out)
            self.assertFalse(out.exists())

    def test_corrupt_header_repairs_and_size(self):
        header = pred.HEADER.pack(b'NPQ1', 2, 1, 2) + bytes(6)
        one = pred.PATCH.pack(15, 8)
        two = pred.PATCH.pack(18, 2)
        valid = header+one+two
        for bad in (b'NPQ1', valid+b'!', valid[:-1], header+one+one, header+two+one,
                    header+one+pred.PATCH.pack(pred.MIN_SIZE, 0),
                    valid[:4]+b'\x03'+valid[5:], valid[:5]+b'\x00'+valid[6:],
                    valid[:5]+b'\x81'+valid[6:]):
            with self.assertRaises(ValueError):
                next(nop_xor.expand(bad, pred.MIN_SIZE))
        with self.assertRaises(ValueError):
            next(nop_xor.expand(valid, 1))

    def test_table_overflow_rewinds_before_ordinary_pack(self):
        raw = b'XYZ'*30000 + random.Random(7).randbytes(pred.MIN_SIZE)
        with TemporaryDirectory() as work:
            source, archive, out = (Path(work)/n for n in ('src','a.nop','out'))
            source.write_bytes(raw)
            ar.pack(source, archive, mode='fast')
            ar.unpack(archive, out)
            self.assertEqual(raw, out.read_bytes())
