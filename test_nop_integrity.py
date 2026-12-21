# SPDX-License-Identifier: GPL-3.0-only
"""Integrity checks shared by full, selective and indexed restores."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import nop_archive as archive
from nop_index import build_index, extract_indexed


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.tree = self.dir / "in"
        self.tree.mkdir()
        (self.tree / "a").write_bytes(b"test")
        (self.tree / "b").write_bytes(b"test")
        self.arc = self.dir / "input.nop"
        self.idx = self.dir / "input.nopi"
        self.out = self.dir / "out"

    def test_readback_digest_is_mode_independent_and_binds_names(self):
        digest = archive.pack(self.tree, self.arc, "fast", verify_output=True)
        other = self.dir / "second.nop"
        self.assertEqual(archive.pack(self.tree, other, "max", verify_output=True), digest)
        archive.unpack(self.arc, self.out, only="b", expected_sha256=digest.upper())
        self.assertEqual(self.out.read_bytes(), b"test")
        (self.tree / "a").rename(self.tree / "c")
        renamed = self.dir / "renamed.nop"
        self.assertNotEqual(archive.pack(self.tree, renamed, verify_output=True), digest)
        for invalid in (digest, "x" * 64, "00", " " * 64):
            with self.subTest(expected=invalid):
                with self.assertRaises(ValueError):
                    archive.unpack(renamed, self.dir / "copy", only="b", expected_sha256=invalid)
                self.assertFalse((self.dir / "copy").exists())
        with self.assertRaises(ValueError):
            build_index(renamed, self.idx, expected_sha256=digest)
        self.assertFalse(self.idx.exists())

    def test_bad_readback_or_sync_cannot_publish(self):
        def damage(stream):
            stream.seek(0)
            stream.write(b"X")
        with patch.object(archive, "_sync", damage), self.assertRaises(ValueError):
            archive.pack(self.tree, self.arc, verify_output=True)
        with patch("os.fsync", side_effect=OSError("disk error")), self.assertRaises(OSError):
            archive.pack(self.tree, self.arc)
        self.assertFalse(self.arc.exists())
        self.assertFalse(list(self.dir.glob(".nop-*")))

    def test_archive_growth_after_eof_is_rejected(self):
        archive.pack(self.tree, self.arc)
        read = archive._Reader.archive

        def grow(reader, *args, **kwargs):
            read(reader, *args, **kwargs)
            with self.arc.open("ab") as other:
                other.write(b"extra")

        with patch.object(archive._Reader, "archive", grow), self.assertRaises(ValueError):
            archive.unpack(self.arc, self.out, only="b")
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.dir.glob(".nop-*")))

    def test_index_sparse_output_and_ordinary_fallback(self):
        zeros = bytes(archive.BLOCK)
        data = zeros + b"!" + zeros[1:] + zeros
        (self.tree / "b").write_bytes(data)
        checksum = archive.pack(self.tree, self.arc, mode="fast", verify_output=True)
        build_index(self.arc, self.idx, expected_sha256=checksum)
        for sparse in (False, True):
            support = archive._enable_sparse if sparse else lambda _: False
            with patch.object(archive, "_enable_sparse", side_effect=support) as enable:
                extract_indexed(self.arc, self.out, index=self.idx, only="b")
                enable.assert_called_once()
            self.assertEqual(self.out.read_bytes(), data)
            self.out.unlink()
