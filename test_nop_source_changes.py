# SPDX-License-Identifier: GPL-3.0-only
"""Source stability, path binding, and publication result regressions."""

from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import nop_archive as archive
from nop import main


class SourceChangeTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="nop-source-")
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.source = self.root / "source"
        self.output = self.root / "output.nop"

    def during_encode(self, marker, action):
        """Run an ordinary filesystem operation after the marked bytes were read."""
        original = archive.encode_block
        calls = []

        def encode(data, *args, **kwargs):
            if data == marker and not calls:
                calls.append(True)
                action()
            return original(data, *args, **kwargs)

        self.addCleanup(self.assertEqual, calls, [True], "Input mutation was not exercised")
        return patch.object(archive, "encode_block", encode)

    def assert_change_rejected(self, marker, action):
        with self.during_encode(marker, action), self.assertRaises((OSError, ValueError)):
            archive.pack(self.source, self.output, mode="fast")
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.root.glob(".nop-*")), [])

    def test_relative_tree_stays_bound_when_process_cwd_changes(self):
        first, second = self.root / "first", self.root / "second"
        for parent, a, b in ((first, b"source a", b"source b"), (second, b"other a", b"other b")):
            tree = parent / "tree"
            tree.mkdir(parents=True)
            (tree / "a").write_bytes(a)
            (tree / "b").write_bytes(b)
        with chdir(first), self.during_encode(b"source a", lambda: os.chdir(second)):
            archive.pack("tree", self.output, mode="fast")
        restored = self.root / "restored"
        archive.unpack(self.output, restored)
        self.assertEqual((restored / "a").read_bytes(), b"source a")
        self.assertEqual((restored / "b").read_bytes(), b"source b")

    def test_final_size_checked_even_if_modification_time_is_preserved(self):
        marker = b"normal small file content"
        self.source.write_bytes(marker)
        before = self.source.stat()

        def shrink():
            with self.source.open("r+b") as stream:
                stream.truncate(7)
            os.utime(self.source, ns=(before.st_atime_ns, before.st_mtime_ns))
            self.assertEqual(self.source.stat().st_mtime_ns, before.st_mtime_ns)

        self.assert_change_rejected(marker, shrink)
        self.assertEqual(self.source.read_bytes(), marker[:7])

    def test_directory_addition_during_scan_is_rejected(self):
        self.source.mkdir()
        marker = b"already enumerated"
        (self.source / "a").write_bytes(marker)
        (self.source / "b").write_bytes(b"unchanged")
        self.assert_change_rejected(marker, lambda: (self.source / "c").write_bytes(b"new file"))
        self.assertEqual((self.source / "c").read_bytes(), b"new file")

    def test_earlier_nested_file_changed_while_encoding_sibling(self):
        earlier = self.source / "a" / "read-first"
        earlier.parent.mkdir(parents=True)
        earlier.write_bytes(b"first version")
        marker = b"encoded after the nested directory"
        (self.source / "z").write_bytes(marker)
        updated = b"later, longer version"
        self.assert_change_rejected(marker, lambda: earlier.write_bytes(updated))
        self.assertEqual(earlier.read_bytes(), updated)

    def test_cli_reports_success_if_consumer_moves_published_archive(self):
        self.source.write_bytes(b"watch-folder input")
        consumed = self.root / "consumed.nop"
        publish = archive._publish

        def consume(staged, dst):
            publish(staged, dst)
            dst.rename(consumed)

        stdout, stderr = StringIO(), StringIO()
        with patch.object(archive, "_publish", consume), redirect_stdout(stdout), redirect_stderr(stderr):
            status = main(["c", str(self.source), "-o", str(self.output)])
        self.assertEqual(status, 0, stderr.getvalue())
        self.assertTrue(stdout.getvalue().strip())
        restored = self.root / "watch-folder-result"
        archive.unpack(consumed, restored)
        self.assertEqual(restored.read_bytes(), self.source.read_bytes())


if __name__ == "__main__":
    unittest.main()
