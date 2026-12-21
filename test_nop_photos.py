# SPDX-License-Identifier: GPL-3.0-only
"""Whole-file vs. scan-level sharing, malformed groups and selective restores."""

import hashlib
import os
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

import nop_archive
import nop_media
from test_nop_media import tree


def example(header, body):
    app = b"\xff\xe1" + (2 + len(header)).to_bytes(2, "big") + header
    return b"\xff\xd8" + app + b"\xff\xc2\x00\x02\xff\xda\x00\x02" + body + b"\xff\xd9"


class PhotoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "album"
        self.src.mkdir()
        self.arc = self.root / "backup.nop"
        self.out = self.root / "out"

    def test_separate_headers_exact_copies_and_global_quotas(self):
        body = random.Random(17).randbytes(nop_archive.BLOCK + 92)
        first = example(b"thumbnail\xff\xda\x00\x02", body)
        second = example(b"other", body)
        (self.src / "Balık").mkdir()
        (self.src / "Balık" / "1.jpg").write_bytes(first)
        (self.src / "2.jpg").write_bytes(second)
        (self.src / "copy.jpg").write_bytes(second)
        (self.src / "edited").write_bytes(b"sidecar")
        expected = tree(self.src)
        stats = nop_media.backup_media(self.src, self.arc, photos=True)
        digest = stats.pop("sha256")
        stats.pop("archive_bytes")
        self.assertEqual(stats["photo_groups"], 1)
        self.assertEqual(stats["photo_bytes"], len(body) + 6)
        self.assertEqual(stats["duplicates"], 1)
        self.assertEqual(stats["duplicate_bytes"], len(second))
        self.assertEqual(nop_media.list_media(self.arc, expected_sha256=digest), stats)
        for limits in (dict(max_bytes=stats["bytes"] - 1), dict(max_entries=len(expected)),
                       dict(expected_sha256="0" * 64)):
            with self.assertRaises(ValueError):
                nop_media.restore_media(self.arc, self.out, only="copy.jpg", **limits)
            self.assertFalse(self.out.exists())
        nop_media.restore_media(self.arc, self.out, expected_sha256=digest,
                                max_bytes=stats["bytes"], max_entries=len(expected) + 1)
        self.assertEqual(tree(self.out), expected)
        for i, member in enumerate(("copy.jpg", "Balık/1.jpg", "edited")):
            dst = self.root / str(i)
            nop_media.restore_media(self.arc, dst, only=member)
            self.assertEqual(dst.read_bytes(), expected[member])

    def test_changed_tail_bad_markers_and_singletons_keep_v1_bytes(self):
        body = random.Random(5).randbytes(16384)
        items = [example(b"one", body), example(b"two", body) + b"trailer",
                 example(b"three", body[:-1]), b"\xff\xd8\xff\xe2\x00\x01" + body]
        for i, data in enumerate(items):
            (self.src / str(i)).write_bytes(data)
        plain = self.root / "plain.nop"
        nop_media.backup_media(self.src, plain)
        result = nop_media.backup_media(self.src, self.arc, photos=True)
        self.assertEqual(result["photo_groups"], 0)
        self.assertEqual(self.arc.read_bytes(), plain.read_bytes())

    def test_group_limits_split_or_fall_back_without_losing_members(self):
        for i in range(5):
            (self.src / str(i)).write_bytes(example(bytes([i]), b"x" * 8192))
        with patch.object(nop_media, "_MAX_PHOTOS", 2):
            result = nop_media.backup_media(self.src, self.arc, photos=True)
        self.assertEqual(result["photo_groups"], 2)
        nop_media.restore_media(self.arc, self.out)
        self.assertEqual(tree(self.out), tree(self.src))

    def test_changed_skipped_tail_cancels_backup(self):
        paths = [self.src / name for name in ("a", "b")]
        for path in paths:
            path.write_bytes(example(path.name.encode(), b"x" * 8192))
        skipped = min(paths, key=lambda p: hashlib.sha256(p.read_bytes()).digest())
        original = nop_media._MediaReader.read

        def mutate(reader):
            result = original(reader)
            info = skipped.stat()
            skipped.write_bytes(skipped.read_bytes()[:-1] + b"!")
            os.utime(skipped, ns=(info.st_atime_ns, info.st_mtime_ns))
            return result

        with patch.object(nop_media._MediaReader, "read", mutate), self.assertRaises(ValueError):
            nop_media.backup_media(self.src, self.arc, photos=True)
        self.assertFalse(self.arc.exists())

    def test_invalid_group_rejected_when_outer_checksum_is_valid(self):
        for name in ("a", "b"):
            (self.src / name).write_bytes(example(name.encode(), b"x" * 8192))
        nop_media.backup_media(self.src, self.arc, photos=True)
        package = self.root / "raw"
        nop_archive.unpack(self.arc, package)
        manifest = package / "manifest.tsv"
        data = manifest.read_bytes()
        prefix, group = data.split(b"J\t")
        first, second = group.rstrip(b"\n").split(b"\t")
        invalid = [prefix, data + b"J\t" + group, data + b"D\tlate\n",
                   prefix + b"J\t" + first + b"\t" + first + b"\n",
                   data.replace(second, second.split(b":")[0] + b":9999999")]
        blob = next(package.glob("p-*"))
        for i, modified in enumerate([*invalid, data]):
            manifest.write_bytes(modified)
            if modified == data:
                blob.write_bytes(b"X" + blob.read_bytes()[1:])
            broken = self.root / f"bad{i}.nop"
            nop_archive.pack(package, broken)
            with self.assertRaises(ValueError):
                nop_media.restore_media(broken, self.out, only="b")
            self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob(".nop-*")))
