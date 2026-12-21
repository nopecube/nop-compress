# SPDX-License-Identifier: GPL-3.0-only
import base64
import hashlib
from pathlib import Path
import random
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

import nop_archive as archive
import nop_index as index
import nop_xor
from fixture_v1 import V1_ARCHIVE


def framed_directory(jobs):
    """Small hand-authored streams exercise dependencies regardless of encoder choices."""
    body = bytearray(archive.MAGIC + b"D")
    digest = hashlib.sha256(body)
    for i, (raw, kind, payload) in enumerate(jobs):
        name = f"{i:03d}".encode()
        entry = b"F" + bytes([len(name)]) + name + archive.FILE_SIZE.pack(len(raw))
        body.extend(entry)
        body.extend(archive.BLOCK_HEADER.pack(kind, len(payload)))
        body.extend(payload)
        digest.update(entry)
        digest.update(raw)
    digest.update(b"E")
    return body + b"E" + digest.digest()


class IndexedRestoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.arc = self.root / "data.nop"
        self.idx = self.root / "data.nopi"
        self.out = self.root / "result"

    def extract(self, member, **limits):
        return index.extract_indexed(self.arc, self.out, index=self.idx, only=member, **limits)

    def test_processed_legacy_fixture(self):
        self.arc.write_bytes(base64.b64decode(V1_ARCHIVE))
        archive.unpack(self.arc, self.root / "full")
        index.build_index(self.arc, self.idx)
        stats = self.extract("n.csv")
        self.assertEqual(stats["blocks_read"], 2)
        self.assertEqual(self.out.read_bytes(), (self.root / "full" / "n.csv").read_bytes())

    def test_solid_members_between_dependent_files(self):
        src = self.root / "input"
        middle = src / "b"
        middle.mkdir(parents=True)
        large = random.Random(19).randbytes(8100)
        for name in ("a", "c"):
            (src / name).write_bytes(large)
        for n in range(64):
            (middle / f"ç{n:02}.txt").write_bytes(f"item{n}".encode() if n else b"")
        archive.pack(src, self.arc)
        info = index.build_index(self.arc, self.idx)
        self.assertEqual(info["blocks_total"], 3)
        for member in ("b/ç00.txt", "b/ç12.txt", "a", "c"):
            stats = self.extract(member)
            self.assertEqual(self.out.read_bytes(), (src / member).read_bytes())
            if member.startswith("b"):
                self.assertEqual(stats["blocks_read"], 1)
                self.assertLess(stats["source_bytes_read"], 1024)
            self.out.unlink()
        for limit in (dict(max_bytes=len(large)), dict(max_entries=12)):
            with self.assertRaises(ValueError):
                self.extract("b/ç12.txt", **limit)
        # A valid sidecar checksum alone must never rename a group member.
        body = self.idx.read_bytes()[:-32].replace("ç12.txt".encode(), "ç12.txz".encode())
        self.idx.write_bytes(body + hashlib.sha256(body).digest())
        with self.assertRaisesRegex(ValueError, "group member mismatch"):
            self.extract("b/ç12.txz")
        self.assertFalse(self.out.exists())

    def test_same_slot_patch_chain_and_reference_across_wrap(self):
        rng = random.Random(62)
        blocks = [rng.randbytes(2500) for _ in range(32)]
        jobs = [(part, 0, part) for part in blocks]
        revised = b"!" + blocks[0][1:]
        jobs += [(revised, 254, b"\0\1\0\1!"), (revised, 255, b"\0")]
        self.arc.write_bytes(framed_directory(jobs))
        index.build_index(self.arc, self.idx)
        stats = self.extract("033")
        self.assertEqual(self.out.read_bytes(), revised)
        self.assertEqual((stats["blocks_read"], stats["blocks_total"]), (3, 34))
        self.assertLess(stats["source_bytes_read"], stats["archive_bytes"] // 20)

    def test_multiple_spans_with_separate_dictionary_dependency(self):
        rng = random.Random(91)
        a, b, dictionary, omit = [rng.randbytes(1200) for _ in range(4)]
        data = a[8:72] + b[:64]
        body = b"\x00\x08\x40\x01\x00\x40"
        writer = zlib.compressobj(zdict=dictionary)
        payload = b"\x02\x02" + writer.compress(body) + writer.flush()
        jobs = [(part, 0, part) for part in (a, b, dictionary, omit)]
        jobs += [(data, 253, payload), (data, 255, b"\x04")]
        self.arc.write_bytes(framed_directory(jobs))
        index.build_index(self.arc, self.idx)
        stats = self.extract("005")
        self.assertEqual((stats["blocks_read"], stats["blocks_total"]), (5, 6))
        self.assertEqual(self.out.read_bytes(), data)

    def test_binary_and_base64_projections_across_two_files(self):
        a, b = random.Random(84).randbytes(128), random.Random(22).randbytes(166)
        jobs = [(part, 0, part) for part in (a, b"spare", base64.b64encode(b))]
        projected = base64.b64encode(a) + b
        payload = (struct.pack("<BH", 0, 2)
                   + struct.pack("<BIII", 0, 0, 0, len(a))
                   + struct.pack("<BIII", 34, 0, 0, len(b)))
        jobs += [(projected, 252, payload)]
        self.arc.write_bytes(framed_directory(jobs))
        index.build_index(self.arc, self.idx)
        stats = self.extract("003")
        self.assertEqual((stats["blocks_read"], stats["blocks_total"]), (3, 4))
        self.assertEqual(self.out.read_bytes(), projected)

    def test_nested_names_lightweight_read_and_archive_wide_limits(self):
        root = self.root / "src"
        (root / "klasör").mkdir(parents=True)
        (root / "a").write_bytes(random.Random(22).randbytes(65536))
        (root / "klasör" / "İ.txt").write_bytes(b"hello")
        (root / "z").write_bytes(b"last")
        archive.pack(root, self.arc)
        made = index.build_index(self.arc, self.idx)
        self.assertEqual(made["entries"], 5)
        for member in (None, "", "missing", "../z", "klasör/", ".", "klasör/i.txt"):
            with self.assertRaises(ValueError):
                self.extract(member)
        for limits in ({"max_bytes": 65541}, {"max_entries": 4}):
            with self.assertRaises(ValueError):
                self.extract("klasör/İ.txt", **limits)
        stats = self.extract("klasör\\İ.txt")
        self.assertEqual(self.out.read_bytes(), b"hello")
        self.assertEqual((stats["blocks_read"], stats["blocks_total"]), (1, 3))
        self.assertLess(stats["source_bytes_read"], 100)
        with self.assertRaises(FileExistsError):
            self.extract("z")
        self.assertEqual(self.out.read_bytes(), b"hello")

    def test_empty_and_multiblock_roots(self):
        src = self.root / "input"
        for data in (b"", bytes(2 * archive.BLOCK + 173)):
            src.write_bytes(data)
            archive.pack(src, self.arc)
            index.build_index(self.arc, self.idx)
            self.extract(".")
            self.assertEqual(self.out.read_bytes(), data)
            for file in (self.arc, self.idx, self.out):
                file.unlink()

    def test_indexed_whole_file_restore_uses_sparse_writer(self):
        data = bytearray(4 * archive.BLOCK)
        data[:11] = b"first range"
        data[2 * archive.BLOCK + 17:2 * archive.BLOCK + 17 + 4096] = bytes(range(256)) * 16
        grammar = nop_xor.Grammar()
        grammar.feed(data)
        payload = grammar.encode(len(data))
        self.assertIsNotNone(payload)

        header = archive.MAGIC + b"F" + archive.FILE_SIZE.pack(len(data))
        self.arc.write_bytes(header + archive.BLOCK_HEADER.pack(archive.XOR_FILE, len(payload))
                             + payload + hashlib.sha256(header + data).digest())
        self.assertEqual(archive.verify(self.arc, stats=True)["blocks"].get(archive.XOR_FILE), 1)
        index.build_index(self.arc, self.idx)

        with patch.object(index, "_write_block", wraps=index._write_block) as write_block, \
             patch.object(archive, "_enable_sparse", wraps=archive._enable_sparse) as enable_sparse:
            self.extract(".")
        self.assertGreater(write_block.call_count, 0)
        self.assertTrue(any(len(call.args[1]) >= 65536 and not any(call.args[1])
                            for call in write_block.call_args_list))
        self.assertGreater(enable_sparse.call_count, 0)
        self.assertEqual(self.out.read_bytes(), data)

    def test_wrong_archive_and_corrupt_index_publish_nothing(self):
        src = random.Random(20).randbytes(64)
        original = framed_directory([(src, 0, src), (src, 255, b"\0")])
        self.arc.write_bytes(original)
        index.build_index(self.arc, self.idx)
        sidecar = self.idx.read_bytes()
        for changed in (sidecar[:-1], sidecar + b"!", bytes(len(sidecar))):
            self.idx.write_bytes(changed)
            with self.assertRaises(ValueError):
                self.extract("001")
        self.idx.write_bytes(sidecar)
        for offset in (0, original.index(src), original.index(b"001"), -1):
            damaged = original.copy()
            damaged[offset] ^= 1
            self.arc.write_bytes(damaged)
            with self.assertRaises(ValueError):
                self.extract("001")
        self.arc.write_bytes(original[:-1])
        with self.assertRaises(ValueError):
            self.extract("001")
        self.idx.unlink()
        with self.assertRaises(ValueError):
            index.build_index(self.arc, self.idx)
        self.assertFalse(self.idx.exists())
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob(".nop-*")))

    def test_index_size_block_and_mask_bounds(self):
        self.arc.write_bytes(framed_directory([(b"abc", 0, b"abc")]))
        with patch.object(index, "MAX_INDEX_BLOCKS", 0):
            with self.assertRaises(ValueError):
                index.build_index(self.arc, self.idx)
        index.build_index(self.arc, self.idx)
        with patch.object(index, "MAX_INDEX_BYTES", 1):
            with self.assertRaises(ValueError):
                self.extract("000")
        sidecar = bytearray(self.idx.read_bytes())
        mask = sidecar.index(hashlib.sha256(b"abc").digest()) - 4
        struct.pack_into("<I", sidecar, mask, 1)
        sidecar[-32:] = hashlib.sha256(sidecar[:-32]).digest()
        self.idx.write_bytes(sidecar)
        with self.assertRaises(ValueError):
            self.extract("000")
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
