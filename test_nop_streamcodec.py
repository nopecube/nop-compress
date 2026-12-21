# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the optional large-file LZMA2 frame."""
import lzma
import os
from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile

import nop_archive
import nop_index
import nop_streamcodec as streamcodec
import nop_whole


class StreamCodec(unittest.TestCase):
    @staticmethod
    def _candidate_data(size):
        rng = random.Random(8128)
        noisy = rng.randbytes(48 << 10)
        pattern = noisy + (b"periodic-material-" * 910)[:16 << 10]
        return (pattern * ((size + len(pattern) - 1) // len(pattern)))[:size]

    def test_candidate_uses_bounded_sample_and_skips_unhelpful_inputs(self):
        repeated = b"ABCD" * (streamcodec.SAMPLE_SIZE // 4)
        useful = self._candidate_data(streamcodec.SAMPLE_SIZE)
        self.assertTrue(streamcodec.candidate(useful, streamcodec.MIN_INPUT))
        self.assertFalse(streamcodec.candidate(repeated, streamcodec.MIN_INPUT))
        self.assertFalse(streamcodec.candidate(os.urandom(streamcodec.SAMPLE_SIZE),
                                               streamcodec.MIN_INPUT))
        for signature in (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"PK\x03\x04",
                          b"\x1f\x8b", b"\xfd7zXZ\x00", b"\x28\xb5\x2f\xfd",
                          b"wOF2"):
            with self.subTest(signature=signature):
                self.assertFalse(streamcodec.candidate(
                    signature + useful[len(signature):], streamcodec.MIN_INPUT))
        self.assertFalse(streamcodec.candidate(repeated, streamcodec.MIN_INPUT - 1))
        self.assertFalse(streamcodec.candidate(repeated, streamcodec.MAX_INPUT + 1))
        self.assertFalse(streamcodec.candidate(b"short", streamcodec.MIN_INPUT))
        self.assertFalse(streamcodec.candidate("not bytes", streamcodec.MIN_INPUT))

    def test_library_search_is_package_relative_when_frozen(self):
        bundle = Path.cwd() / "NOP" / "_internal"
        with patch.object(sys, "frozen", True, create=True), \
             patch.object(sys, "_MEIPASS", str(bundle), create=True), \
             patch.dict(os.environ, {"NOP_FAST_LZMA2_LIBRARY": "relative/libfast-lzma2.dylib"}):
            candidates = list(streamcodec._library_candidates())
        self.assertTrue(candidates)
        self.assertTrue(all(Path(path).parent == bundle / "native" for path in candidates))

    def test_embedded_or_native_module_ignores_developer_override(self):
        native = Path.cwd() / "NOP" / "native"
        override = str(Path.cwd() / "outside" / "codec.dll")
        with patch.object(streamcodec, "__file__", str(native / "nop_streamcodec.so")), \
             patch.object(sys, "frozen", False, create=True), \
             patch.dict(os.environ, {"NOP_FAST_LZMA2_LIBRARY": override}):
            candidates = list(streamcodec._library_candidates())
        self.assertNotIn(override, candidates)
        self.assertEqual(Path(candidates[0]).parent, native)

    def test_archived_source_pin_and_license_hash_validate(self):
        import importlib.util
        from pathlib import Path
        build_script = Path(__file__).parent / "installer" / "build-fast-lzma2.py"
        spec = importlib.util.spec_from_file_location("build_fast_lzma2", build_script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            source = module._source_checkout(None, Path(temp))
            self.assertEqual((source / ".pinned-commit").read_text(), module.LOCK["commit"])
            self.assertTrue((source / "fast-lzma2.h").is_file())

    def test_source_override_must_be_absolute(self):
        with patch.object(sys, "frozen", False, create=True), \
             patch.dict(os.environ, {"NOP_FAST_LZMA2_LIBRARY": "relative/libfast-lzma2.dylib"}):
            candidates = list(streamcodec._library_candidates())
        self.assertFalse(any(path == "relative/libfast-lzma2.dylib" for path in candidates))

    def test_encode_returns_none_when_optional_encoder_is_unavailable(self):
        sample = self._candidate_data(streamcodec.MIN_INPUT)
        with patch.object(streamcodec, "_get_library", return_value=None):
            self.assertIsNone(streamcodec.encode(sample, "balanced", 2))

    def test_encode_decode_and_standard_lzma_interoperability(self):
        if not streamcodec.available():
            self.skipTest("optional Fast-LZMA2 library is not installed")
        raw = self._candidate_data(streamcodec.MIN_INPUT)
        self.assertTrue(streamcodec.candidate(raw[:streamcodec.SAMPLE_SIZE], len(raw)))
        payload = streamcodec.encode(raw, "balanced", 4)
        self.assertIsNotNone(payload)
        self.assertLess(len(payload), len(raw))
        self.assertTrue(payload.startswith(streamcodec.MAGIC))
        self.assertEqual(streamcodec.decode(payload, len(raw)), raw)

    def test_archive_verify_unpack_and_selected_indexed_restore(self):
        if not streamcodec.available():
            self.skipTest("optional Fast-LZMA2 library is not installed")
        raw = self._candidate_data(streamcodec.MIN_INPUT)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "input"
            source.mkdir()
            (source / "sample.bin").write_bytes(raw)
            archive = root / "stream.nop"
            index = root / "stream.nopi"
            output = root / "selected.bin"
            restored = root / "restored"
            nop_archive.pack(source, archive, mode="balanced", verify_output=True)
            stats = nop_archive.verify(archive, stats=True)
            self.assertEqual(stats["blocks"], {nop_whole.STREAM: 1})
            nop_index.build_index(archive, index)
            nop_index.extract_indexed(archive, output, index=index, only="sample.bin")
            self.assertEqual(output.read_bytes(), raw)
            nop_archive.unpack(archive, restored)
            self.assertEqual((restored / "sample.bin").read_bytes(), raw)

    def test_frame_rejects_wrong_size_truncation_trailing_data_and_bad_property(self):
        if not streamcodec.available():
            self.skipTest("optional Fast-LZMA2 library is not installed")
        raw = self._candidate_data(streamcodec.MIN_INPUT)
        payload = streamcodec.encode(raw, "fast", 2)
        self.assertIsNotNone(payload)
        with self.assertRaisesRegex(ValueError, "size, terminator"):
            streamcodec.decode(payload, len(raw) - 1)
        with self.assertRaises(ValueError):
            streamcodec.decode(payload[:-1], len(raw))
        with self.assertRaisesRegex(ValueError, "size, terminator"):
            streamcodec.decode(payload + b"tail", len(raw))
        bad_property = bytearray(payload)
        bad_property[len(streamcodec.MAGIC)] = 255
        with self.assertRaisesRegex(ValueError, "dictionary property"):
            streamcodec.decode(bad_property, len(raw))
        with self.assertRaisesRegex(ValueError, "invalid Fast-LZMA2 frame"):
            streamcodec.decode(b"bad", len(raw))

    def test_parallel_resets_are_exact_and_trailing_data_is_rejected(self):
        filters = [{"id": lzma.FILTER_LZMA2, "dict_size": 1 << 20}]
        def part(data):
            return lzma.compress(data, format=lzma.FORMAT_RAW, filters=filters)[:-1]
        left, right = b"left" * (1 << 20), b"right" * (1 << 20)
        # A compressor can emit a full reset at any LZMA2 chunk boundary.
        frame = streamcodec.MAGIC + bytes([16]) + part(left) + part(right) + b"\0"
        size = len(left) + len(right)
        self.assertEqual(len(streamcodec._partitions(frame, size)), 2)
        self.assertEqual(streamcodec.decode(frame, size), left + right)
        for invalid in (frame[:-1], frame + b"x", frame + b"\0"):
            with self.subTest(length=len(invalid)), self.assertRaises(ValueError):
                streamcodec.decode(invalid, size)

    def test_api_rejects_unsupported_mode_workers_and_sizes(self):
        raw = b"A" * streamcodec.MIN_INPUT
        with self.assertRaisesRegex(ValueError, "compression mode"):
            streamcodec.encode(raw, "extreme", 1)
        for workers in (0, -1, 33, True):
            with self.subTest(workers=workers):
                with self.assertRaisesRegex(ValueError, "workers"):
                    streamcodec.encode(raw, "balanced", workers)
        self.assertIsNone(streamcodec.encode(b"small", "balanced", 1))
        self.assertIsNone(streamcodec.encode(raw, "balanced", 1))
        with self.assertRaisesRegex(ValueError, "raw size"):
            streamcodec.decode(b"NSL2x", streamcodec.MAX_INPUT + 1)


if __name__ == "__main__":
    unittest.main()
