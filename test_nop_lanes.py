# SPDX-License-Identifier: GPL-3.0-only
"""Reversible byte lanes, prefix coding and native grouped restore."""
import hashlib
from pathlib import Path
import random
import struct
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import nop_archive
import nop_repack
import nop_streamcodec as codec
import nop_whole


def records():
    rng = random.Random(108)
    return b"".join(rng.randbytes(9) + b"ABCD" for _ in range(47000)) + b"tail"


class FastFallback(unittest.TestCase):
    def test_missing_or_older_extension_uses_portable_blocks(self):
        raw = records()
        self.assertTrue(codec.candidate(raw, len(raw)))
        for module in (None, SimpleNamespace()):
            with patch.object(nop_repack, "_native", module):
                for first, size in ((raw[:65536], len(raw)), (b"\0\1\0\0", 1 << 20),
                                    (bytes(12) + b"CmnD", 16 << 20)):
                    self.assertIsNone(nop_whole.encoder(first, size, "fast"))
        with patch.object(nop_repack, "_native", None), TemporaryDirectory() as folder:
            src, archive, out = (Path(folder) / name for name in ("input", "a.nop", "out"))
            src.write_bytes(raw)
            nop_archive.pack(src, archive, mode="fast", workers=2, verify_output=True)
            self.assertNotIn(nop_whole.STREAM, nop_archive.verify(archive, stats=True)["blocks"])
            nop_archive.unpack(archive, out)
            self.assertEqual(hashlib.sha256(out.read_bytes()).digest(),
                             hashlib.sha256(raw).digest())


@unittest.skipUnless(hasattr(nop_repack._native, "encode_stream"), "native Brotli codec not built")
class NativeLanes(unittest.TestCase):
    def roundtrip(self, data, width):
        frame = nop_repack._native.encode_stream(data)
        self.assertIsNotNone(frame)
        self.assertEqual(frame[:5], b"NSB1" + bytes([width]))
        self.assertEqual(hashlib.sha256(codec.decode(frame, len(data))).digest(),
                         hashlib.sha256(data).digest())
        for bad in (frame[:-1], frame + b"x", frame[:4] + b"\x41" + frame[5:],
                    frame[:5] + bytes(4) + frame[9:], frame[:5] + b"\xff"*4 + frame[9:]):
            with self.assertRaises(ValueError):
                codec.decode(bad, len(data))
        with self.assertRaises(ValueError):
            codec.decode(frame, len(data) - 1)
        with self.assertRaises(ValueError):
            codec.decode(frame, (8 << 20) + 1)
        with patch.object(nop_repack, "_native", None), self.assertRaises(ValueError):
            codec.decode(frame, len(data))
        return frame

    def test_arbitrary_stride_partial_record(self):
        raw = records()
        frame = self.roundtrip(raw, 13)
        self.assertEqual(codec.encode(raw, "balanced", 3), frame)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_fast"),
                         "fast native lanes not built")
    def test_fast_lanes_use_the_existing_reader(self):
        native = nop_repack._native.encode_stream_fast
        text = b"".join(b"index/name/%06d\r\n" % n for n in range(42000))
        for raw, width in ((records(), 13), (text, 128)):
            with self.subTest(width=width):
                kind, encode = nop_whole.encoder(raw[:codec.SAMPLE_SIZE], len(raw), "fast")
                self.assertEqual(kind, nop_whole.STREAM)
                frame = encode(raw, "fast", 4)
                self.assertEqual(frame, native(raw, 1))
                self.assertEqual(frame[:5], b"NSB1" + bytes([width]))
                self.assertLess(len(frame), len(raw))
                self.assertEqual(hashlib.sha256(codec.decode(frame, len(raw))).digest(),
                                 hashlib.sha256(raw).digest())
                for bad in (frame[:-1], frame + b"x"):
                    with self.assertRaises(ValueError):
                        codec.decode(bad, len(raw))
        self.assertIsNone(native(text, 0))
        self.assertIsNone(native(text[:codec.MIN_INPUT - 1], 2))
        self.assertIsNone(native(random.Random(97).randbytes(530000), 2))

    def test_line_prefixes_preserve_blank_long_duplicate_and_crlf(self):
        raw = b"".join(b"index/name/%06d\r\n" % n for n in range(42000))
        raw += b"x"*180 + b"\n" + b"x"*180 + b"\n\n\nend\n"
        frame = self.roundtrip(raw, 128)
        self.assertLess(struct.unpack_from("<I", frame, 5)[0], len(raw))
        # Invalid prefix on the first line, and a suffix without a marker.
        for decoded in (b"\x81a", b"\x80x\x82", b"abc", b"\x80\n"):
            bad = decoded * 2000
            payload = nop_repack._native.encode_lane(bad)
            with self.assertRaises(ValueError):
                codec.decode(b"NSB1\x80" + struct.pack("<I", len(bad)) + payload, len(raw))

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_hybrid"),
                         "native hybrid codec not built")
    def test_hybrid_segments_share_one_reader_and_worker_independent_layout(self):
        encode = nop_repack._native.encode_stream_hybrid
        lines = b"".join(b"group/%06d/entry-%04d\n" % (n, n % 541) for n in range(98000))
        data = bytearray(b"payload\n" * 180001)
        data[257:262] = b"ustar"
        for raw, kind in ((lines, 128), (records() * 2, 13), (bytes(data), 1)):
            with self.subTest(kind=kind):
                frame = encode(raw, 1)
                self.assertEqual(frame[:5], b"NSB1" + bytes([kind]))
                self.assertGreaterEqual(struct.unpack_from("<I", frame, 5)[0], 1 << 20)
                for workers in (2, 3, 6):
                    self.assertEqual(encode(raw, workers), frame)
                self.assertEqual(codec.decode(frame, len(raw)), raw)
                for corrupt in (frame[:-1], frame + b"\x00"):
                    with self.assertRaises(ValueError):
                        codec.decode(corrupt, len(raw))

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_hybrid"),
                         "native hybrid codec not built")
    def test_hybrid_mixed_column_alphabets_and_partial_tail(self):
        rng = random.Random(294)
        # Repeated fields reveal the width. Other columns alternate between
        # a narrow alphabet and bytes from the full range.
        raw = b"".join(rng.randbytes(7) + bytes((i % 59, i % 67)) + b"ABCD"
                       for i in range(82000)) + b"xy"
        encode = nop_repack._native.encode_stream_hybrid
        frame = encode(raw, 1)
        self.assertEqual(frame[:5], b"NSB1\x0d")
        self.assertEqual(frame, encode(raw, 13))
        self.assertEqual(codec.decode(frame, len(raw)), raw)

    def test_short_suffixes_across_empty_and_last_lines(self):
        for tail in range(10):
            raw = (b"shared/name/alpha\nshared/name/alpha\n\n"
                   b"shared/name/beta\nshared/name/b\n") * 8200
            self.roundtrip(raw + b"x" * tail + b"\n", 128)

    def test_line_scan_unaligned_terminators_and_invalid_suffixes(self):
        prefix = b"abcdefgh" * 18
        endings = [prefix + b"v" * n + b"\n" for n in range(16)]
        raw = (b"".join(endings) + b"\n\n") * 260 + b"last\n"
        self.roundtrip(raw, 128)
        for index in range(8):
            for bad in (b"\x00", b"\n"):
                suffix = b"\x80" + b"x" * (16 + index) + bad + b"y" * 9
                payload = nop_repack._native.encode_lane(suffix * 3000)
                frame = b"NSB1\x80" + struct.pack("<I", len(suffix) * 3000) + payload
                with self.assertRaises(ValueError):
                    codec.decode(frame, len(suffix) * 3000)

    def test_maximum_compares_prefix_coding_with_the_plain_stream(self):
        raw = b"".join(b"index/name/%06d\r\n" % n for n in range(42000))
        prefix = nop_repack._native.encode_stream(raw)
        self.assertEqual(prefix[:5], b"NSB1\x80")
        plain = codec._encode_fast(raw, "max", 1)
        best = codec.encode(raw, "max", 1)
        self.assertEqual(best, min((prefix, plain), key=len) if plain else prefix)
        self.assertEqual(codec.decode(best, len(raw)), raw)
        with patch.object(codec, "_get_library", return_value=None):
            self.assertEqual(codec.encode(raw, "max", 1), prefix)
        with patch.object(nop_repack, "_native", None):
            self.assertEqual(codec.encode(raw, "max", 1), plain)
        # A larger optional representation must never displace the plain one.
        if plain:
            with patch.object(nop_repack._native, "encode_stream", return_value=prefix + raw):
                self.assertEqual(codec.encode(raw, "max", 1), plain)

    def test_universal_subtypes_keep_header_padding_and_end_bytes(self):
        rng = random.Random(223)
        table = bytearray(struct.pack(">II", 0xcafebabe, 4))
        pieces = []
        offset = 8192
        for i, cpu in enumerate((0x1000007, 0x1000007, 0x100000c, 0x100000c)):
            body = ((b"\xe8\xff\xff\xff\x00\xe9\0\0\0\xff" + rng.randbytes(107))*4800
                    + rng.randbytes(5+i))
            # An unfiltered E8 followed by an overlapping E8 used to change
            # FE to FF, causing the inverse scan to consume the wrong opcode.
            body = b"\xe8\xe8\xff\xff\xfe\x00" + body
            table.extend(struct.pack(">5I", cpu, i, offset, len(body), 0))
            pieces.append(body+bytes(41))
            offset += len(pieces[-1])
        raw = bytes(table).ljust(8192, b"\xbc") + b"".join(pieces)
        frame = self.roundtrip(raw, 129)
        if hasattr(nop_repack._native, "encode_stream_hybrid"):
            hybrid = nop_repack._native.encode_stream_hybrid(raw, 3)
            self.assertEqual(hybrid[:5], b"NSB1\x81")
            self.assertEqual(codec.decode(hybrid, len(raw)), raw)
            self.assertIsNone(nop_repack._native.encode_stream_hybrid(raw, 0))
            self.assertIsNone(nop_repack._native.encode_stream_hybrid(raw[:512], 3))
        if hasattr(nop_repack._native, "encode_stream_fast"):
            fast = nop_repack._native.encode_stream_fast(raw, 3)
            self.assertEqual(fast[:5], b"NSB1\x81")
            self.assertEqual(hashlib.sha256(codec.decode(fast, len(raw))).digest(),
                             hashlib.sha256(raw).digest())
        for pos in [9, 13, 25, 9+len(table)]:
            with self.assertRaises(ValueError):
                codec.decode(frame[:pos]+b"\xff"*4+frame[pos+4:], len(raw))
        # Overlap, invalid counts or non-contiguous families decline to
        # normal lanes, never changing or dropping bytes from the original.
        self.roundtrip(raw[:36]+bytes(4)+raw[40:], 1)

    def test_paired_macho_packets_without_platform_encoder(self):
        # Construct code 130 directly so native readers on non-Apple hosts
        # exercise the serial decoder too. A 1 MiB minimum span gives three
        # 288 KiB stripes and a 160 KiB tail, plus any subtype-specific bytes.
        header = bytearray(struct.pack(">II", 0xcafebabe, 4))
        gap = b"original padding"
        offset = 88 + len(gap)
        spans = []
        for i, cpu in enumerate((0x1000007, 0x1000007, 0x100000c, 0x100000c)):
            lengths = [288 << 10] * 3 + [(160 << 10) + i]
            header.extend(struct.pack(">5I", cpu, i, offset, sum(lengths), 0))
            spans.append([bytes([65 + 4*i + j]) * n for j, n in enumerate(lengths)])
            offset += sum(lengths)
        raw = bytes(header) + gap + b"".join(piece for span in spans for piece in span)
        packets = []
        for first in (0, 2):
            for j in range(4):
                payload = spans[first][j] + spans[first+1][j]
                if not packets:
                    payload += gap
                packets.append(nop_repack._native.encode_lane(payload))
        prefix = b"NSB1\x82" + struct.pack("<I", len(raw)) + bytes(header)

        def frame():
            return prefix + struct.pack(">8I", *map(len, packets)) + b"".join(packets)

        self.assertEqual(codec.decode(frame(), len(raw)), raw)
        # A complete Brotli stream with the wrong output size must fail.
        packets[7] = nop_repack._native.encode_lane(spans[2][3] + spans[3][3][:-1])
        with self.assertRaises(ValueError):
            codec.decode(frame(), len(raw))

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_hybrid"),
                         "native hybrid codec not built")
    def test_hybrid_family_streams_span_multiple_stripes(self):
        rng = random.Random(279)
        header = bytearray(struct.pack(">II", 0xcafebabe, 4))
        offset, pieces = 4096, []
        for i, cpu in enumerate((0x1000007, 0x1000007, 0x100000c, 0x100000c)):
            # Include branch markers at a stripe boundary and a short final tail.
            stripe = rng.randbytes(16384) * 32
            body = stripe[:-2] + b"\xe9\xff\xe8\x00\x00\x00\xff" + stripe + rng.randbytes(i + 1)
            header.extend(struct.pack(">5I", cpu, i, offset, len(body), 0))
            pieces.append(body)
            offset += len(body)
        raw = bytes(header).ljust(4096, b"\x02") + b"".join(pieces)
        frame = nop_repack._native.encode_stream_hybrid(raw, 3)
        for limit in (1, 2, 6):
            self.assertEqual(frame, nop_repack._native.encode_stream_hybrid(raw, limit))
        self.assertIsNone(nop_repack._native.encode_stream_hybrid(raw, 0))
        if sys.platform == "darwin":
            self.assertEqual(frame[:5], b"NSB1\x82")
            at = 9 + len(header)
            lengths = struct.unpack_from(">8I", frame, at)
            self.assertEqual(at + 32 + sum(lengths), len(frame))
            for index in range(8):
                offset = at + 4 * index
                for n in (0, 0xffffffff):
                    bad = frame[:offset] + struct.pack(">I", n) + frame[offset+4:]
                    with self.assertRaises(ValueError):
                        codec.decode(bad, len(raw))
            # Shift the packet boundary by one byte without changing the sum.
            bad = frame[:at] + struct.pack(">II", lengths[0]+1, lengths[1]-1) + frame[at+8:]
            with self.assertRaises(ValueError):
                codec.decode(bad, len(raw))
            fast = nop_repack._native.encode_stream_fast(raw, 3)
            self.assertEqual(fast[:5], b"NSB1\x81")
            self.assertEqual(codec.decode(fast, len(raw)), raw)
        else:
            self.assertEqual(frame[:5], b"NSB1\x81")
        self.assertEqual(hashlib.sha256(codec.decode(frame, len(raw))).digest(),
                         hashlib.sha256(raw).digest())
        for corrupt in (frame[:-1], frame + b"\0"):
            with self.assertRaises(ValueError):
                codec.decode(corrupt, len(raw))

    def test_unfiltered_tar_and_full_stream_consumption(self):
        data = bytearray(b"file data\0" * 80000)
        data[257:263] = b"ustar\0"
        self.roundtrip(bytes(data), 1)
        self.assertIsNone(nop_repack._native.encode_stream(b"small"))
        self.assertIsNone(nop_repack._native.encode_stream(random.Random(97).randbytes(530000)))


if __name__ == "__main__":
    unittest.main()
