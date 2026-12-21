# SPDX-License-Identifier: GPL-3.0-only
"""Trash policy and error paths with isolated, disposable source files."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import nop_trash as adapter


class TrashTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.folder / "İ ölçü; -test.txt"
        self.source.write_bytes(b"original")

    def test_refuse_protected_paths_before_os_action(self):
        for path in (Path.home(), Path.cwd(), Path(self.source.anchor),
                     self.folder / ".." / self.folder.name / self.source.name):
            with self.assertRaises(ValueError):
                adapter._checked(path)
        for name in (".Trash", ".Trash-1000", ".TRASHES", "$Recycle.Bin", "Trash"):
            sub = self.folder / name
            sub.mkdir()
            with self.assertRaises(ValueError):
                adapter._checked(sub)
        self.assertEqual(adapter._checked(self.source), self.source)

    def test_no_indirect_paths(self):
        alias = self.folder / "alias"
        if os.name == "nt":
            import _winapi
            target = self.folder / "target"
            target.mkdir()
            (target / "file").write_bytes(b"original")
            _winapi.CreateJunction(str(target), str(alias))
            alias = alias / "file"
        else:
            alias.symlink_to(self.source)
        with self.assertRaises(ValueError):
            adapter._checked(alias)
        self.assertEqual(self.source.read_bytes(), b"original")

    def test_windows_failure_does_not_remove_source(self):
        with patch.object(sys, "platform", "win32"), patch.object(adapter, "_checked", return_value=self.source), \
             patch.object(adapter, "_windows") as operation:
            adapter.preflight([self.source])
            operation.assert_called_once_with(self.source, False)
            with self.assertRaisesRegex(OSError, "not confirmed"):
                adapter.trash(self.source)
            operation.side_effect = OSError("disabled")
            with self.assertRaisesRegex(OSError, "disabled"):
                adapter.trash(self.source)
        self.assertEqual(self.source.read_bytes(), b"original")

    @unittest.skipUnless(os.name == "nt", "Windows file syntax")
    def test_windows_refuses_streams_and_unc(self):
        for path in (str(self.source) + ":meta", r"\\server\share\example",
                     r"\\?\C:\example", str(self.source) + "."):
            with self.assertRaises(ValueError):
                adapter._checked(path)

    def test_linux_requires_trash_capability_and_passes_literal_path(self):
        with patch.object(sys, "platform", "linux"), patch.object(adapter, "_linux_volume"), \
             patch.object(adapter, "_run") as run:
            run.return_value = b"  access::can-trash: FALSE\n"
            with self.assertRaises(OSError):
                adapter.trash(self.source)
            self.assertEqual(run.call_count, 1)
            run.return_value = b"  access::can-trash: TRUE\n"
            adapter.preflight([self.source])
            run.assert_called_with("/usr/bin/gio", "info", "-a", "access::can-trash", str(self.source))
            run.side_effect = [run.return_value, OSError("unavailable")]
            with self.assertRaisesRegex(OSError, "unavailable"):
                adapter.trash(self.source)
            run.assert_called_with("/usr/bin/gio", "trash", str(self.source))
        self.assertEqual(self.source.read_bytes(), b"original")

    def test_macos_passes_path_outside_script(self):
        with patch.object(sys, "platform", "darwin"), patch.object(adapter, "_run") as run:
            adapter.preflight([self.source])
            self.assertEqual(run.call_args.args[-3:], (adapter._MAC, "check", str(self.source)))
            run.side_effect = OSError("unavailable")
            with self.assertRaisesRegex(OSError, "unavailable"):
                adapter.trash(self.source)
            self.assertEqual(run.call_args.args[-3:], (adapter._MAC, "move", str(self.source)))
        self.assertEqual(self.source.read_bytes(), b"original")


if __name__ == "__main__":
    unittest.main()
