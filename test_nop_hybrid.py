# SPDX-License-Identifier: GPL-3.0-only
"""Hybrid selection, reader compatibility and byte-exact restoration."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import nop
import nop_archive as archive
import nop_codec
import nop_repack
import nop_whole


class Hybrid(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "input"
        self.source.mkdir()

    @staticmethod
    def digest(root):
        return {p.relative_to(root): hashlib.sha256(p.read_bytes()).digest()
                for p in root.rglob("*") if p.is_file()}

    def test_cli_mode_is_nop_only(self):
        (self.source / "document").write_bytes(b"hello world\n" * 500)
        target = self.root / "sample.nop"
        other = self.root / "other.zip"
        command = ["--lang", "en", "c", str(self.source), "-m", "hybrid", "-o"]
        errors = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(errors):
            self.assertEqual(nop.main([*command, str(target), "--verify"]), 0)
            self.assertEqual(nop.main([*command, str(other)]), 1)
        self.assertIn("Hybrid mode requires the NOP format", errors.getvalue())
        self.assertFalse(other.exists())
        archive.unpack(target, self.root / "out")
        self.assertEqual(self.digest(self.source), self.digest(self.root / "out"))

    def test_stats_name_native_and_escape_methods(self):
        stream = io.StringIO()
        with redirect_stdout(stream):
            nop._show_stats({"source_bytes": 1, "archive_bytes": 2, "sha256": "0" * 64,
                             "blocks": {14: 1, 15: 1, 16: 1, 17: 1}})
        for name in ("NOP Stream", "Brunsli", "TrueType", "JPEG NJE1"):
            self.assertIn(name, stream.getvalue())

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_jpeg_runs"),
                         "requires the optional native JPEG block encoder")
    def test_jpeg_runs_keep_entropy_bytes_without_native_decoder(self):
        rng = random.Random(9928)
        data = (b"\xff\xd8\xff" + rng.randbytes((1 << 20) - 3) +
                rng.randbytes(9000) + b"\xff\x00\x05\xaa" * 50000 + b"\xff\xd9")
        (self.source / "scan.jpg").write_bytes(data)
        sizes = []
        native = nop_repack._native
        for mode in ("fast", "hybrid"):
            archive_path = self.root / (mode + ".nop")
            archive.pack(self.source, archive_path, mode, workers=1)
            sizes.append(archive_path.stat().st_size)
            with patch.object(nop_repack, "_native", None):
                stats = archive.verify(archive_path, stats=True)
                method = (nop_codec.JPEG_ESCAPES if hasattr(native, "encode_jpeg_escapes")
                          else nop_codec.DEFLATE)
                self.assertEqual(method in stats["blocks"], mode == "hybrid")
                archive.unpack(archive_path, self.root / mode)
            self.assertEqual(self.digest(self.root / mode), self.digest(self.source))
        self.assertLess(sizes[1], sizes[0] - 150000)

    def test_dense_group_and_compatible_roundtrip(self):
        for i in range(180):
            (self.source / f"part-{i:04d}").write_bytes(f"id,{i},shared-value\n".encode())
        (self.source / "empty").write_bytes(b"")
        expected = self.digest(self.source)
        with patch.object(archive, "_encode_solid", wraps=archive._encode_solid) as call:
            for workers in (1, 3):
                path = self.root / f"hybrid-{workers}.nop"
                archive.pack(self.source, path, "hybrid", workers=workers, verify_output=True)
                self.assertEqual(call.call_args.args[1], "max")
                self.assertIn(archive.SOLID, archive.verify(path, stats=True)["blocks"])
                restored = self.root / f"decoded-{workers}"
                archive.unpack(path, restored)
                self.assertEqual(self.digest(restored), expected)
            self.assertEqual((self.root / "hybrid-1.nop").read_bytes(), path.read_bytes())
        path = self.root / "compatible.nop"
        archive.pack(self.source, path, "hybrid", workers=2, compatible=True)
        self.assertNotIn(archive.SOLID, archive.verify(path, stats=True)["blocks"])
        archive.unpack(path, self.root / "plain")
        self.assertEqual(self.digest(self.root / "plain"), expected)

    def test_fast_noise_dense_text_and_references_without_extensions(self):
        rng = random.Random(829)
        noise = rng.randbytes(85000)
        dense = b"".join(f"row {i:06d} | density test\n".encode() for i in range(500))
        self.assertEqual(nop_codec.encode_block(noise, "hybrid"), nop_codec.encode_block(noise, "fast"))
        self.assertEqual(nop_codec.encode_block(dense, "hybrid"), nop_codec.encode_block(dense, "max"))
        with patch.object(nop_repack, "_native", None):
            for i, raw in enumerate((noise, noise, dense, b"\xff\xd8\xff" + noise)):
                (self.source / str(i)).write_bytes(raw)
            self.assertIsNone(nop_whole.encoder(b"\0\1\0\0", 1 << 20, "hybrid"))
            path = self.root / "fallback.nop"
            archive.pack(self.source, path, "hybrid", workers=3)
            self.assertIn(255, archive.verify(path, stats=True)["blocks"])
            archive.unpack(path, self.root / "out")
            self.assertEqual(self.digest(self.source), self.digest(self.root / "out"))
            damaged = bytearray(path.read_bytes())
            damaged[-1] ^= 1
            path.write_bytes(damaged)
            with self.assertRaises(ValueError):
                archive.unpack(path, self.root / "damaged")
            self.assertFalse((self.root / "damaged").exists())
