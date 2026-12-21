# SPDX-License-Identifier: GPL-3.0-only
"""Cross-representation matching and strict projection framing."""
import base64
import random
import struct
import unittest
import zlib

from nop_projection import decode_projection, encode_projection, projection_slots


class ProjectionTests(unittest.TestCase):
    def check_projection(self, slots, data, used):
        payload = encode_projection(data, slots)
        self.assertIsNotNone(payload)
        self.assertEqual(projection_slots(payload, len(data)), used)
        self.assertEqual(decode_projection(slots, payload, len(data)), data)
        return payload

    def test_multiple_resources_and_nonzero_container_offsets(self):
        rng = random.Random(16)
        a, b = rng.randbytes(1027), rng.randbytes(992)
        text = (b"<body>" * 250 + b'data:image/png;base64,' + base64.b64encode(a) +
                b'\n<img src="data:image/jpeg;base64,' + base64.b64encode(b) + b'">')
        payload = self.check_projection([None, a, b], text, {1, 2})
        self.assertLess(len(payload), 160)
        self.check_projection([b"header" + a + b"gap" + b + b"tail"], text, {0})
        for binary in (a, b):
            self.assertEqual(len(self.check_projection([text], binary, {0})), 16)

    def test_both_binary_and_text_block_boundaries(self):
        # Use a smaller multiple of four to visit every phase cheaply.
        block = 4096
        data = random.Random(86).randbytes(5 * block + 43)
        slots = [data[i:i + block] for i in range(0, len(data), block)]
        for phase in range(4):
            encoded = b" " * phase + b"data:base64," + base64.b64encode(data) + b"<end>"
            for i in range(0, len(encoded), block):
                chunk = encoded[i:i + block]
                with self.subTest(phase=phase, start=i):
                    payload = encode_projection(chunk, slots)
                    self.assertIsNotNone(payload)
                    self.assertLess(len(payload), 256)
                    self.assertEqual(decode_projection(slots, payload, len(chunk)), chunk)

    def test_noncanonical_padding_and_nonmatches(self):
        data = random.Random(71).randbytes(300) + b"\0"
        # AB== decodes to zero but canonical Base64 would spell it AA==.
        encoded = base64.b64encode(data)[:-4] + b"AB=="
        self.check_projection([data], encoded, {0})
        self.assertIsNone(encode_projection(data, [encoded]))
        self.assertIsNone(encode_projection(encoded, [None]))
        self.assertIsNone(encode_projection(b"unrelated" * 100, [data]))
        with self.assertRaises(ValueError):
            decode_projection([encoded], struct.pack("<BHBIII", 0, 1, 32, 0, 0, len(data)), len(data))

    def test_payload_validation_and_bounded_inflate(self):
        def frame(tag=0, gap=0, offset=0, length=3, encoding=0):
            return struct.pack("<BHBIII", encoding, 1, tag, gap, offset, length)

        base = [b"abc"]
        self.assertEqual(decode_projection(base, frame(), 4), b"YWJj")
        for payload in (b"", b"\0\0\0", frame(64), frame(gap=1), frame(offset=1 << 20),
                        frame(length=0), frame(length=4), frame(encoding=2), frame() + b"x",
                        frame()[:-1], frame(encoding=1) + zlib.compress(b"x" * 10000),
                        frame(encoding=1) + zlib.compress(b"") + b"end"):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                projection_slots(payload, 4)
            with self.assertRaises(ValueError):
                decode_projection(base, payload, 4)
        for slots in ([None], [], [b"ab"]):
            with self.assertRaises(ValueError):
                decode_projection(slots, frame(), 4)

    def test_reference_count_cap_leaves_exact_tail(self):
        source = random.Random(5).randbytes(128)
        text = (base64.b64encode(source) + b",") * 300
        payload = self.check_projection([source], text, {0})
        self.assertEqual(struct.unpack_from("<H", payload, 1)[0], 256)
