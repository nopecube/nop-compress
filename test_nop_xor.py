# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the bounded per-member XOR grammar API."""
import hashlib
import random
import struct
import unittest
import zlib
from pathlib import Path
import nop_xor


HERE = Path(__file__).resolve().parent
TILE = nop_xor.TILE
BLOCK = nop_xor.MAX_PAYLOAD
TOTAL_GIB = 1 << 30
MASK_COEFFICIENTS = tuple(
    (0x9e3779b9 * (i + 1) ^ (0x7f4a7c15 + i * 0x6a09e667)) & 0xffffffff
    for i in range(22)
)
WORD_COEFFICIENTS = (0x10203041, 0x01020408, 0x88776655,
                     0xa5a5a5a5, 0x13579bdf, 0x2468ace0)


def xor_tile(tile, mask):
    return nop_xor._xor_tile(tile, mask)


def xor_basis(index, coefficients):
    value = 0
    bit = 0
    while index:
        if index & 1:
            value ^= coefficients[bit]
        index >>= 1
        bit += 1
    return value


def affine_tile():
    return struct.pack("<64I", *(xor_basis(i, WORD_COEFFICIENTS) for i in range(64)))


BASE_TILE = affine_tile()


def make_block_pattern():
    # A 1 MiB NOP block: each tile has the same six-coefficient affine leaf,
    # while a 22-bit XOR mask changes per tile across a 1 GiB member.
    return b"".join(xor_tile(BASE_TILE, xor_basis(i, MASK_COEFFICIENTS[:12]))
                    for i in range(BLOCK // TILE))


BLOCK_PATTERN = make_block_pattern()


def masked_block(block_index):
    outer_mask = xor_basis(block_index, MASK_COEFFICIENTS[12:])
    return nop_xor._xor_bytes(BLOCK_PATTERN, outer_mask)


def make_masked(size, start_tile=0):
    out = bytearray()
    for tile_index in range(start_tile, start_tile + size // TILE):
        mask = xor_basis(tile_index, MASK_COEFFICIENTS)
        out.extend(xor_tile(BASE_TILE, mask))
    out.extend(BASE_TILE[:size % TILE])
    return bytes(out)


def encode(raw, chunk=65536):
    grammar = nop_xor.Grammar()
    for pos in range(0, len(raw), chunk):
        grammar.feed(raw[pos:pos + chunk])
    return grammar.encode(len(raw))


class XorGrammarTests(unittest.TestCase):
    def roundtrip(self, raw, payload):
        chunks = list(nop_xor.expand(payload, len(raw)))
        self.assertTrue(all(0 < len(chunk) <= nop_xor.CHUNK for chunk in chunks))
        recovered = b"".join(chunks)
        self.assertEqual(len(recovered), len(raw))
        self.assertEqual(recovered, raw)
        self.assertEqual(zlib.crc32(recovered), zlib.crc32(raw))
        return recovered

    def test_vdc_affine_leaf_and_double_rules(self):
        raw = masked_block(0)
        self.assertTrue(nop_xor.candidate(raw, BLOCK))
        grammar = nop_xor.Grammar()
        for pos in range(0, len(raw), 32768):
            grammar.feed(raw[pos:pos + 32768])
        payload = grammar.encode(len(raw))
        self.assertIsNotNone(payload)
        self.assertLess(len(payload), len(raw))
        self.assertLessEqual(len(payload), nop_xor.MAX_PAYLOAD)
        rules, _, _, _ = nop_xor._parse(payload, len(raw))
        tags = [rule[0] for rule in rules]
        self.assertIn("A", tags)
        self.assertIn("D", tags)
        self.roundtrip(raw, payload)

    def test_masked_one_gib_member_exact_stream_roundtrip(self):
        first = masked_block(0)
        self.assertTrue(nop_xor.candidate(first, TOTAL_GIB))
        grammar = nop_xor.Grammar()
        input_sha = hashlib.sha256()
        input_crc = 0
        block_count = TOTAL_GIB // BLOCK
        for block_index in range(block_count):
            block = masked_block(block_index)
            grammar.feed(block)
            input_sha.update(block)
            input_crc = zlib.crc32(block, input_crc)
        payload = grammar.encode(TOTAL_GIB)
        self.assertIsNotNone(payload)
        self.assertLess(len(payload), nop_xor.MAX_PAYLOAD)
        self.assertLess(len(payload), 378)  # previous whole-file prototype payload

        output_sha = hashlib.sha256()
        output_crc = 0
        output_size = 0
        decoded = iter(nop_xor.expand(payload, TOTAL_GIB))
        for block_index in range(block_count):
            expected = masked_block(block_index)
            for pos in range(0, len(expected), 1 << 16):
                actual = next(decoded)
                self.assertGreater(len(actual), 0)
                self.assertLessEqual(len(actual), nop_xor.CHUNK)
                self.assertEqual(actual, expected[pos:pos + len(actual)])
                output_sha.update(actual)
                output_crc = zlib.crc32(actual, output_crc)
                output_size += len(actual)
        with self.assertRaises(StopIteration):
            next(decoded)
        self.assertEqual(output_size, TOTAL_GIB)
        self.assertEqual(output_sha.digest(), input_sha.digest())
        self.assertEqual(output_crc, input_crc)

    def test_256k_crc_match_is_also_sha_and_byte_exact(self):
        raw = make_masked(256 * 1024, start_tile=17)
        payload = encode(raw, chunk=8191)  # exercise arbitrary reader boundaries
        self.assertIsNotNone(payload)
        recovered = self.roundtrip(raw, payload)
        self.assertEqual(zlib.crc32(recovered), zlib.crc32(raw))
        self.assertEqual(hashlib.sha256(recovered).digest(), hashlib.sha256(raw).digest())

    def test_candidate_skips_empty_short_periodic_and_known_compressed(self):
        periodic = b"NOP!" * (BLOCK // 4)
        self.assertFalse(nop_xor.candidate(b"", 0))
        self.assertFalse(nop_xor.candidate(b"\0" * BLOCK, BLOCK))
        self.assertFalse(nop_xor.candidate(periodic, BLOCK))
        self.assertFalse(nop_xor.candidate(b"\xff\xd8\xff" + b"x" * (BLOCK - 3), BLOCK))
        self.assertFalse(nop_xor.candidate(b"\x89PNG\r\n\x1a\n" + b"x" * (BLOCK - 8), BLOCK))

    def test_candidate_skips_project_source(self):
        data = (HERE / "nop_archive.py").read_bytes()
        self.assertFalse(nop_xor.candidate(data[:BLOCK], len(data)))

    def test_random_input_is_rejected_by_candidate_and_table_stays_bounded(self):
        raw = random.Random(9917).randbytes(BLOCK)
        self.assertFalse(nop_xor.candidate(raw, BLOCK))
        grammar = nop_xor.Grammar()
        with self.assertRaises(nop_xor.TableFull):
            grammar.feed(raw)
        self.assertLessEqual(len(grammar._records), nop_xor.MAX_PAYLOAD)
        self.assertIsNone(grammar.encode(BLOCK))

    def test_size_mismatch_and_bad_topology_are_rejected(self):
        raw = make_masked(4096, start_tile=23)
        grammar = nop_xor.Grammar()
        grammar.feed(raw)
        with self.assertRaises(ValueError):
            grammar.encode(len(raw) - 1)
        # A double rule pointing to itself is not topological.
        invalid = struct.pack("<I", 1) + b"D\x00" + struct.pack("<I", 0)
        with self.assertRaises(ValueError):
            list(nop_xor.expand(invalid, 512))

    def test_truncated_and_oversized_payloads_are_rejected(self):
        raw = masked_block(0)
        payload = encode(raw)
        self.assertIsNotNone(payload)
        with self.assertRaises(ValueError):
            list(nop_xor.expand(payload[:-1], len(raw)))
        with self.assertRaises(ValueError):
            list(nop_xor.expand(b"x" * (nop_xor.MAX_PAYLOAD + 1), len(raw)))
        with self.assertRaises(ValueError):
            list(nop_xor.expand(payload, 1 << 64))

    def test_optional_native_xor_dispatch_matches_python_bytes(self):
        data = bytes(range(256)) * 128
        mask = 0xa1b2c3d4
        calls = []
        original = nop_xor._native_xor

        def native_probe(buf, value):
            calls.append((len(buf), value))
            key = value.to_bytes(4, "little")
            return bytes(byte ^ key[i & 3] for i, byte in enumerate(buf))

        try:
            nop_xor._native_xor = native_probe
            actual = nop_xor._xor_bytes(data, mask)
        finally:
            nop_xor._native_xor = original
        key = mask.to_bytes(4, "little")
        expected = bytes(byte ^ key[i & 3] for i, byte in enumerate(data))
        self.assertEqual(actual, expected)
        self.assertEqual(calls, [(len(data), mask)])

    def test_zero_anchor_mutable_input_is_copied_before_archive_state(self):
        tile = bytearray(affine_tile())
        tile[100] ^= 1  # break affine fit while keeping the first LE32 word zero
        raw = bytes(tile) * (BLOCK // TILE)
        mutable = bytearray(raw)
        tile_copy = nop_xor._xor_tile(memoryview(mutable)[:TILE], 0)
        page_copy = nop_xor._xor_bytes(memoryview(mutable)[:1 << 14], 0)
        self.assertIsInstance(tile_copy, bytes)
        self.assertIsInstance(page_copy, bytes)

        grammar = nop_xor.Grammar()
        grammar.feed(memoryview(mutable))
        mutable[:] = b"\xff" * len(mutable)
        payload = grammar.encode(len(raw))
        self.assertIsNotNone(payload)
        recovered = b"".join(nop_xor.expand(payload, len(raw)))
        self.assertEqual(recovered, raw)


if __name__ == "__main__":
    unittest.main()
