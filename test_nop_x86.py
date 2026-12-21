# SPDX-License-Identifier: GPL-3.0-only
"""XZ filter selection inside max blocks, independent of names or headers."""
from concurrent.futures import ThreadPoolExecutor
import lzma
import random
import struct
import unittest

import nop_codec as codec


class X86Tests(unittest.TestCase):
    def test_calls_to_shared_targets_in_a_headerless_block(self):
        data = bytearray(3072)
        for i in range(2400):
            target = 0x123456 if i % 4 else 0x6b
            displacement = struct.pack("<i", target - len(data) - 5)
            data.extend(bytes([0xe8 + i % 2]) + displacement + b"\x90\x84\xc0")
        data = bytes(data) + b"\xe9\x2a"  # Partial instruction at the block boundary
        kind, packed = codec.encode_block(data, "max")
        self.assertEqual(kind, codec.XZ)
        self.assertLess(len(packed), len(lzma.compress(data)))
        self.assertEqual(lzma.decompress(packed), data)
        self.assertEqual(codec.decode_block(kind, packed, len(data)), data)
        with ThreadPoolExecutor(max_workers=2) as pool:
            for spare in (1, 2):
                self.assertEqual(codec.encode_block(data, "max", executor=pool,
                                                    parallel_bzip=spare == 2), (kind, packed))

    def test_false_positive_keeps_the_smaller_unfiltered_candidate(self):
        rng = random.Random(7)
        records = [b"\xe9" + rng.randbytes(3) + b"\x00\x90" for _ in range(1024)]
        data = b"".join(records) * 8
        self.assertTrue(codec._likely_x86(data))
        kind, packed = codec.encode_block(data, "max")
        self.assertLessEqual(len(packed), len(lzma.compress(data)))
        self.assertEqual(codec.decode_block(kind, packed, len(data)), data)
        self.assertFalse(codec._likely_x86(b"\xe8\x00\x00\x00\x00" * 8192))
        self.assertFalse(codec._likely_x86(rng.randbytes(65536)))
