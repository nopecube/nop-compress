# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the optional ICU Common Data record-order transform."""
import hashlib
import random
import struct
import unittest

import nop_icu
import nop_streamcodec
import nop_whole


def _resource(data_format: bytes, body: bytes) -> bytes:
    header = bytearray(32)
    struct.pack_into("<H", header, 0, len(header))
    header[2:4] = b"\xda\x27"
    struct.pack_into("<H", header, 4, 20)
    header[8] = 0  # little endian
    header[10] = 2
    header[12:16] = data_format
    return bytes(header) + body


def _package() -> bytes:
    """Build two realistic CmnD records with deterministic mixed entropy."""
    rng = random.Random(417)
    repeated = bytes(range(256)) * 32

    def body():
        return b"".join(rng.randbytes(8192) + repeated for _ in range(32))

    items = [
        ("icudt78l/a.res", _resource(b"ResB", body())),
        ("icudt78l/b.nrm", _resource(b"Nrm2", body())),
    ]
    header_size = 0x90
    toc_start = header_size + 4
    names_start = toc_start + len(items) * 8
    names = bytearray()
    name_offsets = []
    for name, _ in items:
        name_offsets.append(len(names))
        names.extend(name.encode("ascii") + b"\0")
    first_data = (names_start + len(names) + 15) & ~15
    output = bytearray(first_data)
    output[0:2] = struct.pack("<H", header_size)
    output[2:4] = b"\xda\x27"
    struct.pack_into("<H", output, 4, 20)
    output[8] = 0
    output[10] = 2
    output[12:16] = b"CmnD"
    output[16:20] = b"\x01\x00\x00\x00"
    struct.pack_into("<I", output, header_size, len(items))
    output[names_start:names_start + len(names)] = names
    for index, ((name, data), name_offset) in enumerate(zip(items, name_offsets)):
        data_offset = len(output)
        struct.pack_into(
            "<II", output, toc_start + index * 8,
            names_start + name_offset - header_size,
            data_offset - header_size,
        )
        output.extend(data)
        if index + 1 < len(items):
            output.extend(b"\0" * ((-len(output)) % 16))
    return bytes(output)


class ICUTransform(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = _package()

    def test_transform_restore_is_exact(self):
        transformed = nop_icu.transform(self.raw)
        self.assertIsNotNone(transformed)
        restored = nop_icu.restore(transformed)
        self.assertEqual(restored, self.raw)
        self.assertEqual(
            hashlib.sha256(restored).digest(), hashlib.sha256(self.raw).digest())

    def test_arbitrary_toc_order_and_alias_offsets_roundtrip(self):
        header_size = struct.unpack_from("<H", self.raw)[0]
        count = struct.unpack_from("<I", self.raw, header_size)[0]
        toc_start = header_size + 4
        reordered = bytearray(self.raw)
        rows = [bytes(reordered[toc_start + 8 * i:toc_start + 8 * (i + 1)])
                for i in range(count)]
        for index, row in enumerate(reversed(rows)):
            reordered[toc_start + 8 * index:toc_start + 8 * (index + 1)] = row
        transformed = nop_icu.transform(reordered)
        self.assertIsNotNone(transformed)
        self.assertEqual(nop_icu.restore(transformed), reordered)

        aliased = bytearray(self.raw)
        first_data_offset = struct.unpack_from("<I", aliased, toc_start + 4)[0]
        struct.pack_into("<I", aliased, toc_start + 8 + 4, first_data_offset)
        transformed = nop_icu.transform(aliased)
        self.assertIsNotNone(transformed)
        self.assertEqual(nop_icu.restore(transformed), aliased)

    def test_padding_is_preserved_and_noncanonical_layout_falls_back(self):
        padded = self.raw + b"\0" * 32
        transformed = nop_icu.transform(padded)
        self.assertIsNotNone(transformed)
        self.assertEqual(nop_icu.restore(transformed), padded)

        bad_endian = bytearray(self.raw)
        bad_endian[8] = 1
        self.assertIsNone(nop_icu.transform(bad_endian))

        bad_order = bytearray(self.raw)
        header_size = struct.unpack_from("<H", bad_order)[0]
        toc_start = header_size + 4
        left = struct.unpack_from("<I", bad_order, toc_start + 4)[0]
        right = struct.unpack_from("<I", bad_order, toc_start + 12)[0]
        struct.pack_into("<I", bad_order, toc_start + 4, right)
        struct.pack_into("<I", bad_order, toc_start + 12, left)
        self.assertIsNone(nop_icu.transform(bad_order))

    def test_grouped_stream_uses_nsi1_and_restores_exactly(self):
        if len(self.raw) < nop_streamcodec.MIN_INPUT:
            self.skipTest("synthetic package is below the stream minimum")
        if not nop_streamcodec.available():
            self.skipTest("optional Fast-LZMA2 library is not installed")
        for mode in ("balanced", "max"):
            with self.subTest(mode=mode):
                candidate = nop_whole.encoder(self.raw[:nop_streamcodec.SAMPLE_SIZE],
                                              len(self.raw), mode)
                self.assertEqual(candidate, (nop_whole.STREAM, nop_streamcodec.encode))
                frame = nop_streamcodec.encode(self.raw, mode, 4)
                self.assertIsNotNone(frame)
                self.assertTrue(frame.startswith(nop_streamcodec.ICU_MAGIC))
                self.assertEqual(nop_streamcodec.decode(frame, len(self.raw)), self.raw)

    def test_fast_mode_keeps_nsl2(self):
        rng = random.Random(8128)
        noise = rng.randbytes(48 << 10)
        pattern = noise + (b"periodic-material-" * 910)[:16 << 10]
        raw = (pattern * ((nop_streamcodec.MIN_INPUT + len(pattern) - 1) // len(pattern)))[:nop_streamcodec.MIN_INPUT]
        frame = nop_streamcodec.encode(raw, "fast", 4)
        if not nop_streamcodec.available():
            self.assertIsNone(frame)
            return
        self.assertIsNotNone(frame)
        self.assertTrue(frame.startswith(nop_streamcodec.MAGIC))
        self.assertEqual(nop_streamcodec.decode(frame, len(raw)), raw)

    def test_large_maximum_package_preserves_history_with_bounded_dictionary(self):
        if not nop_streamcodec.available():
            self.skipTest("optional Fast-LZMA2 library is not installed")
        # Extend the last resource across the 16 MiB dictionary boundary.
        raw = self.raw + self.raw[-65536:] * 256
        frame = nop_streamcodec.encode(raw, "max", 2)
        self.assertEqual(frame[:4], nop_streamcodec.ICU_MAGIC)
        self.assertLessEqual(nop_streamcodec._dictionary_size(frame[4]), 16 << 20)
        self.assertEqual(nop_streamcodec.decode(frame, len(raw)), raw)
        with self.assertRaises(ValueError):
            nop_streamcodec.decode(frame[:-1], len(raw))

    def test_bad_icu_frame_is_rejected(self):
        with self.assertRaises(ValueError):
            nop_streamcodec.decode(nop_streamcodec.ICU_MAGIC + b"bad", len(self.raw))


if __name__ == "__main__":
    unittest.main()
