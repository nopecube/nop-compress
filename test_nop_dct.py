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
            self.assertEqual(encoded[:4], b"NJD4")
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
        for _ in range(648):
            symbols = frame[pos]
            pos += 1
            for _ in range(symbols):
                tag = frame[pos]
                pos += 1 + (tag >> 5 == 7) + ((tag & 31) >= 28)
        # Tables are shared once and are outside all packet lengths.
        sizes = [struct.unpack_from("<I", frame, 20 + i * 12)[0] for i in range(6)]
        self.assertEqual(pos + sum(sizes), len(frame))
        self.assertTrue(all(n >= 32 and n % 4 == 0 for n in sizes))
        for offset, count in ((4, 4), (12, 4), (16, 4), (20, 4), (84, 2),
                              (start, 1), (pos, 8), (pos + 8, 8),
                              (pos + 16, 8), (pos + 24, 8)):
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

    def test_thirteen_bit_signed_dc_residuals(self):
        import random

        def marker(tag, data):
            return bytes((255, tag)) + struct.pack(">H", len(data) + 2) + data

        # 3-bit DC code, 11-bit difference, two 4-bit AC codes and a
        # 10-bit amplitude. Two equal slopes force the extreme residuals.
        dc = bytes([0, 0, 1]) + bytes(13) + bytes([11])
        ac = bytes([0, 0, 0, 2]) + bytes(12) + bytes([0, 10])
        frame = struct.pack(">BHHB", 8, 1536, 2048, 3) + bytes.fromhex("01 11 00 02 11 00 03 11 00")
        header = (b"\xff\xd8" + marker(219, bytes(1) + bytes([1]) * 64) +
                  marker(192, frame) + marker(196, bytes(1) + dc + bytes([16]) + ac) +
                  marker(218, bytes.fromhex("03 01 00 02 00 03 00 00 3f 00")))
        rng = random.Random(738)
        blocks = [(2047, 1023)] * 6 + [(0, 0)] * 6
        blocks.extend((rng.randrange(2048), rng.randrange(1024))
                      for _ in range(192 * 256 * 3 - 12))
        scan = b"".join(struct.pack(">I", (d << 18) | (1 << 14) | (x << 4))
                        for d, x in blocks)
        image = header + scan.replace(b"\xff", b"\xff\x00") + b"\xff\xd9"
        frame = nop_repack._native.encode_dct(image, len(image), 6)
        self.assertEqual(frame[:4], b"NJD4")
        self.assertEqual(nop_repack.decode(frame, len(image)), image)

    def test_older_packets_remain_readable(self):
        # A deterministic old-style packet for all-zero coefficients. Each
        # block uses a 16-bit DC zero and a 16-bit end-of-block Huffman code.
        def marker(tag, data):
            return bytes((255, tag)) + struct.pack(">H", len(data) + 2) + data

        table = bytes(15) + bytes([1, 0])
        components = bytes.fromhex("01 11 00 02 11 00 03 11 00")
        frame = struct.pack(">BHHB", 8, 1536, 4096, 3) + components
        header = (b"\xff\xd8" + marker(219, bytes(1) + bytes([1]) * 64) +
                  marker(192, frame) + marker(196, bytes(1) + table + bytes([16]) + table) +
                  marker(218, bytes.fromhex("03 01 00 02 00 03 00 00 3f 00")))
        packet = b"".join(b"\1\0\0\x08" if c in (0, 3, 6, 24) else b"\0"
                          for c in range(42)) + struct.pack("<II", 65536, 65536)
        rows = 32
        span = rows * 512 * 3 * 4
        encoded = (b"NJD1" + struct.pack("<II", len(header), 0) +
                   struct.pack("<III", rows, span, len(packet)) * 6 + header + packet * 6)
        expected = header + bytes(span * 6) + b"\xff\xd9"
        self.assertEqual(nop_repack.decode(encoded, len(expected)), expected)
        packet = b"".join(b"\x01\x0f\x00\x08" if c in (0, 3, 6, 18) else b"\0"
                          for c in range(102)) + struct.pack("<QQ", 1 << 24, 1 << 24)
        encoded = (b"NJD2" + struct.pack("<II", len(header), 0) +
                   struct.pack("<III", rows * 512, span, len(packet)) * 6 + header + packet * 6)
        self.assertEqual(nop_repack.decode(encoded, len(expected)), expected)

        packet = b"".join(b"\x01\x1f\xff" if c in (0, 18, 36, 42) else b"\0"
                          for c in range(204)) + struct.pack("<4Q", *([1 << 24] * 4))
        encoded = (b"NJD3" + struct.pack("<II", len(header), 0) +
                   struct.pack("<III", rows * 512, span, len(packet)) * 6 + header + packet * 6)
        self.assertEqual(nop_repack.decode(encoded, len(expected)), expected)

        # NJD4 shares its models. A singleton with symbol zero occupies
        # all 1024 slots and needs no refill words, even in the final lane.
        states = struct.pack("<4Q", *([1 << 24] * 4))
        prefix = (b"NJD4" + struct.pack("<II", len(header), 0) +
                  struct.pack("<III", rows * 512, span, len(states)) * 6 + header)

        def shared(models):
            tables = b"".join(b"\x01\x1f\xff" if c in models else b"\0"
                              for c in range(648))
            return prefix + tables + states * 6

        active = {0, 18, 36, 48}
        self.assertEqual(nop_repack.decode(shared(active), len(expected)), expected)
        for missing in active:
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                nop_repack.decode(shared(active - {missing}), len(expected))

    def test_shared_model_offsets_for_long_zero_runs(self):
        # Each block has a zero DC, three ZRLs (positions 1, 17, 33)
        # and an implicit EOB. The AC tables have full mass on symbol F0.
        def marker(tag, data):
            return bytes((255, tag)) + struct.pack(">H", len(data) + 2) + data

        dc = bytes(15) + bytes([1, 0])
        ac = bytes(15) + bytes([2, 240, 0])
        frame = struct.pack(">BHHB", 8, 1536, 2048, 3) + bytes.fromhex(
            "01 11 00 02 11 00 03 11 00")
        header = (b"\xff\xd8" + marker(219, bytes(1) + bytes([1]) * 64) +
                  marker(192, frame) + marker(196, bytes(1) + dc + bytes([16]) + ac) +
                  marker(218, bytes.fromhex("03 01 00 02 00 03 00 00 3f 00")))
        states = struct.pack("<4Q", *([1 << 24] * 4))
        units = 32 * 256
        strip = (bytes(9) + b"\1") * (units * 3)
        expected = header + strip * 6 + b"\xff\xd9"
        prefix = (b"NJD4" + struct.pack("<II", len(header), 0) +
                  struct.pack("<III", units, len(strip), len(states)) * 6 + header)

        def payload(count, active):
            tables = (b"\x01\x1f\xff" * 36 +
                      bytes([1, 31 + (count << 5), 255]) * 24 +
                      b"".join(b"\x01\xff\xf0\xff" if i in active else b"\0"
                               for i in range(60, 648)))
            return prefix + tables + states * 6

        contexts = {62, 230, 284, 356, 524, 578}
        self.assertEqual(nop_repack.decode(payload(3, contexts), len(expected)), expected)
        with self.assertRaises(ValueError):
            nop_repack.decode(payload(3, contexts - {578}), len(expected))
        # A fourth ZRL would move beyond the end of the block.
        with self.assertRaises(ValueError):
            nop_repack.decode(payload(4, range(60, 648)), len(expected))

    def test_count_fields_and_restart_alignment(self):
        raw = restart_image()
        frame = nop_repack._native.encode_dct(raw, len(raw), 6)
        units = [struct.unpack_from("<I", frame, 12 + i * 12)[0] for i in range(6)]
        self.assertEqual(sum(units), 192 * 256)
        self.assertTrue(all(n % 256 == 0 for n in units))
        # Keep the total unchanged but move a boundary away from its restart.
        bad = bytearray(frame)
        struct.pack_into("<I", bad, 12, units[0] + 1)
        struct.pack_into("<I", bad, 24, units[1] - 1)
        with self.assertRaises(ValueError):
            nop_repack.decode(bytes(bad), len(raw))
        h, t = struct.unpack_from("<II", frame, 4)
        start = 84 + h + t
        for tag in (b"\x01\xf0\x01", b"\x01\x0f\x00\x00",
                    b"\x01\xcf\x00\x08", b"\x01\x0f\x01\x08"):
            damaged = frame[:start] + tag + frame[start+len(tag):]
            with self.assertRaises(ValueError):
                nop_repack.decode(damaged, len(raw))

    def test_stuffed_output_cannot_overrun_adjacent_packet(self):
        for raw in (mixed_coefficients_jpeg(), restart_image()):
            self.assertIn(b"\xff\x00", raw)
            frame = nop_repack._native.encode_dct(raw, len(raw), 6)
            # A matching overall output length cannot make either packet
            # borrow room from its neighbor, even for a final stuffed byte.
            first, = struct.unpack_from("<I", frame, 16)
            second, = struct.unpack_from("<I", frame, 28)
            self.assertGreater(first, 4096)
            for shift in (-8, -1, 1, 8):
                bad = bytearray(frame)
                struct.pack_into("<I", bad, 16, first + shift)
                struct.pack_into("<I", bad, 28, second - shift)
                with self.subTest(shift=shift), self.assertRaises(ValueError):
                    nop_repack.decode(bytes(bad), len(raw))

    def test_compensating_counts_must_match_entropy_packet_boundaries(self):
        raw = mixed_coefficients_jpeg()
        frame = bytearray(nop_repack._native.encode_dct(raw, len(raw), 3))
        for off, delta in ((12, 1), (24, -1)):
            units, = struct.unpack_from("<I", frame, off)
            struct.pack_into("<I", frame, off, units + delta)
        with self.assertRaises(ValueError):
            nop_repack.decode(bytes(frame), len(raw))

    def test_hybrid_archive_and_compatibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "photo.jpg"
            src.write_bytes(mixed_coefficients_jpeg())
            for compatible in (False, True):
                archive = Path(tmp) / f"photo-{compatible}.nop"
                nop_archive.pack(src, archive, "hybrid", workers=3, compatible=compatible)
                stats = nop_archive.verify(archive, stats=True)
                self.assertEqual(15 in stats["blocks"], not compatible)
                self.assertEqual(b"NJD4" in archive.read_bytes(), not compatible)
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
