# SPDX-License-Identifier: GPL-3.0-only
from pathlib import Path
import struct
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import nop_archive
import nop_font
import nop_index
import nop_recovery
import nop_update
import nop_whole


def hinted_font():
    head = bytearray(54)
    head[50:52] = b"\x00\x01"
    offsets = [0]
    glyphs = bytearray()
    for i in range(2200):
        if i % 17 == 0:
            glyph = b""
        elif i % 29 == 0:
            glyph = b"\xff\xff" + b"\x00" * 16
        else:
            # One contour, two coincident points. The original repeat flag
            # and the instruction byte representation must both survive.
            hints = (bytes((0xB1, i % 251, 19, 0xB8, 1, 2, 0x40, 2, 5, 6)) * 19)
            glyph = (struct.pack(">hhhhhHH", 1, 0, 0, 0, 0, 1, len(hints))
                     + hints + b"\x39\x01" + bytes((i & 255,)))
        glyphs.extend(glyph)
        offsets.append(len(glyphs))
    tables = [(b"head", head), (b"glyf", glyphs + b"\x1f\x5f"),
              (b"maxp", struct.pack(">IH", 0x00010000, len(offsets)-1)),
              (b"loca", b"".join(struct.pack(">I", v) for v in offsets))]
    directory = bytearray(struct.pack(">IHHHH", 0x00010000, 4, 64, 2, 0))
    body = bytearray()
    for tag, data in tables:
        directory.extend(struct.pack(">4sIII", tag, 0, 76 + len(body), len(data)))
        body.extend(data)
    return bytes(directory + body)


class HintedFonts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.font = hinted_font()

    def test_exact_bytes_and_lane_bounds(self):
        frame = nop_font.encode(self.font, "balanced", 1)
        self.assertLess(len(frame), len(self.font))
        self.assertEqual(nop_font.decode(frame, len(self.font)), self.font)
        self.assertEqual(nop_font.encode(self.font, "balanced", 4), frame)
        with patch.object(nop_font, "_FAST_LANE", 1024):
            mixed = nop_font.encode(self.font, "balanced", 2)
        self.assertNotEqual(frame, mixed)
        self.assertEqual(nop_font.decode(mixed, len(self.font)), self.font)
        for damaged, size in [(frame[:-1], len(self.font)), (frame, len(self.font)-1),
                              (bytes([255])*8 + frame[8:], len(self.font)), (frame, 1<<29)]:
            with self.subTest(size=size), self.assertRaises(ValueError):
                nop_font.decode(damaged, size)
        self.assertIsNone(nop_font.encode(self.font[:128] + bytes(len(self.font)-128), "balanced", 1))

    def test_maximum_lanes_keep_the_existing_dictionary_and_portable_decoder(self):
        import nop_streamcodec
        lane = bytes(range(251)) * 18000  # Cross the 4 MiB dictionary boundary.
        with patch.object(nop_streamcodec, "_fl2", wraps=nop_streamcodec._fl2) as encode:
            method, payload = nop_font._dense_lane(lane)
            encode.assert_called_once_with(lane, 1, 6, 4 << 20)
        self.assertEqual(method, 0)
        self.assertEqual(nop_font._decode_lane((len(lane), method, payload)), lane)
        with patch.object(nop_streamcodec, "_get_library", return_value=None):
            frame = nop_font.encode(self.font, "max", 1)
            self.assertEqual(nop_font.decode(frame, len(self.font)), self.font)
        frame = nop_font.encode(self.font, "max", 1)
        self.assertEqual(nop_font.encode(self.font, "max", 4), frame)
        self.assertEqual(nop_font.decode(frame, len(self.font)), self.font)

    def test_native_glyph_split_matches_python_fallback(self):
        if nop_font._split_glyphs is None:
            self.skipTest("optional native numeric module is not built")
        native = nop_font._split(self.font)
        with patch.object(nop_font, "_split_glyphs", None):
            fallback = nop_font._split(self.font)
        self.assertEqual(native, fallback)
        frame = nop_font.encode(self.font, "balanced", 2)
        self.assertEqual(nop_font.decode(frame, len(self.font)), self.font)
        if nop_font._restore_glyphs is not None:
            with patch.object(nop_font, "_restore_glyphs", None):
                self.assertEqual(nop_font.decode(frame, len(self.font)), self.font)

    def test_xor_hint_lane_transform_and_python_decode_fallback(self):
        raw = bytes((i * 17 + i // 13) & 255 for i in range(8192))
        transformed = bytes([raw[0]]) + bytes(a ^ b for a, b in zip(raw[1:], raw))
        fake_native = SimpleNamespace(decode_lane=lambda payload, size: transformed)
        with patch.object(nop_font, "_font_xor_delta", None), \
                patch("nop_repack._native", fake_native):
            self.assertEqual(
                nop_font._decode_lane((len(raw), nop_font._BROTLI_XOR, b"wire")), raw)
        if nop_font._font_xor_delta is not None:
            self.assertEqual(nop_font._font_xor_delta(transformed, True), raw)
            if nop_font._font_xor_delta_is_beneficial is not None:
                monotonic = bytes(i & 255 for i in range(8192))
                self.assertTrue(nop_font._font_xor_delta_is_beneficial(monotonic))

    def test_archive_index_and_limits(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = base/"files"
            folder.mkdir()
            name = "örnek-font.bin"
            (folder/name).write_bytes(self.font)
            (folder/"boş").mkdir()
            archive, index = base/"font.nop", base/"font.nopi"
            nop_archive.pack(folder, archive, verify_output=True)
            self.assertEqual(nop_archive.verify(archive,stats=True)["blocks"], {nop_whole.FONT: 1})
            nop_index.build_index(archive, index)
            nop_index.extract_indexed(archive, base/"selected", index=index, only=name)
            self.assertEqual((base/"selected").read_bytes(), self.font)
            with self.assertRaises(ValueError):
                nop_archive.unpack(archive, base/"limited", max_bytes=len(self.font)-1)
            self.assertFalse((base/"limited").exists())
            nop_archive.unpack(archive, base/"out")
            self.assertEqual((base/"out"/name).read_bytes(), self.font)
            self.assertTrue((base/"out"/"boş").is_dir())

    def test_brotli_lane_consumes_all_input_and_exact_output(self):
        from nop_repack import _native
        if _native is None:
            self.skipTest("optional native Brotli codec is not built")
        data = (bytes(range(193)) + b"glyph") * 1000
        wire = _native.encode_lane(data)
        self.assertIsNotNone(wire)
        self.assertEqual(_native.decode_lane(wire, len(data)), data)
        for payload, size in ((wire[:-1], len(data)), (wire + b"x", len(data)),
                              (wire, len(data) - 1), (wire, len(data) + 1)):
            with self.subTest(length=len(payload), size=size), self.assertRaises(ValueError):
                _native.decode_lane(payload, size)

    def test_concurrent_tree_restore_hash_order_and_atomic_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = base / "mixed"
            folder.mkdir()
            for i in range(5):
                (folder / f"{i}.ttf").write_bytes(self.font + bytes([i]))
                (folder / f"{i}z.txt").write_bytes(bytes([i]) * 1000)
            archive = base / "mixed.nop"
            nop_archive.pack(folder, archive)
            digest = nop_archive.verify(archive, stats=True)["sha256"]
            for budget in (1 << 20, 96 << 20):
                dst = base / str(budget)
                with patch.object(nop_archive._OrderedRestore, "MAX_BYTES", budget):
                    events = []
                    nop_archive.unpack(archive, dst, expected_sha256=digest, progress=events.append)
                    self.assertEqual(events[-1]["stage"], "done")
                self.assertEqual({f.name: f.read_bytes() for f in dst.iterdir()},
                                 {f.name: f.read_bytes() for f in folder.iterdir()})
            wire = bytearray(archive.read_bytes())
            wire[-1] ^= 1
            archive.write_bytes(wire)
            with self.assertRaisesRegex(ValueError, "checksum"):
                nop_archive.unpack(archive, base / "damaged")
            self.assertFalse((base / "damaged").exists())
            self.assertEqual(list(base.glob(".nop-*")), [])

    def test_update_and_recovery_preserve_independent_frames(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / "input.ttf"
            source.write_bytes(self.font)
            old, new = base / "old.nop", base / "new.nop"
            nop_archive.pack(source, old)
            source.write_bytes(self.font + b"suffix after font tables")
            nop_archive.pack(source, new)
            self.assertEqual(nop_archive.verify(new, stats=True)["blocks"], {nop_whole.FONT: 1})
            update, rebuilt = base / "update.nopd", base / "rebuilt.nop"
            nop_update.create_patch(old, new, update)
            nop_update.apply_patch(old, update, rebuilt)
            self.assertEqual(rebuilt.read_bytes(), new.read_bytes())
            parity, repaired = base / "backup.nopr", base / "repaired.nop"
            nop_recovery.protect(new, parity)
            wire = bytearray(new.read_bytes())
            wire[len(wire)//2] ^= 7
            rebuilt.write_bytes(wire)
            nop_recovery.repair(rebuilt, repaired, recovery=parity)
            self.assertEqual(repaired.read_bytes(), new.read_bytes())
