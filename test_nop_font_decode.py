# SPDX-License-Identifier: GPL-3.0-only
"""Native method-16 reader parity with the portable implementation."""
import struct
import sys
import unittest
import zlib
from types import SimpleNamespace
from unittest.mock import patch

import nop_font
import nop_repack
from test_nop_font import hinted_font


class FontCodecDispatch(unittest.TestCase):
    def test_grouped_column_deltas_and_coordinate_runs(self):
        # Two complete records and a literal tail. Both directions of
        # modulo-256 wraparound occur across adjacent column values.
        self.assertEqual(
            nop_font._restore_columns(bytes((255, 2, 2, 254, 6, 0, 0, 3, 91)), 4),
            bytes((255, 2, 6, 0, 1, 0, 6, 3, 91)))
        flags = bytes((0x30, 0x06, 0x08, 2, 0x06))
        for axis in (0, 1):
            self.assertEqual(nop_font._restore_coordinates(b"abcdezyx", flags, axis),
                             b"axbyczde")
            for data, damaged in ((b"abcdezy", flags), (b"abcdezyxx", flags),
                                  (b"", b"\x08"), (b"", b"\x0e\xff")):
                with self.assertRaises(ValueError):
                    nop_font._restore_coordinates(data, damaged, axis)

    def test_hybrid_uses_the_optional_font_encoder_when_present(self):
        import nop_whole
        module = SimpleNamespace(encode_font_fast=lambda data, workers: (b"quick", workers))
        with patch.object(nop_repack, "_native", module):
            kind, encode = nop_whole.encoder(b"\0\1\0\0", 1 << 20, "hybrid")
            self.assertEqual(kind, nop_whole.FONT)
            self.assertEqual(encode(b"font", "hybrid", 3), (b"quick", 3))
            module.encode_font_hybrid = lambda data, workers: (b"hybrid", workers)
            self.assertEqual(encode(b"font", "hybrid", 2), (b"hybrid", 2))
            self.assertEqual(encode(b"font", "fast", 1), (b"quick", 1))

    def test_coordinate_window_and_legacy_optional_module(self):
        calls = []
        def encode(data, coordinates=False):
            calls.append(coordinates)
            return b"encoded"

        old = SimpleNamespace(encode_lane=lambda data: b"legacy")
        new = SimpleNamespace(encode_lane=encode, decode_font=lambda data, size: None)
        with patch.object(nop_font, "_FAST_LANE", 8):
            with patch.object(nop_repack, "_native", old):
                self.assertEqual(nop_font._compress(b"x" * 20, True, True)[1], b"legacy")
            with patch.object(nop_repack, "_native", new):
                nop_font._compress(b"y" * 20, True)
                nop_font._compress(b"z" * 20, True, True)
        self.assertEqual(calls, [False, True])

    def test_declined_native_decode_uses_portable_reader(self):
        original = hinted_font()
        frame = nop_font.encode(original, "max", 1)
        for module in (None, SimpleNamespace(), SimpleNamespace(decode_font=lambda *args: None)):
            with patch.object(nop_repack, "_native", module):
                self.assertEqual(nop_font.decode(frame, len(original)), original)

    def test_unavailable_splitter_preserves_font_layout(self):
        original = hinted_font()
        reference = nop_font._split(original)
        for module in (None, SimpleNamespace(), SimpleNamespace(split_font=lambda *args: None)):
            with patch.object(nop_repack, "_native", module):
                self.assertEqual(nop_font._split(original, balanced=True), reference)


@unittest.skipUnless(sys.platform == "darwin" and hasattr(nop_repack._native, "split_font"),
                     "native font splitter requires the macOS codec")
class NativeFontSplit(unittest.TestCase):
    @staticmethod
    def _repeated_glyph(glyph, count):
        head = bytearray(54)
        head[50:52] = b"\x00\x01"
        tables = [(b"head", head), (b"glyf", glyph * count),
                  (b"maxp", struct.pack(">IH", 0x00010000, count)),
                  (b"loca", b"".join(struct.pack(">I", i * len(glyph))
                                     for i in range(count + 1)))]
        directory = bytearray(struct.pack(">IHHHH", 0x00010000, 4, 64, 2, 0))
        body = bytearray()
        for tag, data in tables:
            directory.extend(struct.pack(">4sIII", tag, 0, 76 + len(body), len(data)))
            body.extend(data)
        return directory + body

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_font_hybrid"), "requires Hybrid encoder")
    def test_grouped_hybrid_coordinate_widths_and_invalid_runs(self):
        # Every four-point permutation of short and same bits on both
        # axes, followed by a long run and a final single short point.
        flags = bytearray()
        for key in range(256):
            for shift in (0, 2, 4, 6):
                bits = key >> shift
                flags.append(6 * (bits & 1) | 48 * ((bits >> 1) & 1))
        flags.extend(b"\x08\xff\x06")
        points = 1024 + 256 + 1
        _, x, y = nop_font._flag_run(flags, 0, len(flags), points)
        coords = bytes(i % 251 for i in range(x + y))
        hints = b"\x01" * 1025
        head = struct.pack(">hhhhhHH", 1, 0, 0, 0, 0, points - 1, len(hints))
        raw = bytes(self._repeated_glyph(head + hints + flags + coords, 257)) + b"xyz"
        native = nop_repack._native
        frame = native.encode_font_hybrid(raw, 6)
        self.assertEqual(frame, native.encode_font_hybrid(raw, 1))
        header = list(struct.unpack_from("<30I", frame))
        self.assertEqual(header[0], nop_font._layout(raw)[0] | (1 << 31))
        self.assertEqual(native.decode_font(frame, len(raw)), raw)
        with patch.object(native, "decode_font", return_value=None):
            self.assertEqual(nop_font.decode(frame, len(raw)), raw)
        pos = 120 + sum(word & 0x3fffffff for word in header[3:13:2])
        end = pos + (header[13] & 0x3fffffff)
        for last in (0x08, 0, 0x30):
            # Truncated repeat, extra coordinate demand, unused bytes.
            payload = zlib.compress((flags * 257)[:-1] + bytes((last,)))
            header[13] = (2 << 30) | len(payload)
            bad = struct.pack("<30I", *header) + frame[120:pos] + payload + frame[end:]
            self.assertIsNone(native.decode_font(bad, len(raw)))
            with self.assertRaises(ValueError):
                nop_font.decode(bad, len(raw))

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_font_hybrid"), "requires Hybrid encoder")
    def test_grouped_marker_requires_large_frame(self):
        raw = hinted_font()
        native = nop_repack._native
        frame = native.encode_font_hybrid(raw, 6)
        self.assertFalse(frame[3] & 128)
        bad = frame[:3] + bytes([frame[3] | 128]) + frame[4:]
        self.assertIsNone(native.decode_font(bad, len(raw)))
        with self.assertRaises(ValueError):
            nop_font.decode(bad, len(raw))

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_font_hybrid"), "requires Hybrid encoder")
    def test_hybrid_parallel_flags_form_one_portable_stream(self):
        # The midpoint falls inside a glyph in an odd-length flag lane.
        flags = b"\x30\x31" * 2047 + b"\x30"
        hints = b"\x01" * 512
        header = struct.pack(">hhhhhHH", 1, 0, 0, 0, 0, len(flags) - 1, len(hints))
        raw = bytes(self._repeated_glyph(header + hints + flags + b"\0", 257))
        hybrid = nop_repack._native.encode_font_hybrid
        frame = hybrid(raw, 6)
        self.assertIsNotNone(frame)
        self.assertEqual(frame, hybrid(raw, 1))
        self.assertEqual(nop_repack._native.decode_font(frame, len(raw)), raw)
        with patch.object(nop_repack._native, "decode_font", return_value=None):
            self.assertEqual(nop_font.decode(frame, len(raw)), raw)
        self.assertIsNone(hybrid(raw, 0))
        self.assertIsNone(hybrid(raw[:-1], 4))

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_font_hybrid"), "requires Hybrid encoder")
    def test_hybrid_opcode_pieces_form_one_portable_stream(self):
        # 16,384 opcodes per glyph, excluding each PUSHB operand. The
        # five pieces have uneven lengths and all cuts fall inside glyphs.
        hints = b"\x01\x2f\x31\x17" * 4095 + b"\x01\x31\x17\xb0\x42"
        header = struct.pack(">hhhhhHH", 1, 0, 0, 0, 0, 1, len(hints))
        raw = bytes(self._repeated_glyph(header + hints + b"\x39\x01\0", 257))
        hybrid = nop_repack._native.encode_font_hybrid
        frame = hybrid(raw, 6)
        self.assertIsNotNone(frame)
        self.assertEqual(frame, hybrid(raw, 1))
        self.assertEqual(nop_repack._native.decode_font(frame, len(raw)), raw)
        with patch.object(nop_repack._native, "decode_font", return_value=None):
            self.assertEqual(nop_font.decode(frame, len(raw)), raw)

    def _word_font(self, noisy_ends=False):
        # PUSHB[3], three operand bytes, then a correlated pair of opcodes.
        # Every glyph has a distinct program. The final packet is uneven.
        import random
        rng = random.Random(771)
        count, pushes, word_groups = 91, 8193, 365
        hint_bytes = pushes * 6 + word_groups * 17
        # Cross the flag split threshold with a non-aligned glyph count.
        # Both coordinates are unchanged, so these flags consume no deltas.
        flags = b"\x31" * 12001
        header = struct.pack(">hhhhhHH", 1, 0, 0, 0, 0, len(flags) - 1, hint_bytes)
        glyph = header + b"\0" * hint_bytes + flags
        raw = self._repeated_glyph(glyph, count)
        start = struct.unpack_from(">I", raw, 12 + 16 + 8)[0]
        for k in range(count):
            i = start + k * len(glyph) + len(header)
            stop = i + 6 * pushes
            raw[i:stop:6] = b"\xb2" * pushes
            values = rng.randbytes(pushes)
            # Correlated triples favor XOR, except for a noisier interior
            # region. The deeper search must work away from packet zero.
            raw[i+1:stop:6] = values
            raw[i+2:stop:6] = values if not 32 <= k < 45 else values[::-1]
            raw[i+3:stop:6] = values
            raw[i+4:stop:6] = values.translate(bytes(96 + (v & 7) for v in range(256)))
            raw[i+5:stop:6] = values.translate(bytes(32 + (v & 7) for v in range(256)))
            # PUSHW[8] uses the three-byte contexts for its high byte lane.
            words = bytearray(word_groups * 17)
            words[::17] = bytes([191]) * word_groups
            for j in range(1, 17, 2):
                words[j::17] = rng.randbytes(word_groups).translate(bytes(v % 3 for v in range(256)))
            if noisy_ends and not 35 <= k < 56:
                for j in range(1, 17, 2):
                    words[j::17] = rng.randbytes(word_groups)
            raw[stop:stop+len(words)] = words
        return bytes(raw)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_font_hybrid"), "requires Hybrid encoder")
    def test_incompressible_push_word_tails_keep_the_font_transform(self):
        # The middle sample favors rANS, but its full tables exceed the lane budget.
        raw = self._word_font(noisy_ends=True)
        native = nop_repack._native
        frame = native.encode_font_hybrid(raw, 8)
        self.assertIsNotNone(frame)
        header = struct.unpack_from("<30I", frame)
        self.assertEqual(header[0] >> 28, 15)
        self.assertEqual(header[27] >> 30, 1)
        self.assertEqual(native.decode_font(frame, len(raw)), raw)
        with patch.object(native, "decode_font", return_value=None):
            self.assertEqual(nop_font.decode(frame, len(raw)), raw)

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_font_hybrid"), "requires Hybrid encoder")
    def test_opcode_models_with_independent_states_and_invalid_headers(self):
        raw = self._word_font()
        native = nop_repack._native
        frame = native.encode_font_hybrid(raw, 8)
        self.assertEqual(frame, native.encode_font_hybrid(raw, 1))
        words = struct.unpack_from("<30I", frame)
        self.assertEqual(words[0] >> 28, 15)
        self.assertEqual(words[21] >> 30, 0)
        self.assertGreater(words[12], 1 << 20)
        self.assertEqual(words[25] >> 30, 3)
        self.assertEqual(words[27] >> 30, 0)
        self.assertEqual(native.decode_font(frame, len(raw)), raw)
        with patch.object(native, "decode_font", return_value=None):
            self.assertEqual(nop_font.decode(frame, len(raw)), raw)

        def reject(offset, replacement):
            bad = frame[:offset] + replacement + frame[offset+len(replacement):]
            self.assertIsNone(native.decode_font(bad, len(raw)))
            with self.assertRaises(ValueError):
                nop_font.decode(bad, len(raw))

        reject(0, struct.pack("<I", words[0] & ~(1 << 30)))
        reject(0, struct.pack("<I", words[0] & ~(1 << 29)))
        reject(84, struct.pack("<I", words[21] | (1 << 30)))
        word_packet = 120 + sum(n & 0x3fffffff for n in words[3:27:2])
        reject(word_packet, bytes([255, 255]))
        packet = 120 + sum(n & 0x3fffffff for n in words[3:21:2]) + 20
        reject(packet, b"\xff\xff")
        pairs = struct.unpack_from("<H", frame, packet)[0]
        first = packet + 2 + pairs * 2
        reject(first, b"\x01\x01")
        self.assertGreaterEqual(pairs, 2)
        reject(packet + 4, frame[packet + 2:packet + 4])
        # A nonempty model must sum to 1024 and its frequencies are positive.
        cursor = first
        nonempty = None
        for _ in range(256 + pairs):
            count, = struct.unpack_from("<H", frame, cursor)
            if count and nonempty is None:
                nonempty = cursor
            cursor += 2 + 3 * count
        self.assertIsNotNone(nonempty)
        reject(nonempty + 3, b"\0\0")
        reject(nonempty + 3, b"\x01\x04")
        reject(cursor, bytes(4))
        # Only fifteen bytes remain for four initial uint32 states.
        reject(packet - 20, struct.pack("<I", cursor - packet + 15))

    @unittest.skipUnless(hasattr(nop_repack._native, "encode_font_hybrid"), "requires Hybrid encoder")
    def test_independent_hint_packets_restart_xor_and_validate_sizes(self):
        # The two hint lanes each have 8193 * 257 raw bytes. The cuts
        # cross glyphs and fall on different values of the XOR predictor.
        hints = b"".join(bytes((0xb0, i % 251)) for i in range(8193))
        head = struct.pack(">hhhhhHH", 1, 0, 0, 0, 0, 1, len(hints))
        raw = bytes(self._repeated_glyph(head + hints + b"\x39\x01", 257))
        native = nop_repack._native
        frame = native.encode_font_hybrid(raw, 6)
        self.assertEqual(frame, native.encode_font_hybrid(raw, 1))
        words = struct.unpack_from("<30I", frame)
        self.assertEqual(words[0] >> 30, 3)
        self.assertEqual(words[25] >> 30, 3)
        self.assertEqual(native.decode_font(frame, len(raw)), raw)
        with patch.object(native, "decode_font", return_value=None):
            self.assertEqual(nop_font.decode(frame, len(raw)), raw)

        def reject(offset, word):
            damaged = frame[:offset] + struct.pack("<I", word) + frame[offset+4:]
            self.assertIsNone(native.decode_font(damaged, len(raw)))
            with self.assertRaises(ValueError):
                nop_font.decode(damaged, len(raw))

        reject(0, words[0] & ~(1 << 31))
        reject(21 * 4, words[21] | (2 << 30))  # XOR is not an opcode method.
        for lane in (9, 11):
            pos = 120 + sum(n & 0x3fffffff for n in words[3:3+2*lane:2])
            reject(pos, 0)
            reject(pos + 16, 0xffffffff)
            reject(pos, struct.unpack_from("<I", frame, pos)[0] + 1)

    def test_hint_compaction_keeps_operands_out_of_opcode_stream(self):
        # A byte matching a PUSH within a literal must never start a new
        # instruction. Exercise every opcode, both count extremes and the
        # final short push where no input remains for a wider read.
        instructions = bytearray()
        for op in range(256):
            if op in (64, 65):
                for count in (0, 255):
                    instructions.extend((op, count))
                    instructions.extend(b"\xb8" * (count << (op & 1)))
            else:
                instructions.append(op)
                if 176 <= op <= 191:
                    instructions.extend(b"\x40" * (((op & 7) + 1) << (op >= 184)))
        instructions.extend(b"\xb0\xbf")
        head = struct.pack(">hhhhhHH", 1, 0, 0, 0, 0, 1, len(instructions))
        raw = bytes(self._repeated_glyph(head + instructions + b"\x39\x01", 256))
        start, length, lanes = nop_font._split(raw)
        self.assertEqual(nop_repack._native.split_font(raw, start, length), lanes)
        frame = nop_repack._native.encode_font_fast(raw, 1)
        self.assertIsNotNone(frame)
        self.assertEqual(nop_repack._native.decode_font(frame, len(raw)), raw)

    def test_vector_flags_repeat_boundaries_and_short_pushes(self):
        # Include every coordinate width and unused high bit. Place runs on
        # either side of a 16-byte batch and an incomplete final batch.
        singles = bytes(f for f in range(256) if not f & 8)
        flags = singles[:15] + b"\x39\xff" + singles[15:47] + b"\x0f\x02" + singles[47:]
        points = len(singles) + 256 + 3
        hints = (b"\x40\x00\x41\x00" + b"".join(
            bytes([0xb0 + i]) + bytes(range(i + 1)) for i in range(8)))
        head = struct.pack(">hhhhhHH", 1, 0, 0, 0, 0, points - 1, len(hints))
        coords = bytes(range(131)) * 2
        glyph = head + hints + flags + coords
        raw = bytes(self._repeated_glyph(glyph, 1024))
        g, gs, lanes = nop_font._split(raw)
        self.assertEqual(nop_repack._native.split_font(raw, g, gs), lanes)
        frame = nop_repack._native.encode_font_fast(raw, 4)
        self.assertIsNotNone(frame)
        self.assertEqual(nop_repack._native.decode_font(frame, len(raw)), raw)
        with patch.object(nop_repack._native, "decode_font", return_value=None):
            self.assertEqual(nop_font.decode(frame, len(raw)), raw)
        # The last flag now starts a repeat longer than the one point left.
        last = g + len(head) + len(hints) + len(flags) - 1
        bad = raw[:last] + b"\x39\xff" + raw[last+2:]
        self.assertIsNone(nop_repack._native.encode_font_fast(bad, 4))

    def test_quick_parallel_glyph_splits_preserve_cross_boundary_pushes(self):
        # Equal-sized glyphs put an exact boundary halfway through the table.
        # The format stores one continuous instruction stream across glyphs.
        count, n = 256, 16384
        glyph = struct.pack(">hhhhhHH", 1, 0, 0, 0, 0, 1, n) + b"\x01" * n + b"\x39\x01"
        source = self._repeated_glyph(glyph, count)
        g, gs, _ = nop_font._layout(source)
        fast = nop_repack._native.encode_font_fast
        for cross_boundary in (False, True):
            if cross_boundary:
                source[g + gs // 2 - 3] = 0xb0  # PUSHB[1] takes the next glyph's first byte.
            raw = bytes(source)
            frame = fast(raw, 2)
            self.assertIsNotNone(frame)
            self.assertEqual(frame, fast(raw, 1))
            self.assertEqual(nop_font.decode(frame, len(raw)), raw)
        source[g + gs - 3] = 0xb0  # The last glyph has no successor.
        self.assertIsNone(fast(bytes(source), 2))

        # Exercise every fixed width and consecutive variable byte/word
        # counts at different offsets inside the 16-opcode vectors.
        fixed = b"".join(bytes([base + i]) + bytes([0x40 + i]) * ((i + 1) * width)
                         for base, width in ((0xb0, 1), (0xb8, 2)) for i in range(8))
        sequence = fixed + b"\x40\x02ab\x41\x01cd\x40\0\x41\0" + b"\x01" * 73
        program = (sequence * (n // len(sequence))).ljust(n, b"\x01")
        for i in range(count):
            at = g + i * len(glyph) + 14
            source[at:at + n] = program
        raw = bytes(source)
        self._check_parallel_operands(raw, fast(raw, 6))
        hybrid = getattr(nop_repack._native, "encode_font_hybrid", None)
        if hybrid is not None:
            frame = hybrid(raw, 6)
            self.assertEqual(frame, hybrid(raw, 1))
            self.assertTrue(frame[3] & 128)
            self._check_parallel_operands(raw, frame)

    def _check_parallel_operands(self, raw, frame):
        decode = nop_repack._native.decode_font
        self.assertEqual(decode(frame, len(raw)), raw)
        # Keep all framing lengths and the total decoded length consistent
        # while introducing extra demand for an absent count or operand.
        header = list(struct.unpack_from("<30I", frame))
        pos = 120 + sum(word & 0x3fffffff for word in header[3:21:2])
        end = pos + (header[21] & 0x3fffffff)
        ops = nop_font._decode_lane((header[20], 1 << 30, frame[pos:end]))
        self.assertGreaterEqual(len(ops), 1 << 20)
        for extra in (b"\x40", b"\xb0", b"\xb8"):
            payload = zlib.compress(ops[:-1] + extra)
            header[21] = (2 << 30) | len(payload)
            bad = struct.pack("<30I", *header) + frame[120:pos] + payload + frame[end:]
            self.assertIsNone(decode(bad, len(raw)))

    def test_quick_frame_reads_with_both_existing_readers(self):
        # Extra data beyond the tables also exercises the parallel threshold.
        raw = hinted_font() + bytes(800000)
        fast = nop_repack._native.encode_font_fast
        frame = fast(raw, 6)
        self.assertIsNotNone(frame)
        self.assertEqual(frame, fast(raw, 1))
        self.assertLess(len(frame), len(raw))
        self.assertEqual(nop_font.decode(frame, len(raw)), raw)
        with patch.object(nop_repack._native, "decode_font", return_value=None):
            self.assertEqual(nop_font.decode(frame, len(raw)), raw)
        for invalid in (frame[:-1], frame + b"X"):
            with self.assertRaises(ValueError):
                nop_font.decode(invalid, len(raw))
        self.assertIsNone(fast(raw, 0))
        self.assertIsNone(fast(raw[:500], 4))
        self.assertIsNone(fast(raw[:4] + bytes(len(raw) - 4), 4))

    def test_quick_operand_delta_matches_portable_reader(self):
        source = bytearray(hinted_font())
        g, _, offsets = nop_font._layout(source)
        for left, right in zip(offsets, offsets[1:]):
            start = g + left
            if left == right or source[start:start+2] != b"\0\1":
                continue
            # One NPUSHB spanning the existing instruction space. Successive
            # bytes have many more repeated XOR deltas than literal values.
            n = struct.unpack_from(">H", source, start + 12)[0] - 2
            source[start+14:start+16+n] = bytes((64, n)) + bytes(range(n))
        raw = bytes(source)
        frame = nop_repack._native.encode_font_fast(raw, 2)
        self.assertEqual(struct.unpack_from("<I", frame, 12 + 8 * 11)[0] >> 30, 3)
        self.assertEqual(nop_font.decode(frame, len(raw)), raw)
        with patch.object(nop_repack._native, "decode_font", return_value=None):
            self.assertEqual(nop_font.decode(frame, len(raw)), raw)

    def test_all_lanes_match_with_both_offset_widths(self):
        original = hinted_font()
        g, gs, _ = nop_font._layout(original)
        head = struct.unpack_from(">I", original, 20)[0]
        loca = struct.unpack_from(">I", original, 68)[0]
        for extra in (b"", b"padding"):
            raw = original + extra
            fields = nop_repack._native.split_font(raw, g, gs)
            self.assertEqual(fields, nop_font._split(raw)[2])
            self.assertEqual(sum(map(len, fields)), len(raw))
        # A narrow loca table stores half-offsets. Use one compound glyph
        # and one large, even-aligned hinted glyph.
        narrow = bytearray(original)
        narrow[head + 50:head + 52] = b"\0\0"
        struct.pack_into(">H", narrow, struct.unpack_from(">I", original, 52)[0] + 4, 2)
        narrow[g:g+18] = b"\xff\xff" + bytes(16)
        hints = bytes((0xb1, 1, 2, 0x41, 1, 0, 15)) * 5000
        body = struct.pack(">hhhhhHH", 1, 0, 0, 0, 0, 1, len(hints)) + hints + b"\x39\x01"
        narrow[g+18:g+18+len(body)] = body
        struct.pack_into(">HHH", narrow, loca, 0, 9, 9+len(body)//2)
        raw = bytes(narrow)
        self.assertEqual(nop_repack._native.split_font(raw, g, gs), nop_font._split(raw)[2])

    def test_splitter_rejects_invalid_ranges_and_operands(self):
        raw = hinted_font()
        g, gs, offsets = nop_font._layout(raw)
        split = nop_repack._native.split_font
        for start, length in ((0, gs), (g, gs + 1), (len(raw), 1), (g, 0)):
            self.assertIsNone(split(raw, start, length))
        for pos, change in ((g+12, b"\xff\xff"), (g+14+190, b"\x39\xff"),
                            (g+offsets[-1]-7, b"\xbf")):
            damaged = raw[:pos] + change + raw[pos+len(change):]
            self.assertIsNone(split(damaged, g, gs))
            self.assertIsNone(nop_repack._native.encode_font_fast(damaged, 3))


@unittest.skipUnless(sys.platform == "darwin" and hasattr(nop_repack._native, "decode_font"),
                     "native font decoder requires the macOS codec")
class NativeFontDecode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = hinted_font()
        cls.start, cls.length, cls.lanes = nop_font._split(cls.source)

    def wire(self, overrides=None, extra=None):
        # Use each codec and force XOR on a small operand lane for coverage.
        fields, data = [], []
        for i, lane in enumerate(self.lanes):
            raw = bytes((overrides or {}).get(i, lane))
            method, payload = 0, b""
            if raw:
                if i == 11:
                    delta = raw[:1] + bytes(x ^ y for x, y in zip(raw, raw[1:]))
                    method, payload = 3, nop_repack._native.encode_lane(delta)
                elif i in (1, 5, 9):
                    method, payload = 1, nop_repack._native.encode_lane(raw)
                elif i in (3, 10):
                    method, payload = 2, zlib.compress(raw)
                else:
                    _, payload = nop_font._compress(raw, False)
            if i == extra:
                payload += b"X"
            fields.extend([len(raw), (method << 30) | len(payload)])
            data.append(payload)
        return struct.pack("<30I", self.start, self.length, *fields) + b"".join(data)

    def test_mixed_lanes_match_portable_and_reject_trailing_bytes(self):
        frame, size = self.wire(), len(self.source)
        decode = nop_repack._native.decode_font
        self.assertEqual(decode(frame, size), self.source)
        with patch.object(nop_repack._native, "decode_font", return_value=None):
            self.assertEqual(nop_font.decode(frame, size), self.source)
        for i in (0, 3, 5, 11):
            self.assertIsNone(decode(self.wire(extra=i), size))
        for bad in (frame[:-1], frame + b"X", b"\xff" * 8 + frame[8:]):
            self.assertIsNone(decode(bad, size))
        self.assertIsNone(decode(frame, 1 + (32 << 20)))
        self.assertIsNone(decode(frame, size - 1))

    def test_invalid_tables_hints_and_glyph_shapes(self):
        def change(i, at, data):
            buf = bytearray(self.lanes[i])
            buf[at:at + len(data)] = data
            return self.wire({i: buf})

        for invalid in (
            change(0, 12, b"loca"),                         # duplicate table tag
            change(0, 20, struct.pack(">I", self.start)),   # head overlaps glyf
            change(0, len(self.lanes[0]) - 8, b"\xff" * 4), # out-of-range offset
            change(3, 0, b"\xff\xff"),                      # instruction overrun
            change(5, 1, b"\xff"),                          # excessive flag run
            change(9, 0, b"\xbb"),                          # missing PUSH operands
        ):
            self.assertIsNone(nop_repack._native.decode_font(invalid, len(self.source)))
            with self.assertRaises(ValueError):
                nop_font.decode(invalid, len(self.source))
