# SPDX-License-Identifier: GPL-3.0-only
"""External format round trips using generated input."""
from pathlib import Path
import tempfile
import unittest

import nop_formats


class ExternalFormats(unittest.TestCase):
    def test_round_trip_and_selective_restore(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "input"
            source.mkdir()
            (source / "empty").mkdir()
            (source / "sample.txt").write_bytes(b"sample data\n" * 1000)
            for fmt in ("tar", "tar.gz", "tar.bz2", "tar.xz", "zip", "jar"):
                with self.subTest(format=fmt):
                    archive = root / ("archive." + fmt)
                    nop_formats.pack([source], archive, fmt)
                    target = root / ("restored-" + fmt)
                    nop_formats.read(archive, fmt, dst=target, only="sample.txt")
                    self.assertEqual(target.read_bytes(), (source / "sample.txt").read_bytes())

    def test_invalid_archive_does_not_publish(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "broken.zip"
            archive.write_bytes(b"not a zip")
            target = root / "output"
            with self.assertRaises((ValueError, OSError)):
                nop_formats.read(archive, "zip", dst=target)
            self.assertFalse(target.exists())
