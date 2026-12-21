# SPDX-License-Identifier: GPL-3.0-only
"""Grouped-file restores must finish safely before publication."""
import errno
import hashlib
import importlib.util
from itertools import count
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import nop_archive as a


def group(rows):
    logical = b"".join(b"F" + bytes([len(name)]) + name + a.FILE_SIZE.pack(len(data)) + data
                       for name, data in rows)
    return a._encode_solid(rows, "fast"), logical


def directory(name):
    # Put a file inside so that moving a sibling to free an alias must also
    # preserve the sibling's descendants.
    header = b"D" + bytes([len(name)]) + name + b"F\x01x" + a.FILE_SIZE.pack(1)
    return header + a.BLOCK_HEADER.pack(0, 1) + b"yE", header + b"yE"


def archive(*parts):
    root = a.MAGIC + b"D"
    digest = hashlib.sha256(root + b"".join(logical for _, logical in parts) + b"E").digest()
    return root + b"".join(wire for wire, _ in parts) + b"E" + digest


@unittest.skipUnless(sys.platform in ("win32", "darwin"), "Windows or macOS grouped-file writer")
class ParallelRestore(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.arc, self.out = self.tmp / "files.nop", self.tmp / "out"
        self.rows = [(f"item{i:04d}".encode(), str(i).encode() if i else b"") for i in range(301)]
        self.arc.write_bytes(archive(group(self.rows)))
        self.events = []

    def restore(self, **options):
        a.unpack(self.arc, self.out, progress=self.events.append, **options)

    def assert_clean_failure(self):
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.tmp.glob(".nop-*")))
        self.assertNotIn("done", [event["stage"] for event in self.events])

    def test_grouped_and_selective_restore(self):
        self.rows.append(("Ürün.txt".encode(), b"end"))
        self.arc.write_bytes(archive(group(self.rows)))
        digest = a.verify(self.arc, stats=True)["sha256"]
        with patch.object(a, "_write_batch", wraps=a._write_batch) as batch:
            self.restore(expected_sha256=digest, max_entries=len(self.rows) + 1,
                         max_bytes=sum(len(data) for _, data in self.rows))
            batch.assert_called()
        self.assertEqual({p.name: p.read_bytes() for p in self.out.iterdir()},
                         {name.decode(): data for name, data in self.rows})
        self.assertEqual(self.events[-1]["stage"], "done")
        selected = self.tmp / "selected"
        a.unpack(self.arc, selected, only="Ürün.txt", expected_sha256=digest)
        self.assertEqual(selected.read_bytes(), b"end")

    def test_aliases_within_group_and_between_files_and_directories(self):
        first, last = b"A boundary case here.txt", b"ZMANYL~1.TXT"
        rows = [(b"A very long filename.txt", b"long"), (b"ABOUND~1.TXT", b"short"),
                (b"AVERYL~1.TXT", b"other")] + self.rows + [(b"Z many long letters.txt", b"last")]
        self.arc.write_bytes(archive(directory(first), group(rows), directory(last)))
        self.restore()
        # Reading a short path by name can hide a missing file when NTFS
        # resolves it to a long sibling. Compare enumerated names as well.
        expected = {name.decode(): data for name, data in rows}
        expected.update({first.decode() + "/x": b"y", last.decode() + "/x": b"y"})
        actual = {p.relative_to(self.out).as_posix(): p.read_bytes()
                  for p in self.out.rglob("*") if p.is_file()}
        self.assertEqual(actual, expected)

    def test_worker_failure_after_partial_write(self):
        write = a._write_batch

        def fail(rows):
            if any(Path(path).name == "item0123" for path, _ in rows):
                write(rows[:1])
                raise OSError(errno.ENOSPC, "simulated disk full")
            return write(rows)

        with patch.object(a, "_write_batch", fail), self.assertRaises(OSError) as raised:
            self.restore()
        self.assertEqual(raised.exception.errno, errno.ENOSPC)
        self.assert_clean_failure()

    def test_short_write(self):
        write_exact = a._write_exact

        def partial(target, data):
            if data == b"123":
                class Partial:
                    def write(self, chunk):
                        return target.write(chunk[:-1])
                return write_exact(Partial(), data)
            return write_exact(target, data)

        with patch.object(a, "_write_exact", partial), self.assertRaisesRegex(OSError, "Short write"):
            self.restore()
        self.assert_clean_failure()

    def test_checksum_failure_after_writing(self):
        wire = bytearray(self.arc.read_bytes())
        wire[-1] ^= 1
        self.arc.write_bytes(wire)
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            self.restore()
        self.assert_clean_failure()

    def test_progress_tracks_finished_writes_before_publication(self):
        samples = []

        def observe(event):
            self.events.append(event)
            if event["stage"] == "extract":
                self.assertFalse(self.out.exists())
                if event["eta"] is not None and event["percent"] > 0:
                    staged, = self.tmp.glob(".nop-*/result")
                    samples.append((event["percent"], len(list(staged.iterdir()))))

        # Even fast storage should exercise the meter's timed reporting path.
        with patch.object(a, "monotonic", side_effect=count()):
            a.unpack(self.arc, self.out, progress=observe)
        self.assertEqual(samples, sorted(samples))
        self.assertTrue(any(0 < pct < 99 and files == 256 for pct, files in samples))
        self.assertEqual(self.events[-1]["percent"], 100)
        self.assertTrue(self.out.is_dir())

    @unittest.skipUnless(importlib.util.find_spec("Cryptodome"), "PyCryptodomex required")
    def test_encrypted_full_restore_and_bad_tag(self):
        src = self.tmp / "source"
        src.mkdir()
        for name, data in self.rows:
            (src / name.decode()).write_bytes(data)
        self.arc = self.tmp / "sealed.nop"
        password = "public test passphrase"
        a.pack(src, self.arc, password=password)
        wire = self.arc.read_bytes()
        self.arc.write_bytes(wire[:-1] + bytes([wire[-1] ^ 1]))
        with self.assertRaises(ValueError):
            self.restore(password=password)
        self.assert_clean_failure()
        self.arc.write_bytes(wire)
        with patch.object(a, "_write_batch", wraps=a._write_batch) as batch:
            self.restore(password=password)
            batch.assert_called()
        self.assertEqual({p.name: p.read_bytes() for p in self.out.iterdir()},
                         {name.decode(): data for name, data in self.rows})

    def test_limits_and_invalid_names_in_late_group(self):
        first = group(self.rows)
        for name in (b"NUL", b"item0300", b"ITEM0300", b"../outside"):
            with self.subTest(name=name):
                self.arc.write_bytes(archive(first, group([(name, b"x"), (b"z", b"y")])))
                with self.assertRaises(ValueError):
                    self.restore()
                self.assert_clean_failure()
        self.arc.write_bytes(archive(first, group([(b"y", b"x"), (b"z", b"y")])))
        for limits in ({"max_entries": len(self.rows) + 2},
                       {"max_bytes": sum(len(data) for _, data in self.rows) + 1}):
            with self.subTest(limits=limits), self.assertRaises(ValueError):
                self.restore(**limits)
            self.assert_clean_failure()

    def test_cancel_after_first_completed_batch(self):
        write = a._write_batch
        cancelled = threading.Event()

        def cancel_after_write(rows):
            result = write(rows)
            cancelled.set()
            return result

        def check():
            if cancelled.is_set():
                raise InterruptedError("cancelled")

        token = a._cancel_check.set(check)
        self.addCleanup(a._cancel_check.reset, token)
        with patch.object(a, "_write_batch", cancel_after_write), self.assertRaises(InterruptedError):
            self.restore()
        self.assert_clean_failure()
