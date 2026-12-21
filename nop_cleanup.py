# SPDX-License-Identifier: GPL-3.0-only
"""Opt-in recycling. Recompare the published archive and the complete live input."""
import hashlib
import os

import nop_archive as a
import nop_trash


def _check():
    if checkpoint := a._cancel_check.get():
        checkpoint()


def _stamp(root):
    info = root.lstat()
    if a._kind(info) == b"F":
        return a._source_id(info)

    def visit(entry, path, child):
        if info.st_dev != child.st_dev or (entry[:1] == b"D" and path.is_mount()):
            raise ValueError("Cannot recycle a tree spanning mount points")
    return a._tree_signature(root, info, visit=visit)


class _Snapshot:
    def __init__(self):
        self.digest = hashlib.sha256()
        self.entries = 1

    def metadata(self, data):
        self.digest.update(data)

    def file(self, path, info):
        self.metadata(a.FILE_SIZE.pack(info.st_size))
        with path.open("rb") as stream:
            if a._source_id(os.fstat(stream.fileno())) != a._source_id(info):
                raise ValueError("Input changed")
            for pos in range(0, info.st_size, a.BLOCK):
                _check()
                self.digest.update(a._read(stream, min(a.BLOCK, info.st_size - pos)))
            if stream.read(1) or a._source_id(os.fstat(stream.fileno())) != a._source_id(info):
                raise ValueError("Input changed")


def recycle_verified(roots, src, initial, kind, signature, dst, checksum, password, size, count):
    with a._open_archive(dst) as published:
        identity = a._source_id(os.fstat(published.fileno()))
        a.verify(dst, max_bytes=size, max_entries=count, expected_sha256=checksum, password=password)
        nop_trash.preflight(roots)
        before = [_stamp(p) for p in roots]
        snapshot = _Snapshot()
        snapshot.metadata(a.MAGIC + kind)
        if kind == b"F":
            snapshot.file(src, initial)
        elif a._tree_signature(src, src.lstat() if initial is not None else None, snapshot) != signature:
            raise ValueError("Directory changed")
        if snapshot.digest.hexdigest() != checksum:
            raise ValueError("Content changed")
        for path, stamp in zip(roots, before):
            if _stamp(path) != stamp or a._source_id(dst.lstat()) != identity:
                raise ValueError("Input or archive changed")
            _check()
            nop_trash.trash(path)
