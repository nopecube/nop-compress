# SPDX-License-Identifier: GPL-3.0-only
"""The NSI2 permutation must reconstruct arbitrary ICU byte layouts exactly."""
import hashlib
import random
import struct
import unittest
from unittest.mock import patch

import nop_repack
import nop_streamcodec as codec
import nop_whole


def fixture():
    # The names, offsets and resource kinds are intentionally in different
    # orders. Two aliases share one offset and the final range has noisy data.
    rng = random.Random(186)
    buf = bytearray(16 << 20)
    buf[:2] = struct.pack("<H", 32)
    buf[2:4] = b"\xda\x27"
    buf[12:16] = b"CmnD"
    resources = [(5 << 20, b"cnvt"), (1024, b"ResB"), (13 << 20, b"Dict"),
                 (12 << 20, b"Othr"), (5 << 20, b"cnvt")]
    struct.pack_into("<I", buf, 32, len(resources))
    for i, (start, kind) in enumerate(resources):
        name = 128 + 16 * i
        buf[name:name+7] = b"group/%d" % i
        struct.pack_into("<II", buf, 36 + 8*i, name - 32, start - 32)
        buf[start+2:start+4] = b"\xda\x27"
        buf[start+12:start+16] = kind
        buf[start+16:start+8208] = rng.randbytes(8192)
    buf[-(2 << 20):] = rng.randbytes(2 << 20)
    return bytes(buf)


@unittest.skipUnless(hasattr(nop_repack._native, "encode_planes"), "native resource codec not built")
class ResourcePlanes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = fixture()
        cls.wire = codec.encode(cls.raw, "balanced", 4)

    def test_offsets_aliases_and_padding(self):
        self.assertEqual(self.wire[:4], b"NSI2")
        self.assertEqual(struct.unpack_from("<4H", self.wire, 4), (2, 1, 1, 1))
        self.assertEqual(nop_repack._native.encode_planes(self.raw, 1), self.wire)
        self.assertEqual(hashlib.sha256(codec.decode(self.wire, len(self.raw))).digest(),
                         hashlib.sha256(self.raw).digest())

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_fast"),
                         "fast native resource codec not built")
    def test_fast_planes_preserve_aliases_and_full_file_hash(self):
        sample = self.raw[:codec.SAMPLE_SIZE]
        size = len(self.raw)
        kind, encode = nop_whole.encoder(sample, size, "fast")
        self.assertEqual(kind, nop_whole.STREAM)
        fast = nop_repack._native.encode_stream_fast
        frame = encode(self.raw, "fast", 4)
        self.assertEqual(frame, fast(self.raw, 1))
        self.assertEqual(frame[:4], b"NSI2")
        self.assertEqual(struct.unpack_from("<4H", frame, 4), (2, 1, 1, 1))
        self.assertLess(len(frame), size)
        self.assertEqual(hashlib.sha256(codec.decode(frame, size)).digest(),
                         hashlib.sha256(self.raw).digest())
        with patch.object(nop_repack, "_native", None):
            self.assertIsNone(nop_whole.encoder(sample, size, "fast"))
        for bad in (frame[:-1], frame + b"x"):
            with self.assertRaises(ValueError):
                codec.decode(bad, size)
        self.assertIsNone(fast(self.raw, 0))
        self.assertIsNone(fast(self.raw[:-1], 4))
        invalid = self.raw[:40] + bytes(4) + self.raw[44:]
        self.assertIsNone(fast(invalid, 4))

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_fast"),
                         "fast native resource codec not built")
    def test_quick_groups_related_string_pages_across_directories(self):
        raw = bytearray(16 << 20)
        struct.pack_into("<H", raw, 0, 32)
        raw[2:4] = b"\xda\x27"
        raw[12:16] = b"CmnD"
        starts = [4096, 4 << 20, 8 << 20, 12 << 20]
        struct.pack_into("<I", raw, 32, len(starts))
        for i, (start, page) in enumerate(zip(starts, (32, 1, 4, 1))):
            key = 128 + i * 16
            raw[key:key+5] = b"%d/res" % i
            struct.pack_into("<II", raw, 36 + i*8, key-32, start-32)
            raw[start+2:start+4] = b"\xda\x27"
            raw[start+12:start+16] = b"ResB"
            end = starts[i+1] if i+1 < len(starts) else len(raw)
            raw[start+16:end] = bytes((65, page)) * ((end-start-16)//2)
        raw = bytes(raw)
        native = nop_repack._native
        fast = native.encode_stream_fast(raw, 4)
        self.assertEqual(fast, native.encode_stream_fast(raw, 1))
        self.assertEqual(struct.unpack_from("<5I", fast, 12),
                         (0, starts[1], starts[3], starts[2], starts[0]))
        self.assertEqual(native.decode_planes(fast, len(raw)), raw)
        dense = native.encode_planes(raw, 4)
        self.assertEqual(struct.unpack_from("<5I", dense, 12), (0, *starts))

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_hybrid"),
                         "hybrid native resource codec not built")
    def test_hybrid_preserves_irregular_package_and_worker_limits(self):
        hybrid = nop_repack._native.encode_stream_hybrid
        self.assertIsNone(hybrid(self.raw, 0))
        wire = hybrid(self.raw, 1)
        self.assertEqual(wire[:4], b"NSI2")
        self.assertEqual(wire, hybrid(self.raw, 8))
        self.assertEqual(hashlib.sha256(codec.decode(wire, len(self.raw))).digest(),
                         hashlib.sha256(self.raw).digest())

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_hybrid"),
                         "hybrid native resource codec not built")
    def test_hybrid_byte_tables_and_bounded_dictionary_hint(self):
        buf = bytearray(self.raw)
        start = 13 << 20
        buf[(12 << 20)+12:(12 << 20)+16] = b"Brk "
        struct.pack_into("<I", buf, start+48, 0)
        for header, expected in ((32, 1), (8, 2)):
            struct.pack_into("<H", buf, start, header)
            raw = bytes(buf)
            wire = nop_repack._native.encode_stream_hybrid(raw, 4)
            words = struct.unpack_from("<5I", wire, 12)
            self.assertEqual([word >> 28 for word in words], [0, 1, 2, expected, 2])
            self.assertEqual(codec.decode(wire, len(raw)), raw)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_lane"),
                         "native Brotli encoder not built")
    def test_permuted_large_offset_index_and_duplicate(self):
        # Build an NSI2 frame independently. The low bits repeat across
        # physical ranges. A stable second pass must retain their order.
        size, step = 16 << 20, 8192
        starts = list(range(step, size, step))
        random.Random(815).shuffle(starts)
        frame = bytearray(struct.pack("<4s4HI", b"NSI2", 1, len(starts), 0, 0, 0))
        frame += struct.pack(f"<{len(starts)}I", *starts)
        expected = bytearray(size)
        for i, start in enumerate(starts):
            expected[start:start+step] = struct.pack("<H", i + 1) * (step // 2)
        for group in [[0], starts]:
            half = len(group) * step // 2
            parts = (half + (3 << 20) - 1) // (3 << 20)
            for plane in (0, 1):
                data = b"".join(expected[s+plane:s+step:2] for s in group)
                for j in range(parts):
                    block = data[half*j//parts:half*(j+1)//parts]
                    packed = nop_repack._native.encode_lane(block)
                    frame += struct.pack("<I", len(packed)) + packed
        self.assertEqual(codec.decode(bytes(frame), size), expected)
        struct.pack_into("<I", frame, 16, starts[-1])
        with self.assertRaises(ValueError):
            codec.decode(bytes(frame), size)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_lane"),
                         "native Brotli encoder not built")
    def test_reference_frame_stable_page_order_and_restarts(self):
        # Assemble a frame without the ICU encoder. The first two regions
        # share a bucket pass. A byte table, a full 512 Ki-pair block and
        # a group boundary each force the following keys to start fresh.
        size = 16 << 20
        block = 512 << 10
        tail = 64 + 2 * block + 16
        page = 2 << 28
        words = (0, page | 16, page | 32, (1 << 28) | 48, page | 64, page | tail)
        wire = bytearray(struct.pack("<4s4H6I", b"NSI2", 1, 4, 1, 0, *words))
        wire += bytes(12) * 2  # two raw eight-byte planes for region zero
        wire += bytes(4) + b"ijklmnopBDFHACEG12345678" + b"x"*block + b"abcdefgh"
        wire += bytes(4) + b"\x02\x01"*4 + bytes(8) + b"90abcdef" + b"\x03"*block + b"\x01"*8
        half = (size - tail) // 2
        parts = (half + (3 << 20) - 1) // (3 << 20)
        for _ in range(2):
            for j in range(parts):
                length = half*(j+1)//parts - half*j//parts
                payload = nop_repack._native.encode_lane(bytes(length))
                wire += struct.pack("<I", len(payload)) + payload
        expected = bytearray(size)
        expected[16:48:2] = b"ABCDEFGHijklmnop"
        expected[17:32:2] = b"\x02\x01"*4
        expected[48:64] = b"1234567890abcdef"
        expected[64:tail-16] = b"x\x03"*block
        expected[tail-16:tail:2] = b"abcdefgh"
        expected[tail-15:tail:2] = b"\x01"*8
        self.assertEqual(codec.decode(bytes(wire), size), expected)
        # Repeat with independently calculated layout 3 differences.
        # Carry across the two page buckets, then restart at the layout
        # boundary and at the 512 Ki-pair boundary before the short tail.
        delta = wire.copy()
        for i in (1, 2, 4, 5):
            struct.pack_into("<I", delta, 12 + 4*i, words[i] | (3 << 28))
        first = 12 + 4*len(words) + 2*12 + 4
        for offset, length in ((first, 16), (first+24, block), (first+24+block, 8)):
            for j in range(offset+1, offset+length):
                delta[j] = (wire[j] - wire[j-1]) & 255
        self.assertEqual(codec.decode(bytes(delta), size), expected)
        for index, word in [(0, page), (1, (4 << 28) | 16), (1, (1 << 28) | 32),
                            (1, page | 17), (1, page | size)]:
            broken = wire.copy()
            struct.pack_into("<I", broken, 12+index*4, word)
            with self.assertRaises(ValueError):
                codec.decode(bytes(broken), size)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_hybrid"),
                         "hybrid native resource codec not built")
    def test_hybrid_invalid_last_piece_joins_parallel_restore(self):
        # Keep all outer lengths valid. An invalid Brotli window in the
        # last piece must fail even when other planes have already finished.
        wire = nop_repack._native.encode_stream_hybrid(self.raw, 10)
        pos = 12 + 4 * sum(struct.unpack_from("<4H", wire, 4))
        while pos < len(wire):
            stored, = struct.unpack_from("<I", wire, pos)
            self.assertGreater(stored, 0)
            payload = pos + 4
            pos = payload + stored
        self.assertEqual(pos, len(wire))
        broken = wire[:payload] + b"\x0f" + wire[payload+1:]
        for _ in range(3):
            with self.assertRaises(ValueError):
                codec.decode(broken, len(self.raw))
            self.assertEqual(codec.decode(wire, len(self.raw)), self.raw)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_lane"),
                         "native Brotli encoder not built")
    def test_decode_crossing_lanes_and_incomplete_brotli_tail(self):
        # Three uneven pieces per plane cross the 512 Ki-pair lane cuts.
        # Neither a correct prefix nor a lane completed early can excuse
        # a short final output, extra bytes, or an unfinished last stream.
        size = (16 << 20) + 48
        frame = bytearray(struct.pack("<4s4H2I", b"NSI2", 1, 1, 0, 0, 0, (2 << 28) | 16))
        frame += bytes(24)
        half = (size - 16) // 2
        encode = nop_repack._native.encode_lane
        for val in (b"A", b"B"):
            for i in range(3):
                length = half * (i + 1) // 3 - half * i // 3
                data = encode(val * length)
                offset = len(frame)
                frame += struct.pack("<I", len(data)) + data
        original = bytes(16) + b"AB" * half
        self.assertEqual(codec.decode(bytes(frame), size), original)
        # The same bytes are also valid differences. Layout 3 restores the
        # low plane in place, including lanes released before a piece ends.
        # Each 512 Ki-pair restart is a multiple of the 256-value cycle.
        delta = frame.copy()
        struct.pack_into("<I", delta, 16, (3 << 28) | 16)
        cycle = bytes(v for i in range(1, 257) for v in ((65 * i) & 255, 66))
        expected = bytes(16) + cycle * (half // 256) + cycle[:2 * (half % 256)]
        self.assertEqual(codec.decode(bytes(delta), size), expected)
        for bad in (data[:-1], data + b"x", encode(b"B" * (length - 1)),
                    encode(b"B" * (length + 1)), encode(b"B" * (length // 2))):
            broken = bytes(frame[:offset]) + struct.pack("<I", len(bad)) + bad
            with self.assertRaises(ValueError):
                codec.decode(broken, size)
        self.assertEqual(codec.decode(bytes(frame), size), original)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_lane"),
                         "native Brotli encoder not built")
    def test_many_layout_transitions_use_bounded_restore(self):
        # More than 128 small alternating lanes followed by a long region
        # forces the two-pass path. No lane may skip its first or last byte.
        size = 16 << 20
        starts = list(range(16, 16 * 161, 16))
        words = [0] + [start | ((1 + i % 2) << 28) for i, start in enumerate(starts)]
        frame = bytearray(struct.pack("<4s4H", b"NSI2", 1, len(starts), 0, 0))
        frame += struct.pack(f"<{len(words)}I", *words)
        frame += bytes(24)
        half = (size - 16) // 2
        parts = (half + (3 << 20) - 1) // (3 << 20)
        for _ in range(2):
            for i in range(parts):
                length = half*(i+1)//parts - half*i//parts
                data = nop_repack._native.encode_lane(b"z" * length)
                frame += struct.pack("<I", len(data)) + data
        self.assertEqual(codec.decode(bytes(frame), size), bytes(16) + b"z" * (size - 16))

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_hybrid"),
                         "hybrid native resource codec not built")
    def test_hybrid_ordered_index_with_and_without_adjacent_aliases(self):
        hybrid = nop_repack._native.encode_stream_hybrid
        starts = [1024, 5 << 20, 12 << 20, 13 << 20]
        for offsets in (starts, [starts[0], starts[1], *starts[1:]]):
            with self.subTest(entries=len(offsets)):
                data = bytearray(self.raw)
                struct.pack_into("<I", data, 32, len(offsets))
                for i, start in enumerate(offsets):
                    struct.pack_into("<I", data, 40 + 8*i, start - 32)
                raw = bytes(data)
                frame = hybrid(raw, 4)
                self.assertEqual(struct.unpack_from("<4H", frame, 4), (2, 1, 1, 1))
                self.assertEqual(codec.decode(frame, len(raw)), raw)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_hybrid"),
                         "hybrid native resource codec not built")
    def test_hybrid_converter_windows_and_noisy_fallback(self):
        hybrid = nop_repack._native.encode_stream_hybrid
        frame = hybrid(self.raw, 4)
        # The fixture ends with two chunks per converter plane. A standard
        # Brotli header uses low nibbles 9 and 7 for 21- and 20-bit windows.
        pos = 12 + 4 * sum(struct.unpack_from("<4H", frame, 4))
        headers = []
        while pos < len(frame):
            stored = struct.unpack_from("<I", frame, pos)[0]
            self.assertGreater(stored, 0)
            headers.append(frame[pos + 4] & 15)
            pos += 4 + stored
        self.assertEqual(pos, len(frame))
        self.assertEqual(headers[-4:], [9, 9, 7, 7])

        data = bytearray(self.raw)
        start, end = (5 << 20) + 16, 12 << 20
        data[start:end] = random.Random(912).randbytes(end - start)
        raw = bytes(data)
        frame = hybrid(raw, 1)
        self.assertEqual(frame, hybrid(raw, 8))
        self.assertEqual(codec.decode(frame, len(raw)), raw)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_hybrid"),
                         "hybrid native resource codec not built")
    def test_converter_sections_split_only_in_hybrid(self):
        data = bytearray(self.raw)
        start = 5 << 20
        struct.pack_into("<H", data, start, 32)
        struct.pack_into("<I", data, start + 32, 100)
        table = start + 132
        struct.pack_into("<5I", data, table, 4, 2, 0, 4093, 8192)
        raw = bytes(data)
        native = nop_repack._native
        wire = native.encode_stream_hybrid(raw, 1)
        self.assertEqual(wire, native.encode_stream_hybrid(raw, 6))
        self.assertEqual(struct.unpack_from("<4H", wire, 4), (2, 1, 1, 4))
        words = struct.unpack_from("<8I", wire, 12)
        cuts = [start] + [(table + k) & ~15 for k in (32 + 2 * 1024, 4093, 8192)]
        self.assertEqual([word & 0x0fffffff for word in words[-4:]], cuts)
        self.assertEqual(codec.decode(wire, len(raw)), raw)
        fast = native.encode_stream_fast(raw, 6)
        self.assertEqual(struct.unpack_from("<H", fast, 10)[0], 1)

        # Invalid header sizes and state counts disable splitting. Individual
        # backwards or out-of-bounds maps cannot create an overlapping range.
        for offset, count in ((start + 32, 1), (table + 4, 1), (table + 12, 3)):
            buf = bytearray(data)
            struct.pack_into("<I", buf, offset, 0xffffffff)
            wire = native.encode_stream_hybrid(bytes(buf), 4)
            self.assertEqual(struct.unpack_from("<H", wire, 10)[0], count)
            self.assertEqual(codec.decode(wire, len(buf)), buf)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_hybrid"),
                         "hybrid native resource codec not built")
    def test_hybrid_mixed_high_bytes_keep_one_order_across_worker_counts(self):
        # A resource with short UTF-16 page runs interleaved with changes.
        # Make the high-byte plane repeat about two thirds of adjacent pairs.
        data = bytearray(self.raw)
        start, end = 1024 + 16, 5 << 20
        count = (end - start) // 2
        pages = bytes(i % 17 for i in range(256))
        pattern = bytes(b for b in pages for _ in range(3))
        data[start+1:end:2] = (pattern * (1 + count // len(pattern)))[:count]
        hybrid = nop_repack._native.encode_stream_hybrid
        # Move a byte trie across the contiguous-layout and deep search
        # thresholds. Worker count must not affect the selected layout.
        for length in ((1 << 20) - 16, 1 << 20, (2 << 20) - 16, 2 << 20):
            with self.subTest(dictionary_bytes=length):
                buf = bytearray(data)
                offset = len(buf) - length
                struct.pack_into("<I", buf, 40 + 2 * 8, offset - 32)
                buf[offset:offset + 64] = bytes(64)
                struct.pack_into("<H", buf, offset, 32)
                buf[offset+2:offset+4] = b"\xda\x27"
                buf[offset+12:offset+16] = b"Dict"
                raw = bytes(buf)
                result = hybrid(raw, 1)
                layout = 1 if length >= 1 << 20 else 2
                self.assertEqual(struct.unpack_from("<I", result, 24)[0],
                                 (layout << 28) | offset)
                for workers in (8, 10, 32):
                    self.assertEqual(result, hybrid(raw, workers))
                self.assertEqual(codec.decode(result, len(raw)), raw)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_hybrid"),
                         "hybrid native resource codec not built")
    def test_hybrid_resource_tables_cross_plane_chunks(self):
        # A split resource with a long table section, plus a second ResB
        # whose physical offset has two names in the package index.
        data = bytearray(self.raw)
        start = 1024
        struct.pack_into("<H", data, start, 32)
        data[start+36] = 7
        struct.pack_into("<I", data, start+40, 128)
        struct.pack_into("<I", data, start+60, 1024)
        alias = 5 << 20
        data[alias+12:alias+16] = b"ResB"
        raw = bytes(data)
        hybrid = nop_repack._native.encode_stream_hybrid
        frame = hybrid(raw, 1)
        self.assertEqual(struct.unpack_from("<H", frame, 6)[0], 4)
        # The byte-oriented key prefix uses layout 1. The aligned string
        # range uses plain page order, the table uses its differences.
        words = struct.unpack_from("<7I", frame, 12)
        self.assertIn((1 << 28) | start, words)
        self.assertIn((2 << 28) | (start + 32 + 4 * 128), words)
        self.assertIn((3 << 28) | (start + 32 + 4 * 1024), words)
        self.assertEqual(frame, hybrid(raw, 8))
        self.assertEqual(codec.decode(frame, len(raw)), raw)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_hybrid"),
                         "hybrid native resource codec not built")
    def test_hybrid_short_spans_and_plane_tails(self):
        # Split the first converter into records with 8, 16, 24, 32 and
        # 40 byte pairs so vectorized copies also see short tails.
        data = bytearray(self.raw)
        start = 5 << 20
        count = struct.unpack_from("<I", data, 32)[0]
        for i, pairs in enumerate((8, 16, 24, 32, 40), count):
            start += 2 * pairs
            name = 128 + 16 * i
            data[name:name+7] = b"group/%d" % i
            struct.pack_into("<II", data, 36 + 8*i, name - 32, start - 32)
            data[start+2:start+4] = b"\xda\x27"
            data[start+12:start+16] = b"cnvt"
        struct.pack_into("<I", data, 32, count + 5)
        raw = bytes(data)
        hybrid = nop_repack._native.encode_stream_hybrid
        frame = hybrid(raw, 1)
        self.assertEqual(struct.unpack_from("<H", frame, 10)[0], 6)
        self.assertEqual(frame, hybrid(raw, 8))
        self.assertEqual(codec.decode(frame, len(raw)), raw)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_hybrid"),
                         "hybrid native resource codec not built")
    def test_hybrid_quarter_cursors_preserve_stable_page_order(self):
        # The first quarter ends inside a span. Equal pages must retain
        # the same low-byte order across both span and quarter boundaries.
        raw = bytearray(16 << 20)
        raw[:16] = self.raw[:16]
        starts = [1024]
        for length in (65520, 65536, 65552):
            starts.append(starts[-1] + length)
        struct.pack_into("<I", raw, 32, len(starts))
        for i, start in enumerate(starts):
            key = 128 + 16 * i
            raw[key:key + 7] = b"group/%d" % i
            struct.pack_into("<II", raw, 36 + 8 * i, key - 32, start - 32)
            raw[start+2:start+4] = b"\xda\x27"
            raw[start+12:start+16] = b"ResB" if i < 3 else b"cnvt"
            if i < 3:
                count = (starts[i+1] - start - 16) // 2
                raw[start+16:starts[i+1]:2] = bytes((j + i) % 251 for j in range(count))
                raw[start+17:starts[i+1]:2] = bytes(j % 11 if j % 3 else 0 for j in range(count))
        raw = bytes(raw)
        native = nop_repack._native
        wire = native.encode_stream_hybrid(raw, 10)
        words = struct.unpack_from("<5I", wire, 12)
        order = (1, 2, 0)
        self.assertEqual(words[1:4], tuple((2 << 28) | starts[i] for i in order))
        joined = b"".join(raw[starts[i]:starts[i+1]] for i in order)
        buckets = [bytearray() for _ in range(256)]
        for lo, hi in zip(joined[::2], joined[1::2]):
            buckets[hi].append(lo)
        pos = 12 + 4 * len(words)
        for _ in range(2):
            stored, = struct.unpack_from("<I", wire, pos)
            pos += 4 + (stored or starts[0] // 2)
        stored, = struct.unpack_from("<I", wire, pos)
        size = len(joined) // 2
        low = wire[pos+4:pos+4+(stored or size)]
        if stored:
            low = native.decode_lane(low, size)
        self.assertEqual(low, b"".join(buckets))
        self.assertEqual(wire, native.encode_stream_hybrid(raw, 1))
        self.assertEqual(hashlib.sha256(codec.decode(wire, len(raw))).digest(),
                         hashlib.sha256(raw).digest())

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_stream_fast"),
                         "fast native resource codec not built")
    def test_record_splits_and_partial_last_lane_are_deterministic(self):
        # Place nonzero bytes across worker boundaries, including the last
        # partial job. Both physical order and plane order differ here.
        data = bytearray(self.raw)
        data.extend(bytes(range(48)))
        for i in range(1 << 20, len(self.raw), 1 << 20):
            data[i-16:i+16] = bytes(range(32))
        raw = bytes(data)
        fast = nop_repack._native.encode_stream_fast
        wire = fast(raw, 1)
        self.assertEqual(wire[:4], b"NSI2")
        self.assertEqual(fast(raw, 8), wire)
        self.assertEqual(codec.decode(wire, len(raw)), raw)

    def test_reject_bad_permutation_truncation_and_trailing_data(self):
        wire = self.wire
        def replace(pos, value):
            return wire[:pos] + struct.pack("<I", value) + wire[pos+4:]
        for bad in (wire[:10], wire[:-1], wire+b"x", replace(4, 0xffffffff),
                    replace(12, 16), replace(16, 0), replace(16, 33), replace(20, len(self.raw)),
                    replace(32, 0xffffffff), replace(32, 0)):
            with self.assertRaises(ValueError):
                codec.decode(bad, len(self.raw))
        for size in (len(self.raw)-1, len(self.raw)+16, (64 << 20)+1):
            with self.assertRaises(ValueError):
                codec.decode(wire, size)
        with patch.object(nop_repack, "_native", None), self.assertRaises(ValueError):
            codec.decode(wire, len(self.raw))

    def test_non_package_and_invalid_toc_fall_back(self):
        for pos, value in [(2, 0), (8, 1), (12, 0), (32, 0xffff), (36, 0xffffffff),
                           (40, 0), (40, 0x12345)]:
            raw = bytearray(self.raw)
            struct.pack_into("<I", raw, pos, value)
            self.assertIsNone(nop_repack._native.encode_planes(bytes(raw), 4))
