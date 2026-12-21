# SPDX-License-Identifier: GPL-3.0-only
"""User-facing Windows CLI, file-tree fidelity and interrupted I/O scenarios."""

import errno
import gzip
import hashlib
import io
import itertools
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import wave
import zipfile
from contextlib import closing, contextmanager, redirect_stderr
from pathlib import Path
from unittest.mock import patch

import nop_archive as archive
from nop import main


PROJECT = Path(__file__).resolve().parent
CLI = [sys.executable, str(PROJECT / "nop.py")]


def contents(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None
            for p in root.rglob("*")}


class UsageScenarios(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nop-scenarios-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def run_cli(self, *arguments, program=CLI, encoding="utf-8", success=True):
        result = subprocess.run([*program, *map(str, arguments)], cwd=self.root,
                                capture_output=True, timeout=30,
                                env=dict(os.environ, PYTHONIOENCODING=encoding + ":strict"))
        if success:
            self.assertEqual(result.returncode, 0, result.stderr.decode(encoding, "replace"))
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(b"Traceback", result.stderr)
            self.assertTrue(result.stderr.strip())
        return result

    def check_default_names(self, program):
        src = self.root / "Işık, İpek ve ölçüm 01.txt"
        data = "İzmir\nEskişehir\n".encode("utf-8")
        src.write_bytes(data)
        self.run_cli("compress", src.name, program=program)
        arc = self.root / (src.name + ".nop")
        self.run_cli("test", arc.name, program=program)
        self.run_cli("extract", arc.name, program=program, success=False)
        self.assertEqual(src.read_bytes(), data)
        src.rename(self.root / "saved.txt")
        self.run_cli("extract", arc.name, program=program)
        self.assertEqual(src.read_bytes(), data)

    def test_python_cli_default_paths_and_existing_target(self):
        self.check_default_names(CLI)

    @unittest.skipUnless(os.name == "nt", "Windows batch launcher")
    def test_windows_cmd_default_paths_and_existing_target(self):
        self.check_default_names([str(PROJECT / "nop.cmd")])

    def test_redirected_windows_encoding_keeps_unicode_file_successful(self):
        source = self.root / "河.txt"
        source.write_bytes(b"sample")
        self.run_cli("c", source.name, encoding="cp1254")
        self.run_cli("x", source.name + ".nop", "-o", "河 copy.txt", encoding="cp1254")
        self.assertEqual((self.root / "河 copy.txt").read_bytes(), b"sample")

    def test_cli_errors_and_quota_leave_destination_available_for_retry(self):
        self.run_cli("c", "missing.txt", success=False)
        src = self.root / "records.txt"
        data = b"record\n" * 400
        src.write_bytes(data)
        self.run_cli("c", src.name, "-m", "invalid", success=False)
        self.run_cli("c", src.name, "-o", "missing/records.nop", success=False)
        self.run_cli("c", src.name)
        arc = src.name + ".nop"
        for limits in (["--max-bytes", "0"], ["--max-entries", "0"]):
            self.run_cli("x", arc, "-o", "restored", *limits, success=False)
            self.assertFalse((self.root / "restored").exists())
        self.run_cli("t", arc, "--max-bytes", len(data), "--max-entries", 1)
        self.run_cli("x", arc, "-o", "restored", "--max-bytes", len(data))
        self.assertEqual((self.root / "restored").read_bytes(), data)

    def test_mixed_tree_and_cross_file_repetition_in_all_modes(self):
        src = self.root / "aile arşivi"
        (src / "boş klasör").mkdir(parents=True)
        (src / "günlük").mkdir()
        csv = "saat;yer;değer\r\n" + "".join(f"{i};İzmir;{i % 10}\r\n" for i in range(1400))
        (src / "günlük" / "ölçü.csv").write_bytes(csv.encode())
        (src / "günlük" / "ölçü.gz").write_bytes(gzip.compress(csv.encode(), mtime=0))
        (src / "gri.pgm").write_bytes(b"P5\n16 16\n255\n" + bytes(range(256)))
        with wave.open(str(src / "ses.wav"), "wb") as audio:
            audio.setparams((1, 1, 8000, 0, "NONE", "not compressed"))
            audio.writeframes(bytes(range(256)) * 3)
        with zipfile.ZipFile(src / "çizelge.zip", "w") as packed:
            member = zipfile.ZipInfo("records.csv", date_time=(2020, 1, 1, 0, 0, 0))
            packed.writestr(member, csv.encode(), compress_type=zipfile.ZIP_DEFLATED)
        db_path = src / "kayıtlar.sqlite"
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("CREATE TABLE samples(city TEXT, reading INTEGER)")
            db.execute("INSERT INTO samples VALUES (?, ?)", ("İzmir", 17))
        nested_archive = src / "ölçü.nop"
        archive.pack(src / "günlük" / "ölçü.csv", nested_archive)
        (src / "empty.txt").touch()
        (src / "1 byte.dat").write_bytes(b"\xff")
        unique = random.Random(7811).randbytes(192 * 1024)
        (src / "foto kaynak.bin").write_bytes(unique)
        (src / "günlük" / "kopya.bin").write_bytes(unique)
        original = contents(src)
        for mode in ("fast", "balanced", "max"):
            with self.subTest(mode=mode):
                arc, dst = self.root / (mode + ".nop"), self.root / mode
                self.run_cli("c", src.name, "-m", mode, "-o", arc.name)
                self.assertLess(arc.stat().st_size, len(unique) + len(unique) // 4)
                listing = self.run_cli("l", arc.name).stdout.decode("utf-8")
                for name in ("ölçü.nop", "çizelge.zip", "kayıtlar.sqlite", "gri.pgm", "ses.wav"):
                    self.assertIn(name, listing)
                self.run_cli("t", arc.name)
                self.run_cli("x", arc.name, "-o", dst.name)
                self.assertEqual(contents(dst), original)
                with closing(sqlite3.connect(dst / db_path.name)) as db:
                    self.assertEqual(db.execute("SELECT city, reading FROM samples").fetchall(), [("İzmir", 17)])
                inner = self.root / (mode + ".csv")
                archive.unpack(dst / nested_archive.name, inner)
                self.assertEqual(inner.read_bytes(), csv.encode())

    def test_listing_nested_sizes_and_corrupt_footer(self):
        src = self.root / "kitaplık"
        nested = src / "öyküler"
        nested.mkdir(parents=True)
        (nested / "çizim.bin").write_bytes(b"x" * 1500)
        (src / "boş").mkdir()
        arc = self.root / "kitaplık.nop"
        archive.pack(src, arc)
        result = self.run_cli("list", arc.name)
        listing = result.stdout.decode("utf-8")
        self.assertIn("boş/", listing)
        self.assertRegex(listing, r"1,500\s+öyküler/çizim\.bin")
        self.assertIn("SHA-256", listing)
        with arc.open("r+b") as archive_file:
            archive_file.seek(-1, os.SEEK_END)
            last_byte = archive_file.read(1)
            archive_file.seek(-1, os.SEEK_END)
            archive_file.write(bytes([last_byte[0] ^ 1]))
        result = self.run_cli("l", arc.name, success=False)
        self.assertNotIn(b"SHA-256", result.stdout)
        self.assertEqual(set(self.root.iterdir()), {src, arc})

    def test_block_boundaries_and_empty_directory(self):
        src = self.root / "boundaries"
        src.mkdir()
        arc, dest = self.root / "empty.nop", self.root / "empty"
        archive.pack(src, arc)
        archive.unpack(arc, dest, max_bytes=0, max_entries=1)
        self.assertEqual(contents(dest), {})
        for size in (0, 1, 15, 16, archive.BLOCK - 1, archive.BLOCK, archive.BLOCK + 1):
            (src / f"{size}.bin").write_bytes(b"AB" * (size // 2) + b"Z" * (size % 2))
        arc, dest = self.root / "values.nop", self.root / "values"
        archive.pack(src, arc)
        archive.unpack(arc, dest)
        self.assertEqual(contents(dest), contents(src))

    def test_directory_depth_boundary_on_create_and_restore(self):
        src = self.root / "tree"
        leaf = src / "d1" / "d2" / "d3"
        leaf.mkdir(parents=True)
        (leaf / "report").write_bytes(b"kept")
        with patch.object(archive, "MAX_DEPTH", 3):
            ok = self.root / "ok.nop"
            archive.pack(src, ok)
            archive.unpack(ok, self.root / "ok")
            self.assertEqual(contents(src), contents(self.root / "ok"))
            (leaf / "extra").mkdir()
            with self.assertRaises(ValueError):
                archive.pack(src, self.root / "excess.nop")
        with patch.object(archive, "MAX_DEPTH", 2), self.assertRaises(ValueError):
            archive.unpack(ok, self.root / "excess")
        self.assertFalse((self.root / "excess.nop").exists())
        self.assertFalse((self.root / "excess").exists())
        self.assertEqual(list(self.root.glob(".nop-*")), [])

    def test_portable_unicode_name_byte_boundary(self):
        src = self.root / "names"
        src.mkdir()
        allowed = "ü" * 127 + "x"
        (src / allowed).write_bytes(b"255 bytes in the name")
        arc, dst = self.root / "names.nop", self.root / "names-again"
        archive.pack(src, arc)
        archive.unpack(arc, dst)
        self.assertEqual(contents(src), contents(dst))
        if os.name == "nt":
            (src / ("ü" * 128)).touch()
            with self.assertRaisesRegex(ValueError, "255"):
                archive.pack(src, self.root / "too long.nop")
            self.assertFalse((self.root / "too long.nop").exists())

    def test_pack_read_error_after_first_block_then_retry(self):
        src = self.root / "input"
        arc = self.root / "output.nop"
        data = b"A" * archive.BLOCK + b"tail"
        src.write_bytes(data)
        original_read = archive._read

        def fail_on_tail(stream, size):
            if stream.tell() == archive.BLOCK:
                raise OSError(errno.EIO, "simulated read failure")
            return original_read(stream, size)

        with patch.object(archive, "_read", fail_on_tail), self.assertRaises(OSError):
            archive.pack(src, arc)
        self.assertFalse(arc.exists())
        self.assertEqual(src.read_bytes(), data)
        self.assertEqual(list(self.root.glob(".nop-*")), [])
        archive.pack(src, arc)
        archive.verify(arc)

    def test_cli_cancellation_mid_pack_returns_interrupt_status(self):
        src = self.root / "active.bin"
        src.write_bytes(b"test data")
        dst = self.root / "cancelled.nop"
        message = io.StringIO()
        with patch.object(archive, "encode_block", side_effect=KeyboardInterrupt), redirect_stderr(message):
            status = main(["c", str(src), "-o", str(dst)])
        self.assertEqual(status, 130)
        self.assertTrue(message.getvalue().strip())
        self.assertEqual(src.read_bytes(), b"test data")
        self.assertFalse(dst.exists())
        self.assertEqual(list(self.root.glob(".nop-*")), [])

    def test_user_interrupt_after_first_extracted_file_then_retry(self):
        src = self.root / "docs"
        src.mkdir()
        (src / "a.txt").write_bytes(b"first payload")
        (src / "b.txt").write_bytes(b"second payload")
        arc, dst = self.root / "docs.nop", self.root / "restored"
        archive.pack(src, arc)
        original_file = archive._Reader.file

        def interrupt_after_file(reader, path, name):
            original_file(reader, path, name)
            self.assertEqual(path.read_bytes(), b"first payload")
            raise KeyboardInterrupt()

        with patch.object(archive._Reader, "file", interrupt_after_file), self.assertRaises(KeyboardInterrupt):
            archive.unpack(arc, dst)
        self.assertFalse(dst.exists())
        self.assertEqual(list(self.root.glob(".nop-*")), [])
        archive.unpack(arc, dst)
        self.assertEqual(contents(src), contents(dst))

    def test_output_disk_error_after_partial_write_then_retry(self):
        src, arc, dst = self.root / "src", self.root / "arc.nop", self.root / "dest"
        data = b"0123456789" * 800
        src.write_bytes(data)
        archive.pack(src, arc)
        path_open = Path.open

        @contextmanager
        def limited_output(path):
            with path_open(path, "xb") as stream:
                class FullDisk:
                    def write(self, block):
                        stream.write(block[:400])
                        raise OSError(errno.ENOSPC, "simulated output disk full")
                yield FullDisk()

        def open_with_full_disk(path, mode="r", *args, **kwargs):
            if mode == "xb" and path.name == "result":
                return limited_output(path)
            return path_open(path, mode, *args, **kwargs)

        with patch.object(Path, "open", open_with_full_disk), self.assertRaises(OSError) as raised:
            archive.unpack(arc, dst)
        self.assertEqual(raised.exception.errno, errno.ENOSPC)
        self.assertFalse(dst.exists())
        self.assertEqual(list(self.root.glob(".nop-*")), [])
        archive.unpack(arc, dst)
        self.assertEqual(dst.read_bytes(), data)

    def test_source_growing_during_compression_is_rejected(self):
        src, arc = self.root / "active", self.root / "active.nop"
        src.write_bytes(b"initial")
        encode = archive.encode_block

        def append_after_read(data, mode):
            with src.open("ab") as stream:
                stream.write(b" appended")
            return encode(data, mode)

        with patch.object(archive, "encode_block", append_after_read), self.assertRaises(ValueError):
            archive.pack(src, arc)
        self.assertEqual(src.read_bytes(), b"initial appended")
        self.assertFalse(arc.exists())
        self.assertEqual(list(self.root.glob(".nop-*")), [])

    @unittest.skipUnless(os.name == "nt", "Windows 8.3 name aliases")
    def test_old_archive_restores_both_a_long_name_and_a_literal_short_name(self):
        # Build a v1 archive independently of the current writer. A literal
        # 8.3 filename can coexist with the long sibling if it was made first.
        records = [(b"A very long filename.txt", b"long"), (b"AVERYL~1.TXT", b"short")]
        wire = bytearray(archive.MAGIC + b"D")
        logical = bytearray(wire)
        for name, data in records:
            meta = b"F" + bytes([len(name)]) + name + archive.FILE_SIZE.pack(len(data))
            logical.extend(meta + data)
            wire.extend(meta + archive.BLOCK_HEADER.pack(0, len(data)) + data)
        logical.extend(b"E")
        arc = self.root / "legacy.nop"
        arc.write_bytes(wire + b"E" + hashlib.sha256(logical).digest())
        dest = self.root / "restored"
        archive.verify(arc)
        read_file = archive._Reader.file

        def fail_after_short_name(reader, path, name):
            read_file(reader, path, name)
            if path.name == "AVERYL~1.TXT":
                raise OSError(errno.ENOSPC, "simulated extraction failure")

        with patch.object(archive._Reader, "file", fail_after_short_name), self.assertRaises(OSError):
            archive.unpack(arc, dest)
        self.assertFalse(dest.exists())
        self.assertFalse(list(self.root.glob(".nop-*")))
        archive.unpack(arc, dest)
        self.assertEqual(contents(dest), {k.decode(): v for k, v in records})

    @unittest.skipUnless(os.name == "nt", "Windows 8.3 name aliases")
    def test_literal_short_names_for_mixed_siblings_nested_and_scratch_collision(self):
        src = self.root / "tree"
        src.mkdir()
        # Real short names come first when assembling the source. The archive
        # has a prescribed lexical order that can reverse the creation order.
        child = src / "AVERYL~1.TXT"
        child.mkdir()
        (child / "report").write_bytes(b"inside short directory")
        (src / "AVERYL~2.TXT").write_bytes(b"second literal short name")
        (src / "A very long filename.txt").write_bytes(b"long sibling of short directory")
        (src / ".nop-name-existing").write_bytes(b"user file with a scratch-like name")
        (child / "ABOUND~1.TXT").write_bytes(b"nested literal short file")
        long_directory = child / "A boundary case here.txt"
        long_directory.mkdir()
        (long_directory / "report").write_bytes(b"inside long directory")
        arc, dest = self.root / "tree.nop", self.root / "restored"
        archive.pack(src, arc)

        # Force mkdtemp's first candidate to encounter the user's real file.
        candidate_names = tempfile._get_candidate_names
        with patch.object(tempfile, "_get_candidate_names",
                          side_effect=lambda: itertools.chain(("existing",), candidate_names())):
            archive.unpack(arc, dest)
        self.assertEqual(contents(src), contents(dest))

    @unittest.skipUnless(os.name == "nt", "NTFS junction")
    def test_windows_junction_is_rejected_and_its_target_is_preserved(self):
        src, outside = self.root / "tree", self.root / "other"
        src.mkdir()
        outside.mkdir()
        (outside / "marker").write_bytes(b"preserved")
        junction = src / "linked"
        subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(outside)],
                       check=True, capture_output=True, timeout=10)
        try:
            for candidate in (junction, src):
                with self.assertRaisesRegex(ValueError, "reparse"):
                    archive.pack(candidate, self.root / "junction.nop")
                self.assertFalse((self.root / "junction.nop").exists())
        finally:
            junction.rmdir()
        self.assertEqual((outside / "marker").read_bytes(), b"preserved")


if __name__ == "__main__":
    unittest.main()
