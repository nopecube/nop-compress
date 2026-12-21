# SPDX-License-Identifier: GPL-3.0-only
"""A selected revision can refer to files that must be read but never published."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from nop import main
from nop_archive import pack, unpack, verify


class SelectiveRestore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.src = self.folder / 'history'
        self.arc = self.folder / 'history.nop'
        self.out = self.folder / 'restored'
        (self.src / 'b' / 'empty').mkdir(parents=True)
        self.original = random.Random(42).randbytes(65536)
        (self.src / 'a').write_bytes(self.original)
        (self.src / 'b' / 'ölçüm.bin').write_bytes(self.original)
        (self.src / 'z').write_bytes(b'end')
        pack(self.src, self.arc, 'fast')

    def test_selected_file_and_cli_auto_destination(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(['x', str(self.arc), '--only', r'b\ölçüm.bin']), 0)
        self.assertEqual((self.folder / 'ölçüm.bin').read_bytes(), self.original)
        self.assertFalse((self.folder / 'a').exists())
        self.assertFalse((self.folder / 'z').exists())
        result = verify(self.arc, stats=True)
        self.assertEqual(result['source_bytes'], 2 * len(self.original) + 3)
        self.assertEqual(result['archive_bytes'], self.arc.stat().st_size)
        self.assertEqual(result['blocks'][255], 1)

    def test_selection_preserves_subtree_and_empty_directory(self):
        unpack(self.arc, self.out, only='b/')
        self.assertEqual((self.out / 'ölçüm.bin').read_bytes(), self.original)
        self.assertTrue((self.out / 'empty').is_dir())
        self.assertEqual(len(list(self.out.iterdir())), 2)

    def test_missing_or_invalid_selection_and_global_limits(self):
        for choice in ('missing', 'B', 'b/bad', '', '../b', '/b', 'b//', 'b/./x'):
            with self.subTest(choice=choice), self.assertRaises(ValueError):
                unpack(self.arc, self.out, only=choice)
            self.assertFalse(self.out.exists())
        for limits in ({'max_bytes': len(self.original)}, {'max_entries': 4}):
            with self.assertRaises(ValueError):
                unpack(self.arc, self.out, only='a', **limits)
            self.assertFalse(self.out.exists())

    def test_later_corruption_discards_earlier_selected_file(self):
        raw = bytearray(self.arc.read_bytes())
        raw[-1] ^= 1
        self.arc.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, 'checksum'):
            unpack(self.arc, self.out, only='a')
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.folder.glob('.nop-*')))

    def test_empty_root(self):
        data = self.folder / 'nothing'
        data.touch()
        empty = self.folder / 'empty.nop'
        pack(data, empty)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(['t', str(empty), '--stats']), 0)
        unpack(empty, self.out, only='.')
        self.assertEqual(self.out.read_bytes(), b'')
