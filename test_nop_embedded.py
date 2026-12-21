# SPDX-License-Identifier: GPL-3.0-only
import base64
from pathlib import Path
import random
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch

from nop_archive import BLOCK, _cancel_check, pack, unpack, verify
from nop_index import build_index, extract_indexed
from nop_codec import EMBEDDED, decode_block
from nop_projection import expand_embedded, fold_embedded


class EmbeddedTests(unittest.TestCase):
    def test_parallel_trials_keep_order_and_worker_limit(self):
        # Every block reaches the same barrier. This detects both missing
        # overlap and a worker waiting on a task in its own exhausted pool.
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "in"
            src.write_bytes(b"A" * BLOCK + b"B" * BLOCK + b"C" * 2048)
            expected = None
            for workers in (1, 2, 3):
                arc = Path(d) / str(workers)
                barrier = threading.Barrier(workers)

                def trial(block, mode, budget):
                    if block[0] - 65 < workers:
                        barrier.wait(timeout=5)
                    return None

                with patch("nop_archive.encode_embedded", trial):
                    pack(src, arc, "max", workers=workers, embedded=True, verify_output=True)
                if expected is None:
                    expected = arc.read_bytes()
                self.assertEqual(expected, arc.read_bytes())

    def test_worker_failure_and_cancel_leave_no_output(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "in"
            src.write_bytes(b"A" * BLOCK + b"B" * BLOCK)
            caller = threading.current_thread()
            cancelled = threading.Event()

            def fail(*args):
                if threading.current_thread() is not caller:
                    raise RuntimeError("worker failed")

            def check():
                if cancelled.is_set():
                    raise InterruptedError("cancelled")

            arc = Path(d) / "out.nop"
            token = _cancel_check.set(check)
            try:
                for operation, error in ((fail, RuntimeError),
                                         (lambda *args: cancelled.set(), InterruptedError)):
                    with patch("nop_archive.encode_embedded", operation), self.assertRaises(error):
                        pack(src, arc, "max", workers=2, embedded=True)
                    self.assertEqual(list(Path(d).iterdir()), [src])
            finally:
                _cancel_check.reset(token)

    def test_quartets_gaps_and_limit_preserve_exact_text(self):
        rng = random.Random(41)
        texts = [base64.b64encode(rng.randbytes(n)) for n in range(97, 370)]
        # Noncanonical pad bits and partial quartets must survive verbatim.
        texts[:0] = [b"A" * 129 + b"B==", b"D" * 131, b"A" * 130 + b"B="]
        data = b"base64," + b"\r\n".join(texts) + b'"'
        body = fold_embedded(data)
        self.assertEqual(struct.unpack_from("<H", body)[0], 256)
        self.assertEqual(expand_embedded(body, len(data)), data)
        self.assertIsNone(fold_embedded(b"plain text " * 100))

    def test_references_and_index_across_block_boundary(self):
        rng = random.Random(63)
        # These adjacent duplicate halves become identical only after decoding.
        resource = rng.randbytes(280003)
        data = b"data:media;base64," + base64.b64encode(resource * 4)
        self.assertGreater(len(data), BLOCK)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            tree = root / "project"
            tree.mkdir()
            for name in ("a", "b"):
                (tree / name).write_bytes(data)
            arc, idx = root / "a.nop", root / "a.nopi"
            pack(tree, arc, mode="max", workers=3, embedded=True, verify_output=True)
            for workers in (1, 2):
                other = root / ("workers-%d.nop" % workers)
                pack(tree, other, mode="max", workers=workers, embedded=True)
                self.assertEqual(other.read_bytes(), arc.read_bytes())
            stats = verify(arc, stats=True)
            self.assertIn(EMBEDDED, stats["blocks"])
            self.assertIn(255, stats["blocks"])
            build_index(arc, idx)
            extract_indexed(arc, root / "indexed", index=idx, only="b")
            unpack(arc, root / "standard", only="b")
            self.assertEqual((root / "indexed").read_bytes(), data)
            self.assertEqual((root / "standard").read_bytes(), data)

    def test_rejects_invalid_or_recursive_encodings(self):
        body = fold_embedded(b"x" * 128)
        valid = struct.pack("<BI", 0, len(body)) + body
        self.assertEqual(decode_block(EMBEDDED, valid, 128), b"x" * 128)
        for payload in (b"", bytes([EMBEDDED]) + valid[1:], valid[:-1], valid + b"!",
                        valid[:5] + b"\0\0" + body[2:],
                        valid[:7] + b"\xff" * 8 + body[10:]):
            with self.subTest(payload=payload[:15]), self.assertRaises(ValueError):
                decode_block(EMBEDDED, payload, 128)
