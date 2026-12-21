# SPDX-License-Identifier: GPL-3.0-only
import base64
import hashlib
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

import nop_archive as archive
import nop_recovery as recovery
from fixture_v1 import V1_ARCHIVE


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.arc = self.root / "İzmir.nop"
        self.rec = self.arc.with_suffix(".nopr")
        self.out = self.root / "fixed.nop"

    def protect(self, size=65537):
        src = self.root / "source"
        src.write_bytes(random.Random(5).randbytes(size))
        archive.pack(src, self.arc, mode="fast")
        self.original = self.arc.read_bytes()
        pin = self.original[-32:].hex()
        stats = recovery.protect(self.arc, self.rec, expected_sha256=pin)
        self.assertEqual(stats["sha256"], pin)
        self.assertEqual(stats["archive_sha256"], hashlib.sha256(self.original).hexdigest())
        self.assertEqual(stats["recovery_bytes"], self.rec.stat().st_size)
        return stats

    def repair(self, **options):
        return recovery.repair(self.arc, self.out, recovery=self.rec, **options)

    def assert_rejected(self, **options):
        with self.assertRaises(ValueError):
            self.repair(**options)
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob(".nop-*")))

    def test_interleaving_across_rows_and_tiles(self):
        # Exercise the multi-tile I/O path with a modest fixture.
        with patch.object(recovery, "_TILE", 2):
            stats = self.protect((4 << 20) + 100)
            self.assertGreater(stats["columns"], 2)
            offset = (stats["columns"] - 1) * stats["chunk_bytes"] - 1
            damaged = bytearray(self.original)
            for i in range(offset, offset + stats["burst_bytes"]):
                damaged[i] ^= 255
            self.arc.write_bytes(damaged)
            result = self.repair(expected_sha256=stats["sha256"])
            self.assertEqual(result["repaired_chunks"], stats["columns"])
            self.assertEqual(self.out.read_bytes(), self.original)
            self.assertEqual(self.arc.read_bytes(), damaged)

    def test_tail_capacity_and_oversized_source(self):
        stats = self.protect()
        for damaged in (self.original[:-stats["tail_bytes"] - 1], self.original + b"!"):
            self.arc.write_bytes(damaged)
            self.assert_rejected()
        self.arc.write_bytes(self.original[:-stats["tail_bytes"]])
        self.assertEqual(self.repair()["repaired_chunks"], stats["columns"])
        self.assertEqual(self.out.read_bytes(), self.original)

    def test_two_hits_in_one_column_fail_without_output(self):
        stats = self.protect()
        damaged = bytearray(self.original)
        damaged[0] ^= 1
        damaged[stats["columns"] * stats["chunk_bytes"]] ^= 1
        self.arc.write_bytes(damaged)
        self.assert_rejected()
        with self.assertRaises(ValueError):
            recovery.protect(self.arc, self.root / "new.nopr")
        self.assertFalse((self.root / "new.nopr").exists())

    def test_bad_or_mismatched_recovery_records(self):
        self.protect()
        intact = self.rec.read_bytes()
        for damaged in (intact[:-1], intact + b"!", b"!" + intact[1:],
                        intact[:6] + b"\xff" * 8 + intact[14:]):
            self.rec.write_bytes(damaged)
            self.assert_rejected()
        # Even a consistent footer cannot bypass the physical hash or parity.
        for offset in (14, recovery._HEADER.size, len(intact) - 33):
            changed = bytearray(intact)
            changed[offset] ^= 1
            self.rec.write_bytes(changed)
            self.assert_rejected()
            changed[-32:] = hashlib.sha256(changed[:-32]).digest()
            self.rec.write_bytes(changed)
            self.assert_rejected()

    def test_legacy_and_empty_archives(self):
        empty = self.root / "src"
        empty.mkdir()
        archive.pack(empty, self.arc)
        for original in (self.arc.read_bytes(), base64.b64decode(V1_ARCHIVE)):
            self.arc.write_bytes(original)
            recovery.protect(self.arc, self.rec)
            self.arc.write_bytes(b"!" + original[1:])
            self.assertEqual(self.repair()["repaired_chunks"], 1)
            self.assertEqual(self.out.read_bytes(), original)
            self.out.unlink()
            self.rec.unlink()

    def test_limits_pin_and_exclusive_publication(self):
        self.protect()
        self.assert_rejected(max_bytes=65536)
        self.assert_rejected(expected_sha256="0" * 64)
        with patch.object(recovery, "_sync", side_effect=OSError("disk error")), self.assertRaises(OSError):
            self.repair()
        self.assertFalse(self.out.exists())
        self.assertEqual(self.repair()["repaired_chunks"], 0)
        with self.assertRaises(FileExistsError):
            self.repair()
        self.assertEqual(self.out.read_bytes(), self.original)
