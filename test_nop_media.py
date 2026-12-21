# SPDX-License-Identifier: GPL-3.0-only
"""Local phone-folder backup, verified publication and logical restore limits."""

import hashlib
import os
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

import nop_archive
import nop_media as media


def tree(path):
    return {p.relative_to(path).as_posix(): p.read_bytes() if p.is_file() else None
            for p in path.rglob("*")}


class MediaTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.src = self.root / "DCIM"
        self.src.mkdir()
        self.backup = self.root / "photo.nop"
        self.restored = self.root / "restored"

    def test_growing_video_is_rejected_at_recorded_length(self):
        video = self.src / "camera.mov"
        video.write_bytes(b"frame")

        def read_while_recording(stream, size):
            self.assertEqual(size, 5)
            with video.open("ab") as recorder:
                recorder.write(b"frame")
            return nop_archive._read(stream, size)

        with patch.object(media, "_read", side_effect=read_while_recording) as reader:
            with self.assertRaisesRegex(ValueError, "source changed"):
                media.backup_media(self.src, self.backup)
            reader.assert_called_once()
        self.assertFalse(self.backup.exists())

    def test_distant_duplicates_sidecars_and_live_photo_pairs(self):
        image = random.Random(1).randbytes(nop_archive.BLOCK + 31)
        (self.src / "Balık.HEIC").write_bytes(image)
        (self.src / "Balık.MOV").write_bytes(b"motion")
        (self.src / "Balık.AAE").write_bytes(b"edits")
        (self.src / "Boş").mkdir()
        (self.src / "empty").touch()
        for n in range(40):
            (self.src / f"item-{n:02}.jpg").write_bytes(bytes([n]))
        (self.src / "Son").mkdir()
        (self.src / "Son" / "resim.jpg").write_bytes(image)
        before = tree(self.src)
        summary = media.scan_media(self.src)
        self.assertEqual(summary, {
            "files": 45, "bytes": 2 * len(image) + 51, "duplicates": 1,
            "duplicate_bytes": len(image), "groups": [["Balık.HEIC", "Son/resim.jpg"]],
        })
        result = media.backup_media(self.src, self.backup)
        self.assertEqual(result.pop("archive_bytes"), self.backup.stat().st_size)
        self.assertEqual(result.pop("sha256"), self.backup.read_bytes()[-32:].hex())
        self.assertEqual(result, summary)
        self.assertLess(self.backup.stat().st_size, len(image) + 16384)
        self.assertEqual(tree(self.src), before)
        entries = []
        nop_archive.verify(self.backup, on_entry=lambda name, size: entries.append(name))
        self.assertEqual(entries[:2], [".", "manifest.tsv"])
        self.assertEqual(len(entries), 2 + result["files"] - result["duplicates"])
        restored = media.restore_media(self.backup, self.restored, max_bytes=result["bytes"],
                                       max_entries=len(before) + 1)
        self.assertEqual(restored, {"bytes": result["bytes"], "files": 45})
        self.assertEqual(tree(self.restored), before)
        (self.restored / "Balık.HEIC").write_bytes(b"edited")
        self.assertEqual((self.restored / "Son" / "resim.jpg").read_bytes(), image)

    def test_verified_listing_and_single_copy_restore(self):
        (self.src / "A").mkdir()
        (self.src / "A" / "foto.jpg").write_bytes(b"photo")
        (self.src / "B").write_bytes(b"photo")
        (self.src / "C").write_bytes(b"video")
        media.backup_media(self.src, self.backup)
        listing = []
        visit = lambda name, size: listing.append((name, size))
        self.assertEqual(media.list_media(self.backup, on_entry=visit), media.scan_media(self.src))
        self.assertEqual(listing, [(".", None), ("A", None), ("A/foto.jpg", 5), ("B", 5), ("C", 5)])
        for path in ("a/foto.jpg", "A", "missing", "../B"):
            with self.assertRaises(ValueError):
                media.restore_media(self.backup, self.restored, only=path)
            self.assertFalse(self.restored.exists())
        with self.assertRaises(ValueError):
            media.restore_media(self.backup, self.restored, only="B", max_bytes=14)
        with patch.object(media.shutil, "copyfileobj", side_effect=AssertionError):
            result = media.restore_media(self.backup, self.restored, only="B")
            self.assertEqual(result, {"files": 1, "bytes": 5})
            self.assertEqual(self.restored.read_bytes(), b"photo")
        self.backup.write_bytes(self.backup.read_bytes()[:-1])
        listing.clear()
        with self.assertRaises(ValueError):
            media.list_media(self.backup, on_entry=visit)
        self.assertEqual(listing, [])
        with self.assertRaises(ValueError):
            media.restore_media(self.backup, self.root / "bad", only="B")
        self.assertFalse((self.root / "bad").exists())
        self.assertFalse(list(self.root.glob(".nop-*")))

    def test_root_only_and_new_destinations(self):
        media.backup_media(self.src, self.backup)
        self.assertEqual(media.restore_media(self.backup, self.restored, max_bytes=0, max_entries=1),
                         {"files": 0, "bytes": 0})
        self.assertTrue(self.restored.is_dir())
        with self.assertRaises(FileExistsError):
            media.restore_media(self.backup, self.restored)
        with self.assertRaises(FileExistsError):
            media.backup_media(self.src, self.backup)
        with self.assertRaises(ValueError):
            media.backup_media(self.src, self.src / "nested.nop")
        with self.assertRaises(ValueError):
            media.scan_media(self.backup)

    def test_quotas_include_all_copies_and_cleanup_all_partial_results(self):
        for n in range(3):
            (self.src / str(n)).write_bytes(b"x" * 8192)
        media.backup_media(self.src, self.backup)
        for size, count in ((24575, 4), (24576, 3), (-1, 4), (1, 0)):
            with self.assertRaises(ValueError):
                media.restore_media(self.backup, self.restored, max_bytes=size, max_entries=count)
            self.assertFalse(self.restored.exists())
        with patch.object(media.shutil, "copyfileobj", side_effect=OSError("full disk")):
            with self.assertRaises(OSError):
                media.restore_media(self.backup, self.restored)
        broken = bytearray(self.backup.read_bytes())
        broken[-1] ^= 1
        self.backup.write_bytes(broken)
        with self.assertRaises(ValueError):
            media.restore_media(self.backup, self.restored)
        self.assertFalse(self.restored.exists())
        self.assertFalse(list(self.root.glob(".nop-*")))

    def test_readback_checks_scanned_hash_despite_preserved_modification_time(self):
        source = self.src / "photo"
        source.write_bytes(b"one")
        write = media._Writer.file

        def change(writer, path, st):
            path.write_bytes(b"two")
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            write(writer, path, st)

        with patch.object(media._Writer, "file", change), self.assertRaises(ValueError):
            media.backup_media(self.src, self.backup)
        self.assertFalse(self.backup.exists())
        self.assertFalse(list(self.root.glob(".nop-*")))

    def test_mutating_duplicate_during_verification_cancels_publication(self):
        for name in ("a", "b"):
            (self.src / name).write_bytes(b"original")
        read = media._MediaReader.read

        def mutate(reader):
            result = read(reader)
            path = self.src / "b"
            info = path.stat()
            path.write_bytes(b"modified")  # Same size and mtime, despite different data
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
            return result

        with patch.object(media._MediaReader, "read", mutate), self.assertRaises(ValueError):
            media.backup_media(self.src, self.backup)
        self.assertFalse(self.backup.exists())

    def test_preserved_check_value_distinguishes_two_valid_backups(self):
        photo = self.src / "image"
        photo.write_bytes(b"first")
        expected = media.backup_media(self.src, self.backup)["sha256"]
        media.list_media(self.backup, expected_sha256=expected.upper())
        media.restore_media(self.backup, self.restored, only="image", expected_sha256=expected)
        self.assertEqual(self.restored.read_bytes(), b"first")
        photo.write_bytes(b"other")
        alternative = self.root / "other.nop"
        actual = media.backup_media(self.src, alternative)["sha256"]
        self.assertNotEqual(actual, expected)
        listing = []
        with self.assertRaises(ValueError):
            media.list_media(alternative, expected_sha256=expected, on_entry=lambda *x: listing.append(x))
        self.assertEqual(listing, [])
        for invalid in (expected, "", "z" * 64):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                media.restore_media(alternative, self.root / "failed", only="image", expected_sha256=invalid)
        self.assertFalse((self.root / "failed").exists())
        self.assertFalse(list(self.root.glob(".nop-*")))

    def test_sync_failure_prevents_readback_and_publication(self):
        (self.src / "clip").write_bytes(b"video")
        with patch.object(os, "fsync", side_effect=OSError("disk write failed")):
            with patch.object(media._MediaReader, "read") as read:
                with self.assertRaises(OSError):
                    media.backup_media(self.src, self.backup)
                read.assert_not_called()
        self.assertFalse(self.backup.exists())
        self.assertFalse(list(self.root.glob(".nop-*")))
        media.backup_media(self.src, self.backup)

    def test_archive_mutated_after_checksum_blocks_publication_and_listing(self):
        (self.src / "x").write_bytes(b"content")
        read = media._MediaReader.read

        def append(reader):
            result = read(reader)
            with open(reader.stream.name, "ab") as file:
                file.write(b"changed")
            return result

        with patch.object(media._MediaReader, "read", append), self.assertRaises(ValueError):
            media.backup_media(self.src, self.backup)
        self.assertFalse(self.backup.exists())
        media.backup_media(self.src, self.backup)
        good = self.backup.read_bytes()
        with patch.object(media._MediaReader, "read", append):
            with self.assertRaises(ValueError):
                media.restore_media(self.backup, self.restored, only="x")
            self.assertFalse(self.restored.exists())
            self.backup.write_bytes(good)
            entries = []
            with self.assertRaises(ValueError):
                media.list_media(self.backup, on_entry=lambda *x: entries.append(x))
            self.assertEqual(entries, [])
        self.assertFalse(list(self.root.glob(".nop-*")))

    def test_invalid_paths_missing_extra_and_wrong_objects(self):
        key = hashlib.sha256(b"abc").hexdigest()
        entry = f"F\tfile\t3\t{key}\n"
        cases = [(f"D\t{name}\n", None) for name in
                 ("../escape", "/abs", ".", "C:here", "missing/child", "NUL", "bad\\name")]
        cases.extend([("D\tAlbum\nD\talbum\n", None), (entry, None), (entry, b"xyz"),
                      (entry, b"xxxx"), ("", b"abc")])
        for index, (body, obj) in enumerate(cases):
            with self.subTest(body=body, object=obj):
                folder = self.src / str(index)
                folder.mkdir()
                (folder / "manifest.tsv").write_bytes(("NOP-MEDIA\t1\n" + body).encode())
                if obj is not None:
                    (folder / ("u-" + key)).write_bytes(obj)
                archive = self.root / f"bad-{index}.nop"
                nop_archive.pack(folder, archive)
                with self.assertRaises(ValueError):
                    media.restore_media(archive, self.restored)
                self.assertFalse(self.restored.exists())
        self.assertFalse((self.root / "escape").exists())
        self.assertFalse(list(self.root.glob(".nop-*")))
