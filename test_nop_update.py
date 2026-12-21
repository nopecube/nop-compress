# SPDX-License-Identifier: GPL-3.0-only
import hashlib
from pathlib import Path
import random
import struct
import tempfile
import unittest
from unittest.mock import patch

from nop_archive import BLOCK, BLOCK_HEADER, FILE_SIZE, MAGIC, pack, unpack
from nop_codec import RAW
from nop_update import create_patch, apply_patch


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base = self.root / "base.nop"
        self.new = self.root / "new.nop"
        self.patch = self.root / "changes.nopd"
        self.out = self.root / "out.nop"
        self.raw = self.root / "data"

    def pair(self, base, target):
        self.raw.write_bytes(base)
        pack(self.raw, self.base, "smart")
        self.raw.write_bytes(target)
        pack(self.raw, self.new, "smart")

    def check(self):
        expected = self.new.read_bytes()
        digest = expected[-32:].hex()
        stats = create_patch(self.base, self.new, self.patch, expected_sha256=digest)
        self.assertEqual(stats, apply_patch(self.base, self.patch, self.out, expected_sha256=digest))
        self.assertEqual(stats["patch_bytes"], self.patch.stat().st_size)
        self.assertEqual(stats["archive_bytes"], len(expected))
        self.assertEqual(stats["sha256"], digest)
        self.assertEqual(self.out.read_bytes(), expected)
        return stats

    def test_renames_reorder_beyond_history_window(self):
        self.raw.mkdir()
        rng = random.Random(143)
        for i in range(64):
            (self.raw / f"{i:03}").write_bytes(rng.randbytes(1024))
        pack(self.raw, self.base, "fast")
        (self.raw / "000").rename(self.raw / "İzmir")
        (self.raw / "Boş").mkdir()
        pack(self.raw, self.new, "fast")
        self.assertLess(self.check()["patch_bytes"], 350)
        self.base.unlink()
        unpack(self.out, self.root / "restored")
        self.assertTrue((self.root / "restored" / "Boş").is_dir())
        self.assertEqual((self.root / "restored" / "İzmir").read_bytes(), (self.raw / "İzmir").read_bytes())

    def test_shift_across_block_boundary(self):
        blocks = random.Random(21).randbytes(BLOCK + 200000)
        self.pair(blocks, b"inserted header" + blocks)
        self.assertGreater(self.check()["reused_bytes"], len(blocks) * 0.9)

    def test_unrelated_large_literal_and_empty_base(self):
        self.raw.mkdir()
        pack(self.raw, self.base)
        self.raw.rmdir()
        self.raw.write_bytes(random.Random(2).randbytes(BLOCK + 101))
        pack(self.raw, self.new, "smart")
        stats = self.check()
        self.assertEqual(stats["reused_bytes"], 0)
        self.assertEqual(stats["patch_bytes"], stats["archive_bytes"] + 128)

    def test_wrong_base_and_logical_digest(self):
        self.pair(b"a", b"b")
        with self.assertRaises(ValueError):
            create_patch(self.base, self.new, self.patch, expected_sha256="0" * 64)
        self.assertFalse(self.patch.exists())
        create_patch(self.base, self.new, self.patch)
        with self.assertRaisesRegex(ValueError, "different base"):
            apply_patch(self.new, self.patch, self.out)
        with self.assertRaises(ValueError):
            apply_patch(self.base, self.patch, self.out, expected_sha256="0" * 64)
        self.assertFalse(self.out.exists())

    def test_same_contents_different_encoding_is_not_the_same_base(self):
        content = b"x" * 600
        self.raw.write_bytes(content)
        pack(self.raw, self.base)
        digest = self.base.read_bytes()[-32:]
        self.new.write_bytes(MAGIC + b"F" + FILE_SIZE.pack(len(content))
                             + BLOCK_HEADER.pack(RAW, len(content)) + content + digest)
        create_patch(self.base, self.new, self.patch)
        with self.assertRaisesRegex(ValueError, "different base"):
            apply_patch(self.new, self.patch, self.out)
        self.assertFalse(self.out.exists())

    def test_tampering_and_out_of_bounds_commands(self):
        self.pair(b"old", random.Random(3).randbytes(300))
        create_patch(self.base, self.new, self.patch)
        valid = self.patch.read_bytes()
        for blob in (valid[:-1], valid + b"!", valid[:64], valid[:-64] + b"x" * 64,
                     valid[:54] + struct.pack("<BIQ", 1, 64, 2**64 - 1),
                     valid[:54] + struct.pack("<BI", 0, 0),
                     valid[:46] + struct.pack("<Q", 2**64 - 1)):
            self.patch.write_bytes(blob)
            with self.assertRaises(ValueError):
                apply_patch(self.base, self.patch, self.out)
            self.assertFalse(self.out.exists())
        # The patch wire checks alone cannot prove that the result is a valid NOP.
        invalid = b"x" * self.new.stat().st_size
        forged = valid[:59] + invalid + hashlib.sha256(invalid).digest()
        self.patch.write_bytes(forged + hashlib.sha256(forged).digest())
        with self.assertRaisesRegex(ValueError, "Unknown NOP"):
            apply_patch(self.base, self.patch, self.out)
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob(".nop-*")))

    def test_limits_and_write_failures(self):
        self.pair(b"", b"0" * 4096)
        with self.assertRaises(ValueError):
            create_patch(self.base, self.new, self.patch, max_bytes=4095)
        with patch("os.fsync", side_effect=OSError("failed")), self.assertRaises(OSError):
            create_patch(self.base, self.new, self.patch)
        self.assertFalse(self.patch.exists())
        create_patch(self.base, self.new, self.patch)
        with self.assertRaises(ValueError):
            apply_patch(self.base, self.patch, self.out, max_bytes=4095)
        with patch("os.fsync", side_effect=OSError("failed")), self.assertRaises(OSError):
            apply_patch(self.base, self.patch, self.out)
        with self.assertRaises(FileExistsError):
            apply_patch(self.base, self.patch, self.base)
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob(".nop-*")))
