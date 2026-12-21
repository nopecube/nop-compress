# SPDX-License-Identifier: GPL-3.0-only
import hashlib
from pathlib import Path
import random
import struct
import tempfile
import unittest
import zlib

import nop_archive
import nop_index


def crc32_word_table():
    """A bounded, repeatable grammar candidate: CRC-32 of each uint16 word."""
    return b"".join(struct.pack("<I", zlib.crc32(struct.pack("<H", value)))
                    for value in range(1 << 16))


class XORIndexedRestoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.archive = self.root / "files.nop"
        self.index = self.root / "files.nopi"
        self.output = self.root / "result"

        # Sorted directory order makes the sequence normal / XOR grammar /
        # normal. The final file repeats the first so the rolling history path
        # after the file-level frame is exercised as well.
        first = random.Random(104).randbytes(nop_archive.BLOCK)
        (self.source / "a-normal.bin").write_bytes(first)
        self.grammar = crc32_word_table()
        (self.source / "b-grammar.bin").write_bytes(self.grammar)
        (self.source / "c-normal-copy.bin").write_bytes(first)

        nop_archive.pack(self.source, self.archive, mode="balanced", workers=1)
        decoded = nop_archive.verify(self.archive, stats=True)
        self.assertEqual(decoded["blocks"].get(nop_archive.XOR_FILE), 1)
        self.index_info = nop_index.build_index(self.archive, self.index)

    def extract(self, member, destination=None, **limits):
        return nop_index.extract_indexed(
            self.archive, destination or self.output, index=self.index,
            only=member, **limits,
        )

    def test_mixed_files_index_and_selective_extraction(self):
        grammar_stats = self.extract("b-grammar.bin")
        self.assertEqual(self.output.read_bytes(), self.grammar)
        self.assertEqual(grammar_stats["file_bytes"], len(self.grammar))
        self.assertEqual(grammar_stats["blocks_read"], 1)
        self.output.unlink()

        normal_stats = self.extract("a-normal.bin")
        self.assertEqual(self.output.read_bytes(), (self.source / "a-normal.bin").read_bytes())
        self.assertGreaterEqual(normal_stats["blocks_read"], 1)
        self.output.unlink()

        trailing_stats = self.extract("c-normal-copy.bin")
        self.assertEqual(self.output.read_bytes(), (self.source / "c-normal-copy.bin").read_bytes())
        self.assertGreaterEqual(trailing_stats["blocks_read"], 1)
        self.assertGreaterEqual(self.index_info["blocks_total"], 3)

    def test_limits_and_frame_checksum_failure_do_not_publish(self):
        with self.assertRaises(ValueError):
            self.extract("b-grammar.bin", max_bytes=len(self.grammar) - 1)
        self.assertFalse(self.output.exists())

        archive_bytes = bytearray(self.archive.read_bytes())
        # Walk the top-level directory entries to avoid matching a coincidental
        # byte in the random normal-file payload.
        frame_at = len(nop_archive.MAGIC) + 1
        while True:
            tag = archive_bytes[frame_at]
            frame_at += 1
            if tag == ord("E"):
                self.fail("Grammar file entry missing")
            self.assertEqual(tag, ord("F"))
            name_size = archive_bytes[frame_at]
            frame_at += 1
            name = bytes(archive_bytes[frame_at:frame_at + name_size]).decode("utf-8")
            frame_at += name_size
            file_size, = nop_archive.FILE_SIZE.unpack_from(archive_bytes, frame_at)
            frame_at += nop_archive.FILE_SIZE.size
            if name == "b-grammar.bin":
                break
            remaining = file_size
            while remaining:
                kind, stored = nop_archive.BLOCK_HEADER.unpack_from(archive_bytes, frame_at)
                frame_at += nop_archive.BLOCK_HEADER.size + stored
                remaining -= min(nop_archive.BLOCK, remaining)
        kind, payload_size = nop_archive.BLOCK_HEADER.unpack_from(archive_bytes, frame_at)
        self.assertEqual(kind, nop_archive.XOR_FILE)
        self.assertGreater(payload_size, 0)
        payload_at = frame_at + nop_archive.BLOCK_HEADER.size
        archive_bytes[payload_at] ^= 1
        damaged = self.root / "damaged.nop"
        damaged.write_bytes(archive_bytes)
        with self.assertRaises(ValueError):
            nop_index.extract_indexed(damaged, self.output, index=self.index, only="b-grammar.bin")
        self.assertFalse(self.output.exists())

    def test_seek_record_keeps_uint64_original_sizes(self):
        size = (1 << 32) + 123
        record = nop_index._SEEK.pack(9876543210, size, 17, nop_archive.XOR_FILE, 0, 0,
                                     hashlib.sha256(b"frame").digest())
        self.assertEqual(nop_index._SEEK.unpack(record)[1], size)


if __name__ == "__main__":
    unittest.main()
