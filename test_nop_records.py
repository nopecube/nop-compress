# SPDX-License-Identifier: GPL-3.0-only
import bz2
import random
import struct
import unittest

from nop_records import decode_records, encode_records


def tlv(tag, data):
    return struct.pack("<HH", tag, len(data)) + data


def device_log():
    rng = random.Random(127)
    records = bytearray()
    for i in range(4000):
        # Interleaved instrument event types with different binary layouts.
        records.extend(tlv(0x35A1, struct.pack("<IIH", 215731 + i, i * 960, rng.randrange(16))))
        if i % 5 == 0:
            records.extend(tlv(0x0050, struct.pack("<HI", i % 65536, 30000 + rng.randrange(8))))
        if i % 11 == 0:
            records.extend(tlv(0xF000, b""))
    return bytes(records)


class RecordCodecTests(unittest.TestCase):
    def test_interleaved_types_and_unaligned_literal_ends(self):
        raw = b"\xfd" * 13 + device_log() + b"\xfe\xfd\xfc"
        packed = encode_records(raw)
        self.assertIsNotNone(packed)
        self.assertLess(len(packed), len(bz2.compress(raw)))
        self.assertEqual(decode_records(packed, len(raw)), raw)

    def test_plane_width_boundary_and_little_endian_order(self):
        raw = b"".join(tlv(717, bytes([i]) * width)
                       for i in range(60) for width in (0, 1, 255, 256, 257, 700))
        packed = encode_records(raw)
        self.assertEqual(decode_records(packed, len(raw)), raw)

    def test_literal_prefix_limit_and_registry_limit(self):
        rng = random.Random(1)
        self.assertIsNone(encode_records(rng.randbytes(16384)))
        raw = device_log()
        self.assertIsNone(encode_records(raw, "fast"))
        self.assertIsNone(encode_records(raw, "balanced"))
        many = b"".join(tlv(i, b"*") for i in range(300))
        self.assertIsNone(encode_records(raw + many))

    def test_decoder_rejects_bad_framing_counts_and_shape_ids(self):
        raw = device_log()
        packed = encode_records(raw)
        body = bz2.decompress(packed)
        shapes, records, pre, post = struct.unpack_from("<HIII", body)
        ids_position = 14 + 4 * shapes + pre + post
        bad_id = bytearray(body)
        bad_id[ids_position] = shapes
        bad_dictionary = bytearray(body)
        bad_dictionary[14:18] = bad_dictionary[18:22]
        too_many = struct.pack("<HIII", shapes, records + len(raw), pre, post) + body[14:]
        for malformed in (packed[:-1], packed + b"!", bz2.compress(bad_id),
                          bz2.compress(bad_dictionary), bz2.compress(too_many),
                          bz2.compress(body + b"junk"), bz2.compress(body[:12])):
            with self.assertRaises(ValueError):
                decode_records(malformed, len(raw))
        for size in (-1, len(raw) - 1, len(raw) + 1, (1 << 20) + 1):
            with self.assertRaises(ValueError):
                decode_records(packed, size)


if __name__ == "__main__":
    unittest.main()
