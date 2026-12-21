# SPDX-License-Identifier: GPL-3.0-only
import importlib.util
import os
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

import nop_archive as a
import nop_crypto as enc
import nop_recovery
import nop_trash

PUBLIC = "Public test 123"
ROOT = Path(__file__).parent


class SourceCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src, self.dst, self.out = (self.tmp / x for x in ("input", "test.nop", "out"))
        self.src.write_bytes(b"private words")

    def test_cleanup_rehashes_and_aborts(self):
        def change(*_):
            if self.dst.exists():
                before = self.src.stat()
                self.src.write_bytes(b"changed bytes")
                os.utime(self.src, ns=(before.st_atime_ns, before.st_mtime_ns))
        with (patch.object(nop_trash, 'trash') as move,
              patch.object(nop_trash, 'preflight', side_effect=change)):
            with self.assertRaises(a.PostCreateError):
                a.pack(self.src, self.dst, trash=True)
            move.assert_not_called()
        a.unpack(self.dst, self.out)
        self.assertEqual(self.out.read_bytes(), b"private words")

    def test_cleanup_after_repair_copy(self):
        def move(path):
            self.assertTrue(self.dst.with_suffix(".nopr").is_file())
            path.rename(path.with_suffix(".recycled"))
        folder = self.tmp / 'folder'
        folder.mkdir()
        (folder / 'file').write_text("hello")
        with patch.object(nop_trash, 'preflight'), patch.object(nop_trash, 'trash', side_effect=move):
            a.pack([self.src, folder], self.dst, trash=True, recovery_copy=True)
        a.unpack(self.dst, self.out)
        self.assertFalse(self.src.exists())
        self.assertEqual((self.out / "folder/file").read_text(), "hello")
        self.assertEqual((self.out / "input").read_bytes(), b"private words")

    def test_no_cleanup_on_failure(self):
        with patch.object(nop_trash, 'preflight'), patch.object(nop_trash, 'trash') as move:
            with patch.object(a, 'verify', side_effect=ValueError), self.assertRaises(ValueError):
                a.pack(self.src, self.dst, trash=True)
            self.assertFalse(self.dst.exists())
            with patch.object(nop_recovery, 'protect', side_effect=OSError), self.assertRaises(a.PostCreateError):
                a.pack(self.src, self.dst, trash=True, recovery_copy=True)
            self.assertTrue(self.dst.exists())
            move.assert_not_called()


@unittest.skipUnless(importlib.util.find_spec('Cryptodome'), 'PyCryptodomex required')
class Encrypted(unittest.TestCase):
    setUp = SourceCase.setUp

    def test_archive_and_parity_hide_names(self):
        p = self.src.rename(self.tmp / 'do_not_show_this_name')
        a.pack([p], self.dst, password=PUBLIC, recovery_copy=True)
        parity = self.dst.with_suffix(".nopr")
        for f in (self.dst, parity):
            self.assertNotIn(p.name.encode(), f.read_bytes())
            self.assertNotIn(p.read_bytes(), f.read_bytes())
        wire = self.dst.read_bytes()
        self.dst.write_bytes(b'!' + wire[1:])
        nop_recovery.repair(self.dst, self.out, recovery=parity, password=PUBLIC)
        self.assertEqual(self.out.read_bytes(), wire)
        with self.assertRaises(ValueError):
            a.verify(self.out)
        with self.assertRaises(ValueError):
            a.verify(self.out, password="x")
        a.verify(self.out, password=PUBLIC)

    def test_frames_fail_closed(self):
        self.src.write_bytes(random.Random(123).randbytes(2*enc.CHUNK + 24))
        a.pack(self.src, self.dst, 'fast', password=PUBLIC)
        a.unpack(self.dst, self.out, password=PUBLIC)
        self.assertEqual(self.out.read_bytes(), self.src.read_bytes())
        self.out.unlink()
        wire = self.dst.read_bytes()
        step, start = enc.CHUNK + enc.TAG, enc.PREFIX
        second, end = start + step, start + 2*step
        swapped = wire[:start] + wire[second:end] + wire[start:second] + wire[end:]
        for bad in (wire[:end], wire[:-1], wire + b"x", swapped, wire[:70] + bytes([wire[70]^1]) + wire[71:]):
            self.dst.write_bytes(bad)
            with self.assertRaises(ValueError):
                a.unpack(self.dst, self.out, password=PUBLIC)
            self.assertFalse(self.out.exists())
            self.assertFalse(list(self.tmp.glob(".nop-*")))

    def test_password_and_randomness(self):
        with self.assertRaises(ValueError):
            a.pack(self.src, self.dst, password="")
        self.assertFalse(self.dst.exists())
        a.pack(self.src, self.dst, password=PUBLIC)
        a.pack(self.src, self.out, password=PUBLIC)
        self.assertNotEqual(self.dst.read_bytes(), self.out.read_bytes())
        with self.assertRaises(enc.AuthenticationError):
            a.verify(self.dst, password=PUBLIC + 'x')
