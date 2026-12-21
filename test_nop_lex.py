# SPDX-License-Identifier: GPL-3.0-only
import hashlib
import lzma
import struct
import unittest

from nop_lex import decode_lex, encode_lex


class LexTests(unittest.TestCase):
    def test_spelling_and_partial_tokens(self):
        data = b"\n".join(
            ("木 %s -0.%s\t0001\r" % (
                hashlib.sha256(str(i).encode()).hexdigest()[:(32, 40, 64)[i % 3]],
                str(i).zfill(i % 70 + 4),
            )).encode() for i in range(400)
        )
        encoded = encode_lex(data)
        self.assertIsNotNone(encoded)
        self.assertEqual(decode_lex(encoded, len(data)), data)
        for broken in (encoded[:3], encoded[:-1], encoded + b"x", b"\0" * 5):
            with self.assertRaises(ValueError):
                decode_lex(broken, len(data))
        for wrong in (0, len(data) + 1, (1 << 20) + 1):
            with self.assertRaises(ValueError):
                decode_lex(encoded, wrong)

    def test_declines(self):
        for data in (b"", b"hello,1234\n" * 1000, b"a" * 6400 + b"\0",
                     b"9" * ((1 << 20) + 1)):
            self.assertIsNone(encode_lex(data))

    def test_malformed_columns(self):
        for body in (b"\x0eABCD", b"\x0e123", b"x1234", b"\x00", b"1" * 50000):
            frame = struct.pack("<I", 1) + lzma.compress(
                body, format=lzma.FORMAT_RAW,
                filters=[{"id": lzma.FILTER_LZMA2, "dict_size": 1 << 20}])
            with self.assertRaises(ValueError):
                decode_lex(frame, 4)

    def test_maximum_block(self):
        data = (b"12345678" * (1 << 17))
        self.assertEqual(decode_lex(encode_lex(data), len(data)), data)
