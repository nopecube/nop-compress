# SPDX-License-Identifier: GPL-3.0-only
"""Whole-file frames through the normal NOP archive entry points."""
import hashlib
from itertools import count
from pathlib import Path
import random
import struct
import tempfile
import unittest
import importlib.util
from unittest.mock import patch
import zlib

import nop_archive as archive
import nop_recovery
import nop_update


class XorArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = b"".join(struct.pack("<I", zlib.crc32(i.to_bytes(2, "little")))
                             for i in range(65536))

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.root / "crc.bin"
        self.source.write_bytes(self.table)
        self.arc = self.root / "archive.nop"
        self.out = self.root / "decoded"

    def test_native_word_masks_on_unaligned_slices(self):
        try:
            from nop_numeric import xor_words
        except ImportError:
            self.skipTest("optional native numeric kernels")
        data = random.Random(41).randbytes((1 << 16) + 1)
        src = memoryview(data)[1:]
        for mask in (0, 0xffffffff, 0x88aa22ff):
            key = mask.to_bytes(4, "little")
            self.assertEqual(xor_words(src, mask), bytes(b ^ key[i % 4] for i, b in enumerate(src)))
        for bad in (b"123", bytes((1 << 20) + 4)):
            with self.assertRaises(ValueError):
                xor_words(bad, 0)
        self.assertEqual(xor_words(b"", 0), b"")

    def test_modes_and_legacy_digest(self):
        header = archive.MAGIC + b"F" + archive.FILE_SIZE.pack(len(self.table))
        expected = hashlib.sha256(header + self.table).hexdigest()
        for mode, compatible, grammar in (("balanced", False, True), ("max", False, True),
                                           ("balanced", True, False), ("max", True, False),
                                           ("fast", False, True), ("smart", False, True)):
            with self.subTest(mode=mode, compatible=compatible):
                archive.pack(self.source, self.arc, mode, compatible=compatible)
                result = archive.verify(self.arc, stats=True, expected_sha256=expected)
                self.assertEqual(archive.XOR_FILE in result["blocks"], grammar)
                if grammar:
                    self.assertLess(self.arc.stat().st_size, 1024)
                archive.unpack(self.arc, self.out)
                self.assertEqual(self.out.read_bytes(), self.table)
                self.arc.unlink()
                self.out.unlink()

    def test_history_around_grammar_and_selection(self):
        repeated = random.Random(946).randbytes(archive.BLOCK)
        left, right = self.root / "a.bin", self.root / "z.bin"
        left.write_bytes(repeated)
        right.write_bytes(repeated)
        archive.pack([left, self.source, right], self.arc, verify_output=True)
        stats = archive.verify(self.arc, stats=True)
        self.assertEqual(stats["blocks"].get(archive.XOR_FILE), 1)
        self.assertEqual(stats["blocks"].get(255), 1)
        archive.unpack(self.arc, self.out, only=right.name)
        self.assertEqual(self.out.read_bytes(), repeated)

    @unittest.skipUnless(importlib.util.find_spec("Cryptodome"), "PyCryptodomex required")
    def test_encryption_and_wrong_password(self):
        archive.pack(self.source, self.arc, password="sample-password")
        self.assertEqual(archive.verify(self.arc, password="sample-password", stats=True)["blocks"],
                         {archive.XOR_FILE: 1})
        with self.assertRaises(ValueError):
            archive.unpack(self.arc, self.out, password="incorrect")
        self.assertFalse(self.out.exists())
        archive.unpack(self.arc, self.out, password="sample-password")
        self.assertEqual(self.out.read_bytes(), self.table)

    def test_abandoned_candidate_replays_input_and_progress(self):
        import nop_xor
        fixture = self.table * 5 + b"trailing partial tile"
        self.source.write_bytes(fixture)
        feed = nop_xor.Grammar.feed
        visits = []

        def overflow(grammar, data):
            visits.append(len(data))
            if len(visits) == 2:
                raise nop_xor.TableFull
            return feed(grammar, data)

        events = []
        with patch.object(nop_xor.Grammar, "feed", overflow), \
                patch.object(archive, "monotonic", count(1, .25).__next__):
            archive.pack(self.source, self.arc, "fast", progress=events.append)
        percentages = [e["percent"] for e in events if e["stage"] == "compress"]
        self.assertEqual(percentages, sorted(percentages))
        self.assertEqual((percentages[0], percentages[-1]), (0, 99))
        self.assertEqual(len(visits), 2)
        self.assertNotIn(archive.XOR_FILE, archive.verify(self.arc, stats=True)["blocks"])
        archive.unpack(self.arc, self.out)
        self.assertEqual(self.out.read_bytes(), fixture)

    def test_wire_patch_and_recovery(self):
        base, delta = self.root / "old.nop", self.root / "delta.nopd"
        archive.pack(self.source, base, compatible=True)
        archive.pack(self.source, self.arc)
        original = self.arc.read_bytes()
        nop_update.create_patch(base, self.arc, delta)
        nop_update.apply_patch(base, delta, self.out)
        self.assertEqual(original, self.out.read_bytes())
        repair = self.root / "repair.nopr"
        info = nop_recovery.protect(self.arc, repair)
        self.assertEqual(info["archive_sha256"], hashlib.sha256(original).hexdigest())
        self.arc.write_bytes(original[:-1])
        fixed = self.root / "fixed.nop"
        nop_recovery.repair(self.arc, fixed, recovery=repair)
        self.assertEqual(original, fixed.read_bytes())

    def test_cap_and_invalid_input_preserve_target(self):
        archive.pack(self.source, self.arc)
        original = self.arc.read_bytes()
        with patch("nop_xor.expand", side_effect=AssertionError("quota must be checked first")):
            with self.assertRaises(ValueError):
                archive.unpack(self.arc, self.out, max_bytes=len(self.table) - 1)
        for broken in (original[:-1], original + b"?", original[:-32] + bytes(32)):
            with self.subTest(length=len(broken)):
                self.arc.write_bytes(broken)
                with self.assertRaises(ValueError):
                    archive.unpack(self.arc, self.out)
                self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob(".nop-*")))

    def test_frame_must_begin_file(self):
        size = archive.FILE_SIZE.pack(archive.BLOCK + len(self.table))
        prefix = archive.BLOCK_HEADER.pack(6, 1) + b"x"
        archive.pack(self.source, self.arc)
        frame = self.arc.read_bytes()[len(archive.MAGIC) + 1 + archive.FILE_SIZE.size:]
        self.arc.write_bytes(archive.MAGIC + b"F" + size + prefix + frame)
        with self.assertRaisesRegex(ValueError, "Invalid XOR file frame"):
            archive.unpack(self.arc, self.out)
        self.assertFalse(self.out.exists())
