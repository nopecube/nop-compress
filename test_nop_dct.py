# SPDX-License-Identifier: GPL-3.0-only
"""Lossless parallel coding of baseline JPEG coefficients."""
from __future__ import annotations

import hashlib
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import nop_archive
import nop_repack
import nop_whole
from test_jpeg187 import mixed_coefficients_jpeg


def restart_image():
    raw = mixed_coefficients_jpeg()
    sos = raw.index(b"\xff\xda")
    scan = sos + 2 + struct.unpack_from(">H", raw, sos + 2)[0]
    row = raw[scan:scan + (len(raw) - scan - 6) // 192]
    assert row * 192 == raw[scan:-6]
    entropy = bytearray(row)
    for index in range(191):
        entropy.extend((255, 208 + index % 8))
        entropy.extend(row)
    return (raw[:sos] + b"\xff\xdd\x00\x04\x01\x00" +
            raw[sos:scan] + entropy + raw[-6:])


class SelectionTests(unittest.TestCase):
    def test_optional_codec_and_fast_fallback(self):
        head = b"\xff\xd8\xff"
        self.assertIsNone(nop_whole.encoder(head, 1 << 20, "fast"))
        self.assertIsNone(nop_whole.encoder(head, (8 << 20) + 1, "hybrid"))
        with patch.object(nop_repack, "_native", None):
            self.assertIsNone(nop_whole.encoder(head, 1 << 20, "hybrid"))
            with self.assertRaises(ValueError):
                nop_repack.decode(b"NJD1" + bytes(90), 1 << 20)


@unittest.skipUnless(hasattr(nop_repack._native, "encode_dct"), "native JPEG codec not built")
class ParallelDCT(unittest.TestCase):
    def test_worker_invariance_and_exact_reconstruction(self):
        for data in (mixed_coefficients_jpeg(), restart_image()):
            native = nop_repack._native
            encoded = native.encode_dct(data, len(data), 1)
            self.assertEqual(encoded[:4], b"NJD1")
            self.assertLess(len(encoded), len(data))
            for workers in (2, 4, 6):
                self.assertEqual(native.encode_dct(data, len(encoded), workers), encoded)
            self.assertIsNone(native.encode_dct(data, len(encoded) - 1))
            self.assertIsNone(native.encode_dct(data, len(data), 0))
            restored = nop_repack.decode(encoded, len(data))
            self.assertEqual(hashlib.sha256(restored).digest(), hashlib.sha256(data).digest())
            self.assertEqual(restored, data)

    def test_unrepresentable_scans_decline(self):
        good = restart_image()
        for data in (good.replace(b"\xff\xd0", b"\xff\xd1", 1),
                     good.replace(b"\xff\xc0", b"\xff\xc2", 1),
                     good.replace(b"\xff\x00", b"\xff\xd7", 1),
                     good[:-6], good + bytes(1021)):
            self.assertIsNone(nop_repack._native.encode_dct(data, len(data)))

    def test_reject_dimensions_models_and_truncation(self):
        data = restart_image()
        frame = nop_repack._native.encode_dct(data, len(data))
        size = len(data)
        head, tail = struct.unpack_from("<II", frame, 4)
        start = 84 + head + tail
        pos = start
        for _ in range(42):
            pos += 1 + 3 * frame[pos]
        for offset, count in ((4, 4), (12, 4), (16, 4), (20, 4), (84, 2),
                              (start + 2, 2), (pos, 4), (pos + 4, 4)):
            bad = frame[:offset] + bytes(count) + frame[offset + count:]
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                nop_repack.decode(bad, size)
        for bad in (frame[:83], frame[:-1], frame + b"x"):
            with self.assertRaises(ValueError):
                nop_repack.decode(bad, size)
        for length in (size - 1, size + 1, (8 << 20) + 1):
            with self.assertRaises(ValueError):
                nop_repack.decode(frame, length)
        with self.assertRaises(ValueError):
            nop_repack._native.decode(frame, size, size + (12 << 20) - 1)

    def test_hybrid_archive_and_compatibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "photo.jpg"
            src.write_bytes(mixed_coefficients_jpeg())
            for compatible in (False, True):
                archive = Path(tmp) / f"photo-{compatible}.nop"
                nop_archive.pack(src, archive, "hybrid", workers=3, compatible=compatible)
                stats = nop_archive.verify(archive, stats=True)
                self.assertEqual(15 in stats["blocks"], not compatible)
                self.assertEqual(b"NJD1" in archive.read_bytes(), not compatible)
                out = Path(tmp) / f"restored-{compatible}"
                nop_archive.unpack(archive, out)
                self.assertEqual(out.read_bytes(), src.read_bytes())

    def test_short_period_amplitudes_prefer_smaller_blocks(self):
        # Each block has a zero DC difference, one 8-bit AC and an EOB.
        def marker(tag, data):
            return bytes((255, tag)) + struct.pack(">H", len(data) + 2) + data

        dc = bytes(15) + bytes([1, 0])
        ac = bytes(15) + bytes([2, 0, 8])
        frame = struct.pack(">BHHB", 8, 512, 2048, 3) + bytes.fromhex("01 11 00 02 11 00 03 11 00")
        data = (b"\xff\xd8" + marker(219, bytes(1) + bytes([1]) * 64) +
                marker(192, frame) + marker(196, bytes(1) + dc + bytes([16]) + ac) +
                marker(218, bytes.fromhex("03 01 00 02 00 03 00 00 3f 00")) +
                bytes.fromhex("00 00 00 01 80 00 00") * (256 * 64 * 3) + b"\xff\xd9")
        self.assertIsNone(nop_repack._native.encode_dct(data, len(data)))
        with tempfile.TemporaryDirectory() as tmp:
            src, arc = Path(tmp) / "flat.jpg", Path(tmp) / "flat.nop"
            src.write_bytes(data)
            nop_archive.pack(src, arc, "hybrid", verify_output=True)
            self.assertLess(arc.stat().st_size, len(data) // 50)
            out = Path(tmp) / "roundtrip"
            nop_archive.unpack(arc, out)
            self.assertEqual(out.read_bytes(), data)

    def test_duplicate_jpegs_retain_block_references(self):
        data = mixed_coefficients_jpeg()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "pair"
            folder.mkdir()
            for name in ("first.jpg", "second.jpg"):
                (folder / name).write_bytes(data)
            for workers in (1, 3):
                arc = Path(tmp) / f"pair-{workers}.nop"
                nop_archive.pack(folder, arc, "hybrid", workers=workers)
                self.assertIn(255, nop_archive.verify(arc, stats=True)["blocks"])
                out = Path(tmp) / f"out-{workers}"
                nop_archive.unpack(arc, out)
                for name in ("first.jpg", "second.jpg"):
                    self.assertEqual((out / name).read_bytes(), data)
