# SPDX-License-Identifier: GPL-3.0-only
"""Small-file batches preserve the existing archive, safety checks and cancellation."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import nop_archive as archive


class TinyBatches(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.src = self.base / "input"
        self.src.mkdir()

    def items(self, count):
        result = []
        for i in range(count):
            p = self.src / f"row-{i:04}.csv"
            p.write_bytes(b"" if i == 0 else b"z" * 4096 if i == 1 else f"a,{i}\n".encode())
            result.append((p.name.encode(), p, p.lstat()))
        return result

    def test_split_batches_preserve_archive_bytes(self):
        self.items(131)
        serial, parallel = self.base / "serial.nop", self.base / "parallel.nop"
        with patch.object(archive, "_native_tiny", None):
            archive.pack(self.src, serial, workers=1)
        archive.pack(self.src, parallel, workers=3, verify_output=True)
        self.assertEqual(parallel.read_bytes(), serial.read_bytes())

    def test_cancel_before_committing_the_first_batch(self):
        items = self.items(128)
        stream = BytesIO()
        with ThreadPoolExecutor(max_workers=2) as pool:
            writer = archive._Writer(stream, "balanced", pool, 3)
            writer.small = items
            def cancelled():
                raise RuntimeError("stop batch")
            token = archive._cancel_check.set(cancelled)
            try:
                with self.assertRaisesRegex(RuntimeError, "stop batch"):
                    writer.finish_small()
            finally:
                archive._cancel_check.reset(token)
        self.assertEqual(stream.getvalue(), b"")

    @unittest.skipUnless(os.name == "posix" and archive._native_tiny_batch, "native POSIX batch")
    def test_replaced_last_file_is_rejected(self):
        items = self.items(64)
        path = items[-1][1]
        replacement = self.base / "replacement"
        replacement.write_bytes(path.read_bytes())
        replacement.replace(path)
        with self.assertRaises(ValueError):
            archive._read_tiny_group(items)

    @unittest.skipUnless(os.name == "posix" and archive._native_tiny_batch, "native POSIX batch")
    def test_batch_bounds_and_unrepresentable_timestamps(self):
        read = archive._native_tiny_batch
        name, path, info = self.items(1)[0]
        raw, identity = os.fsencode(path), archive._source_id(info)
        self.assertEqual(read(((name, raw, identity),)), [(name, b"")])
        self.assertIsNone(read(((name, raw, (*identity[:-1], 1 << 63)),)))
        for batch in [((name, raw, identity),) * 65,
                      ((name, raw + b"\0suffix", identity),),
                      ((name, raw, (*identity[:2], 4097, *identity[3:])),)]:
            with self.assertRaises(ValueError):
                read(batch)


if __name__ == "__main__":
    unittest.main()
