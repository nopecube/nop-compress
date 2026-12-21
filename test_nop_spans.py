# SPDX-License-Identifier: GPL-3.0-only
import bz2
import io
import lzma
import random
import unittest
from unittest.mock import patch
import zipfile
import zlib

from nop_codec import RAW, _bounded_xz, _pack_numeric, _possible_bzip, decode_block, encode_block
from nop_delta import BlockHistory, REFERENCE, SLOTS, SPANS, _encode_patch


def literal(data, mode):
    return RAW, data


class ShiftedBlockTests(unittest.TestCase):
    def test_short_edit_script_matches_full_xor_trial(self):
        rng = random.Random(208)
        for n in (512, 4096, 65536, 1 << 20):
            base = rng.randbytes(n)
            for changes in ([0], [n - 1], [1, 63, 64, 65, n // 2], range(127, 255),
                            range(0, n, 17)):
                edited = bytearray(base)
                for index in changes:
                    edited[index] ^= 1
                data = bytes(edited)
                for mode in ("fast", "max"):
                    with patch("nop_delta._tiny_patch", return_value=None):
                        old = _encode_patch(7, base, data, mode)
                    self.assertEqual(_encode_patch(7, base, data, mode), old)

    def test_bzip_bound_keeps_ties_and_handles_initial_rle(self):
        rng = random.Random(450)
        noise = rng.randbytes(200000)
        self.assertFalse(_possible_bzip(noise, 4096))
        # Four-byte runs expand. Runs longer than 255 split. Include a
        # long run crossing the sample boundaries and multiple BWT blocks.
        runs = b"".join(bytes([i]) * count for i in range(128)
                        for count in (3, 4, 255, 256, 259))
        for data in (b"a", noise, runs, bytes(300000) + runs, noise * 5,
                     b"aaaabbbbccccdddd" * 60000):
            length = len(bz2.compress(data))
            self.assertTrue(_possible_bzip(data, length))

    def test_numeric_prefix_cannot_discard_a_tie(self):
        data = random.Random(19).randbytes(131072)
        model = (1, 2, [1, 2])
        numeric = _pack_numeric(data, model)
        self.assertIsNone(_pack_numeric(data, model, 1024))
        tie = min(len(numeric), len(zlib.compress(numeric, 9)))
        self.assertEqual(_pack_numeric(data, model, tie), numeric)
        # A large first lane may still compress well. It must not be
        # rejected solely because the uncompressed script looks too big.
        data = data[:256] * 512
        numeric = _pack_numeric(data, model)
        self.assertEqual(_pack_numeric(data, model, len(zlib.compress(numeric, 9))), numeric)

    def test_small_ceiling_preserves_the_winning_representation(self):
        base = random.Random(331).randbytes(65536)
        for data in (base[:401] + b"!" + base[402:], b"insert" + base,
                     b"insert" * 16 + base, base[:8192] * 8):
            results = []
            for bounded in (True, False):
                writer = BlockHistory(True)
                writer.encode(base, "max", encode_block)
                results.append(writer.encode(data, "max", encode_block, bounded=bounded))
            self.assertEqual(*results)

    def test_insert_delete_and_second_revision(self):
        base = random.Random(911).randbytes(65536)
        revised = base[:3157] + b"inserted content\n" * 35 + base[3157:33456] + base[34179:]
        revision2 = b"latest\n" + revised
        for mode in ("fast", "smart", "balanced", "max"):
            writer, reader = BlockHistory(True), BlockHistory()
            for i, data in enumerate((base, revised, revision2, revision2)):
                kind, packed = writer.encode(data, mode, encode_block)
                if i == 3:
                    self.assertEqual(kind, REFERENCE)
                if i in (1, 2) and mode != "fast":
                    self.assertEqual(kind, SPANS)
                    self.assertLess(len(packed), 128)
                if mode == "fast":
                    self.assertNotEqual(kind, SPANS)
                self.assertEqual(reader.decode(kind, packed, len(data), decode_block), data)

    def test_ceiling_preserves_stream_on_tie(self):
        base = random.Random(123).randbytes(120000)
        data = base * 4
        original = lzma.compress(data, preset=6)
        self.assertEqual(_bounded_xz(data, len(original)), original)
        self.assertIsNone(_bounded_xz(data, 4096))

    def test_two_slots_and_unequal_tail_across_window_wrap(self):
        rng = random.Random(17)
        writer, reader = BlockHistory(True), BlockHistory()
        for _ in range(SLOTS - 1):
            data = rng.randbytes(300)
            writer.add(data)
            reader.add(data)
        a, b = rng.randbytes(1 << 20), rng.randbytes(1 << 20)
        for data in (a, b):
            writer.add(data)
            reader.add(data)
        for data in (a[-897:] + b[:-897], b[-897:]):
            kind, packed = writer.encode(data, "balanced", literal)
            self.assertEqual(kind, SPANS)
            self.assertLess(len(packed), 20)
            self.assertEqual(reader.decode(kind, packed, len(data), decode_block), data)

    def test_many_small_edits_and_extensive_literal_gap(self):
        rng = random.Random(92)
        base = rng.randbytes(66000)
        edited = b"*".join(base[i:i + 301] for i in range(0, len(base), 301))
        for data in (edited, edited[:33000] + b"\0" * 9999 + edited[33000:]):
            writer, reader = BlockHistory(True), BlockHistory()
            writer.add(base)
            reader.add(base)
            kind, packed = writer.encode(data, "max", literal)
            self.assertEqual(kind, SPANS)
            self.assertLess(len(packed), len(data) // 4)
            self.assertEqual(reader.decode(kind, packed, len(data), decode_block), data)

    def test_reordered_zip_members_are_found_between_edited_regions(self):
        rng = random.Random(27)
        parts = [rng.randbytes(8192) for _ in range(9)]

        def archive(parts):
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w") as stream:
                for i, content in enumerate(parts):
                    stream.writestr(zipfile.ZipInfo(str(i)), content, zipfile.ZIP_DEFLATED)
            return output.getvalue()

        base = archive(parts)
        revised = [rng.randbytes(8200) for _ in parts]
        revised[1], revised[6], revised[7] = parts[5], parts[0], parts[3]
        data = archive(revised)
        writer, reader = BlockHistory(True), BlockHistory()
        writer.add(base)
        reader.add(base)
        kind, packed = writer.encode(data, "max", literal)
        self.assertEqual(kind, SPANS)
        self.assertLess(len(packed), 3 * len(data) // 4)
        self.assertEqual(reader.decode(kind, packed, len(data), decode_block), data)

    def test_text_revisions_with_whole_and_sampled_dictionaries(self):
        rng = random.Random(84)
        for count in (240, 1080):
            lines = [f"record {i}: token_{rng.randbytes(16).hex()} key_{rng.randrange(123456)}".encode()
                     for i in range(count)]
            base = b"\n".join(lines) + b"\n"
            for i in range(0, count, 4):
                text = lines[i]
                lines[i] = text[:14] + b" inserted " + text[15:29] + b" X " + text[30:]
            data = b"\n".join(lines) + b"\n"
            writer, reader = BlockHistory(True), BlockHistory()
            writer.add(base)
            reader.add(base)
            kind, packed = writer.encode(data, "max", literal)
            self.assertEqual((kind, packed[:2]), (SPANS, b"\x02\0"))
            self.assertEqual(reader.decode(kind, packed, len(data), decode_block), data)
            for invalid in (packed[:1], b"\x02\xff" + packed[2:],
                            b"\x02\x01" + packed[2:], packed[:-1], packed + b"!",
                            b"\x02\0" + zlib.compress(b"\0\0\1")):
                with self.assertRaises(ValueError):
                    reader.decode(kind, invalid, len(data), decode_block)
            with self.assertRaises(ValueError):
                reader.decode(kind, packed, len(data) - 1, decode_block)

    def test_ranges_framing_and_command_bounds(self):
        reader = BlockHistory()
        reader.add(b"x" * 128)
        malformed = [
            b"", b"\x03", b"\0", b"\0\x21\x01", b"\0\x02\0\x40",
            b"\0\0\0\0", b"\0\0\x75\x40", b"\0\x20\x11!",
            b"\0\0\xff\xff\x80", b"\0\0\0\x41", b"\0\0\0\x3f",
            b"\x01" + zlib.compress(b"\0\0\x40") + b"extra",
            b"\x01" + zlib.compress(b"\0\0\x40")[:-1],
            b"\x01" + zlib.compress(bytes(4096)),
        ]
        for payload in malformed:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    reader.decode(SPANS, payload, 64, decode_block)
                self.assertEqual(reader.next_slot, 1)
        body = b"\0\0\x40" * 1026
        with self.assertRaises(ValueError):
            reader.decode(SPANS, b"\0" + body, 64 * 1026, decode_block)


if __name__ == "__main__":
    unittest.main()
