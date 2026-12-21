# SPDX-License-Identifier: GPL-3.0-only
import hashlib
import os
import random
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from nop_archive import BLOCK, BLOCK_HEADER, FILE_SIZE, MAGIC, pack, unpack, verify
from nop_delta import PATCH, REFERENCE, BlockHistory


def mark_sparse(stream):
    import ctypes
    import msvcrt
    from ctypes import wintypes
    returned = wintypes.DWORD()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    if not kernel.DeviceIoControl(wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno())),
                                  0x900C4, None, 0, None, 0, ctypes.byref(returned), None):
        raise ctypes.WinError(ctypes.get_last_error())


def allocated_bytes(path):
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCompressedFileSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetCompressedFileSizeW.restype = wintypes.DWORD
    high = wintypes.DWORD()
    low = kernel.GetCompressedFileSizeW(str(path), ctypes.byref(high))
    return (high.value << 32) + low


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.src = self.root / "kaynak"
        self.arc = self.root / "deneme.nop"
        self.dst = self.root / "sonuç"

    def test_cli_folder_round_trip(self):
        self.src.mkdir()
        (self.src / "İstanbul").mkdir()
        (self.src / "İstanbul" / "ölçü.txt").write_bytes("Iıİi\n".encode())
        (self.src / "boş").mkdir()
        (self.src / "empty").touch()
        cli = [sys.executable, str(Path(__file__).with_name("nop.py"))]
        for args in (["c", self.src, "-o", self.arc], ["t", self.arc], ["x", self.arc, "-o", self.dst]):
            result = subprocess.run(cli + args, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.dst / "İstanbul" / "ölçü.txt").read_bytes(), "Iıİi\n".encode())
        self.assertTrue((self.dst / "boş").is_dir())
        self.assertEqual((self.dst / "empty").read_bytes(), b"")
        second = self.root / "second.nop"
        pack(self.dst, second)
        self.assertEqual(self.arc.read_bytes(), second.read_bytes())

    def test_lookahead_prefetches_whole_file_and_keeps_digest_valid(self):
        events = []
        def encode(data, mode, workers):
            events.append((threading.current_thread().name, data))
            return b"packed"

        self.src.mkdir()
        original = random.Random(108).randbytes(65536)
        earlier = random.Random(109).randbytes(8192)
        (self.src / "00-before.bin").write_bytes(earlier)
        (self.src / "payload.bin").write_bytes(original)

        def decode(payload, size):
            self.assertEqual((payload, size), (b"packed", len(original)))
            return original

        with patch("nop_whole.encoder", return_value=(14, encode)), patch("nop_streamcodec.decode", decode):
            result = pack(self.src, self.arc, workers=2, stats=True)
            unpack(self.arc, self.dst)

        self.assertEqual(result["source_bytes"], len(original) + len(earlier))
        self.assertEqual(result["archive_bytes"], self.arc.stat().st_size)
        self.assertEqual(len(events), 1)
        self.assertNotEqual(events[0][0], "MainThread")
        self.assertEqual(events[0][1], original)
        self.assertEqual((self.dst / "00-before.bin").read_bytes(), earlier)
        self.assertEqual((self.dst / "payload.bin").read_bytes(), original)

    def test_large_lookahead_waits_for_the_next_member(self):
        # 40 + 64 MiB exceeds the queue budget. Submitting the later small
        # files first would leave a stale future for the already consumed 64.
        from io import BytesIO
        from unittest.mock import Mock
        from nop_archive import _Writer

        writer = _Writer(BytesIO(), "balanced", Mock(), 6)
        sizes = [40, 64, 30, 26]
        for member, size in enumerate(sizes):
            writer.whole_prefetch_pending.append(
                (member, None, b"", size << 20, 14, None, 1, None))
        writer.refill_whole_prefetch()
        for member, size in enumerate(sizes):
            self.assertLessEqual(writer.whole_prefetch_bytes, 96 << 20)
            self.assertIn(member, writer.whole_prefetch)
            _, reserved = writer.whole_prefetch.pop(member)
            self.assertEqual(reserved, size << 20)
            writer.release_whole_prefetch(reserved)
        self.assertEqual(writer.whole_prefetch_bytes, 0)
        self.assertFalse(writer.whole_prefetch_pending)
        self.assertFalse(writer.whole_prefetch)

    def test_lookahead_schedules_only_a_reserved_prefix_by_size(self):
        from io import BytesIO
        from unittest.mock import Mock
        from nop_archive import _Writer
        pool = Mock()
        writer = _Writer(BytesIO(), "balanced", pool, 6)
        for member, size in enumerate((1, 30, 40, 27, 2)):
            writer.whole_prefetch_pending.append(
                (member, None, b"", size << 20, 14, None, 1, None))
        writer.refill_whole_prefetch()
        self.assertEqual([call.args[1] for call in pool.submit.call_args_list], [2, 1, 0])
        self.assertEqual(writer.whole_prefetch_bytes, 71 << 20)
        for member in range(5):
            _, reserved = writer.whole_prefetch.pop(member)
            writer.release_whole_prefetch(reserved)
            self.assertLessEqual(writer.whole_prefetch_bytes, 96 << 20)
        self.assertEqual(writer.whole_prefetch_bytes, 0)
        self.assertEqual(pool.submit.call_count, 5)

    def test_prefetched_whole_file_fallback_uses_checked_bytes(self):
        self.src.mkdir()
        original = random.Random(110).randbytes(65536)
        (self.src / "00-before.bin").write_bytes(random.Random(111).randbytes(8192))
        (self.src / "payload.bin").write_bytes(original)
        calls = []

        def encode(data, mode, workers):
            calls.append((threading.current_thread().name, data))
            return None

        with patch("nop_whole.encoder", return_value=(14, encode)):
            result = pack(self.src, self.arc, workers=2, stats=True)
            unpack(self.arc, self.dst)

        self.assertEqual(result["source_bytes"], 73728)
        self.assertEqual(len(calls), 1)
        self.assertNotEqual(calls[0][0], "MainThread")
        self.assertEqual(calls[0][1], original)
        self.assertEqual((self.dst / "payload.bin").read_bytes(), original)

    def test_grammar_candidate_preempts_whole_file_prefetch(self):
        self.src.mkdir()
        original = random.Random(112).randbytes(256) * 256
        (self.src / "payload.bin").write_bytes(original)
        with patch("nop_whole.encoder", side_effect=AssertionError("unexpected whole-file trial")):
            result = pack(self.src, self.arc, workers=2, stats=True)
            unpack(self.arc, self.dst)

        self.assertEqual(result["source_bytes"], len(original))
        self.assertEqual((self.dst / "payload.bin").read_bytes(), original)

    def test_zero_bytes_exact_vector(self):
        self.src.touch()
        pack(self.src, self.arc)
        header = MAGIC + b"F" + bytes(8)
        self.assertEqual(self.arc.read_bytes(), header + hashlib.sha256(header).digest())
        unpack(self.arc, self.dst, max_bytes=0, max_entries=1)
        self.assertEqual(self.dst.read_bytes(), b"")

    def test_hand_written_v1_numeric_and_reference_records(self):
        # Independent decoder vector: one little-endian uint16 lane, slope -2.
        payload = bytes.fromhex("02 01 01 34 12 fe ff")
        data = b"".join(struct.pack("<H", 0x1234 - 2 * i) for i in range(8))
        prefix = MAGIC + b"D"
        first = b"F\x01a" + FILE_SIZE.pack(len(data))
        second = b"F\x01b" + FILE_SIZE.pack(len(data))
        digest = hashlib.sha256(prefix + first + data + second + data + b"E").digest()
        self.arc.write_bytes(prefix + first + BLOCK_HEADER.pack(4, len(payload)) + payload
                             + second + BLOCK_HEADER.pack(255, 1) + b"\x00E" + digest)
        unpack(self.arc, self.dst)
        self.assertEqual((self.dst / "a").read_bytes(), data)
        self.assertEqual((self.dst / "b").read_bytes(), data)

    def test_references_and_both_patch_encodings(self):
        base = random.Random(9).randbytes(BLOCK)
        sparse = bytearray(base)
        sparse[7] ^= 19
        dense = bytearray(sparse)
        for i in range(33_000, 180_000):
            dense[i] ^= 57
        original = base + base + sparse + dense + b"tail"
        self.src.write_bytes(original)
        pack(self.src, self.arc)
        with self.arc.open("rb") as stream:
            stream.seek(len(MAGIC) + 1 + 8)
            for expected, scheme in [(0, None), (REFERENCE, None), (PATCH, 1), (PATCH, 0)]:
                kind, length = BLOCK_HEADER.unpack(stream.read(BLOCK_HEADER.size))
                self.assertEqual(kind, expected)
                payload = stream.read(length)
                if scheme is not None:
                    self.assertEqual(payload[1], scheme)
        unpack(self.arc, self.dst)
        self.assertEqual(self.dst.read_bytes(), original)

    def test_ring_eviction_and_wrap(self):
        enc = BlockHistory(encoding=True)
        dec = BlockHistory()
        blocks = [random.Random(i).randbytes(1024) for i in range(40)]
        for data in blocks + blocks[-5:] + blocks[:4]:
            kind, payload = enc.encode(data, "fast", lambda x, mode: (0, x))
            self.assertEqual(dec.decode(kind, payload, len(data), lambda k, p, s: p), data)
        self.assertEqual(len(enc.exact), 32)

    def test_overwrite_and_self_inclusion(self):
        self.src.mkdir()
        with self.assertRaises(ValueError):
            pack(self.src, self.src / "self.nop")
        self.arc.write_bytes(b"preserve")
        with self.assertRaises(FileExistsError):
            pack(self.src, self.arc)
        self.assertEqual(self.arc.read_bytes(), b"preserve")
        self.dst.mkdir()
        with self.assertRaises(FileExistsError):
            unpack(self.arc, self.dst)

    def test_quotas(self):
        self.src.mkdir()
        (self.src / "a").write_bytes(b"a" * 200)
        (self.src / "b").write_bytes(b"b" * 200)
        pack(self.src, self.arc)
        for kwargs in ({"max_bytes": 399}, {"max_entries": 2}):
            with self.assertRaises(ValueError):
                unpack(self.arc, self.dst, **kwargs)
            self.assertFalse(self.dst.exists())
        verify(self.arc, max_bytes=400, max_entries=3)

    def test_invalid_archives_leave_no_output(self):
        header = MAGIC + b"F" + FILE_SIZE.pack(1024)
        invalid = [b"NOP", header + BLOCK_HEADER.pack(255, 1) + b"\0",
                   header + BLOCK_HEADER.pack(0, 9000), header + BLOCK_HEADER.pack(253, 0)]
        for name in [b".", b"..", b"C:abc", b"bad/name", b"bad\\name", b"NUL.txt", b"CON .txt"]:
            invalid.append(MAGIC + b"DF" + bytes([len(name)]) + name)
        self.src.write_bytes(random.Random(23).randbytes(3072))
        pack(self.src, self.arc)
        original = self.arc.read_bytes()
        invalid.extend([original[:-1], original + b"!", original[:-1] + bytes([original[-1] ^ 255])])
        flipped = bytearray(original)
        flipped[25] ^= 1
        invalid.append(flipped)
        for value in invalid:
            self.arc.write_bytes(value)
            with self.assertRaises(ValueError):
                unpack(self.arc, self.dst)
            self.assertFalse(self.dst.exists())
        self.assertFalse(list(self.root.glob(".nop-*")))

    def test_portable_collisions(self):
        raw = MAGIC + b"DF\x01A" + bytes(8) + b"F\x01a" + bytes(8) + b"E"
        self.arc.write_bytes(raw + hashlib.sha256(raw).digest())
        with self.assertRaisesRegex(ValueError, "duplicate"):
            verify(self.arc)

    def test_publication_race_preserves_competing_file(self):
        self.src.write_bytes(b"hello")
        import nop_archive
        original_publish = nop_archive._publish

        def competing_writer(staged, dst):
            dst.write_bytes(b"competing output")
            original_publish(staged, dst)

        with patch("nop_archive._publish", competing_writer), self.assertRaises(FileExistsError):
            pack(self.src, self.arc)
        self.assertEqual(self.arc.read_bytes(), b"competing output")

    @unittest.skipUnless(os.name == "nt" and os.getenv("NOP_LARGE_TESTS") == "1",
                         "Set NOP_LARGE_TESTS=1 on Windows NTFS for the >4 GiB test")
    def test_sparse_file_above_four_gibibytes(self):
        nblocks = 4096
        tail = b"nonzero tail beyond the uint32 boundary"
        size = nblocks * BLOCK + len(tail)
        with self.src.open("xb") as stream:
            mark_sparse(stream)
            stream.seek(nblocks * BLOCK)
            stream.write(tail)
        self.assertTrue(self.src.stat().st_file_attributes & 0x200)  # FILE_ATTRIBUTE_SPARSE_FILE
        self.assertEqual(self.src.stat().st_size, size)
        pack(self.src, self.arc, mode="fast")
        verify(self.arc, max_bytes=size)
        with self.assertRaisesRegex(ValueError, "byte limit"):
            verify(self.arc, max_bytes=size - 1)
        digest = hashlib.sha256(MAGIC + b"F" + FILE_SIZE.pack(size))
        zeros = bytes(BLOCK)
        for _ in range(nblocks):
            digest.update(zeros)
        digest.update(tail)
        self.assertLess(self.arc.stat().st_size, 30_000)
        self.assertEqual(self.arc.read_bytes()[-32:], digest.digest())
        unpack(self.arc, self.dst, max_bytes=size)
        self.assertEqual(self.dst.stat().st_size, size)
        self.assertTrue(self.dst.stat().st_file_attributes & 0x200)
        self.assertLess(allocated_bytes(self.dst), BLOCK)
        with self.src.open("rb") as source, self.dst.open("rb") as restored:
            self.assertEqual(hashlib.file_digest(restored, "sha256").digest(),
                             hashlib.file_digest(source, "sha256").digest())

    @unittest.skipUnless(os.name == "nt" and os.getenv("NOP_LARGE_TESTS") == "1",
                         "Set NOP_LARGE_TESTS=1 on Windows NTFS for the large trailing hole")
    def test_sparse_files_keep_a_two_gibibyte_trailing_hole(self):
        size = (4 << 30) + (128 << 10)
        with self.src.open("xb") as stream:
            mark_sparse(stream)
            stream.write(b"first range")
            stream.seek((2 << 30) + 17)
            stream.write(bytes(range(256)) * 16)
            stream.seek(size - 1)
            stream.write(b"\0")
        pack(self.src, self.arc, mode="max")
        unpack(self.arc, self.dst)
        self.assertEqual(self.dst.stat().st_size, size)
        self.assertTrue(self.dst.stat().st_file_attributes & 0x200)
        # Two data blocks and at most one NTFS sparse allocation unit at EOF.
        self.assertLessEqual(allocated_bytes(self.dst), 2 * BLOCK + 65536)
        with self.src.open("rb") as source, self.dst.open("rb") as restored:
            expected = hashlib.file_digest(source, "sha256").digest()
            self.assertEqual(hashlib.file_digest(restored, "sha256").digest(), expected)

        from nop_index import build_index, extract_indexed
        index = self.arc.with_suffix(".nopi")
        indexed = self.dst.with_name("indexed")
        build_index(self.arc, index)
        extract_indexed(self.arc, indexed, index=index, only=".")
        self.assertEqual(indexed.stat().st_size, size)
        self.assertLessEqual(allocated_bytes(indexed), 2 * BLOCK + 65536)
        with indexed.open("rb") as restored:
            self.assertEqual(hashlib.file_digest(restored, "sha256").digest(), expected)

    def test_zero_regions_and_trailing_hole_on_both_output_paths(self):
        zeros = bytes(BLOCK)
        data = zeros + b"a" * BLOCK + zeros + b"z" * BLOCK + zeros * 12 + zeros[:70003]
        self.src.write_bytes(data)
        pack(self.src, self.arc, mode="fast")
        unpack(self.arc, self.dst)
        self.assertEqual(self.dst.read_bytes(), data)
        if os.name == "nt" and self.dst.stat().st_file_attributes & 0x200:
            self.assertLess(allocated_bytes(self.dst), 3 * BLOCK)
        with patch("nop_archive._enable_sparse", return_value=False) as unsupported:
            ordinary = self.root / "ordinary"
            unpack(self.arc, ordinary)
            unsupported.assert_called_once()
            self.assertEqual(ordinary.read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
