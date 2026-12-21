# SPDX-License-Identifier: GPL-3.0-only
"""Verified media backups with whole-file and optional JPEG scan deduplication."""

import hashlib
import io
import os
from pathlib import Path
import re
import shutil
import tempfile

from nop_archive import (
    BLOCK, DEFAULT_MAX_BYTES, DEFAULT_MAX_ENTRIES, FILE_SIZE, MAGIC, MAX_DEPTH,
    _Reader, _Writer, _available_entry_name, _cancel_check, _checked_name, _destination, _kind,
    _name_key, _open_archive, _publish, _read, _source_id, _sync, _tree_signature,
)


_HEADER = b"NOP-MEDIA\t1\n"
_PHOTO_HEADER = b"NOP-MEDIA\t2\n"
_MANIFEST = "manifest.tsv"
_MANIFEST_LIMIT = 64 << 20
_LINE_LIMIT = (MAX_DEPTH + 1) * 256 + 96
_PHOTO_LIMIT = 16 << 20
_MIN_SCAN = 8192
_MAX_PHOTOS = 256


def _scan_offset(data):
    """Find the first JPEG scan without mistaking EXIF thumbnails for markers."""
    if not data.startswith(b"\xff\xd8"):
        return None
    pos = 2
    frame = False
    while pos + 4 <= len(data) and data[pos] == 0xff:
        marker = data[pos + 1]
        if marker == 0xff:  # Fill bytes belong to the original header.
            pos += 1
            continue
        size = int.from_bytes(data[pos + 2:pos + 4], "big")
        if size < 2 or pos + 2 + size > len(data):
            break
        if marker == 0xda:
            return pos if frame else None
        if marker in (0xc0, 0xc1, 0xc2):  # Sequential or progressive DCT.
            frame = True
        elif marker not in (0xc4, 0xdb, 0xdd, 0xfe) and not 0xe0 <= marker <= 0xef:
            break
        pos += 2 + size
    return None


def _digest_file(path, info, scans=None):
    with path.open("rb") as source:
        opened = os.fstat(source.fileno())
        if _kind(opened) != b"F" or _source_id(opened) != _source_id(info):
            raise ValueError(f"Media source changed: {path}")
        # Stop at the observed length even if a camera keeps appending frames.
        digest = hashlib.sha256()
        scan = None
        for pos in range(0, info.st_size, BLOCK):
            data = _read(source, min(BLOCK, info.st_size - pos))
            digest.update(data)
            if pos == 0 and scans is not None and _MIN_SCAN < info.st_size < _PHOTO_LIMIT:
                offset = _scan_offset(data)
                if offset is not None and info.st_size - offset >= _MIN_SCAN:
                    scan = hashlib.sha256(memoryview(data)[offset:])
            elif scan is not None:
                scan.update(data)
        if source.read(1) or _source_id(os.fstat(source.fileno())) != _source_id(info):
            raise ValueError(f"Media source changed: {path}")
        key = digest.hexdigest()
        if scan is not None:
            group = scans.setdefault((scan.digest(), info.st_size - offset), {})
            group[key] = offset
        return key


def _snapshot(root, copies=None, scans=None):
    initial = root.lstat()
    if _kind(initial) != b"D":
        raise ValueError("Choose a local folder for media backup")
    manifest = bytearray(_HEADER)
    originals = {}
    total = count = 0

    def visit(entry, path, info):
        nonlocal total, count
        relative = path.relative_to(root).as_posix()
        count += 1
        if entry.startswith(b"D"):
            row = f"D\t{relative}\n"
        else:
            digest = _digest_file(path, info, scans)
            row = f"F\t{relative}\t{info.st_size}\t{digest}\n"
            total += info.st_size
            key = "u-" + digest
            if key not in originals:
                originals[key] = (path, info)
            elif copies is not None and info.st_size:
                copies[path] = digest
        manifest.extend(row.encode("utf-8"))
        if len(manifest) > _MANIFEST_LIMIT:
            raise ValueError("Media manifest exceeds 64 MiB")

    signature = _tree_signature(root, initial, visit=visit)
    return signature, bytes(manifest), originals, total, count + 1


def _check_tree(root, signature, copies=None):
    def check_copy(entry, path, info):
        if path in copies and (not entry.startswith(b"F") or
                               _digest_file(path, info) != copies[path]):
            raise ValueError(f"Media copy changed during backup: {path}")

    current = root.lstat()
    if (_kind(current) != b"D" or
            _tree_signature(root, current, visit=check_copy if copies else None) != signature):
        raise ValueError("Source folder changed during media backup")


def _photo_groups(scans):
    for (_, tail_size), candidates in scans.items():
        if len(candidates) < 2:
            continue
        limit = min(BLOCK, _PHOTO_LIMIT - tail_size)
        group = []
        total = 0
        for digest, offset in sorted(candidates.items()):
            if total + offset > limit or len(group) == _MAX_PHOTOS:
                if len(group) > 1:
                    yield group
                group = []
                total = 0
            group.append((digest, offset))
            total += offset
        if len(group) > 1:
            yield group


def _group_manifest(manifest, scans):
    extra = bytearray()
    groups = {}
    for group in _photo_groups(scans):
        fields = [f"{digest}:{offset}" for digest, offset in group]
        line = ("J\t" + "\t".join(fields) + "\n").encode("ascii")
        if len(manifest) + len(extra) + len(line) > _MANIFEST_LIMIT:
            break
        groups["p-" + group[0][0]] = group
        extra.extend(line)
    if groups:
        manifest = _PHOTO_HEADER + manifest[len(_HEADER):] + extra
    return manifest, groups


def _parse_photos(fields, objects):
    if not 2 <= len(fields) <= _MAX_PHOTOS:
        raise ValueError("Invalid photo group size")
    group = []
    total = 0
    tail_size = None
    previous = ""
    for field in fields:
        digest, _, decimal = field.partition(":")
        if digest <= previous or not re.fullmatch(r"[1-9][0-9]{0,6}", decimal):
            raise ValueError("Invalid photo group header")
        member = objects.pop("u-" + digest, None)
        if member is None:
            raise ValueError("Missing or repeated photo group member")
        size, names = member
        previous = digest
        offset = int(decimal)
        if tail_size is None:
            tail_size = size - offset
        total += offset
        if (total > BLOCK or tail_size < _MIN_SCAN or size - offset != tail_size
                or total + tail_size > _PHOTO_LIMIT):
            raise ValueError("Invalid photo group dimensions")
        group.append((digest, offset, names))
    return total, tail_size, group


def _parse_manifest(data, max_bytes, max_entries, listing=None):
    rows = io.BytesIO(data)
    header = rows.read(len(_HEADER))
    if header not in (_HEADER, _PHOTO_HEADER):
        raise ValueError("Unknown media backup version")
    directories = {"": None}  # Insertion order puts parents before descendants.
    if listing is not None:
        listing.append((".", None))
    seen = set()
    objects = {}
    groups = {}
    files = total = 0
    while line := rows.readline(_LINE_LIMIT):
        if check := _cancel_check.get():
            check()
        if not line.endswith(b"\n"):
            raise ValueError("Invalid media manifest row")
        if line.startswith(b"J\t") and header == _PHOTO_HEADER:
            break
        fields = line[:-1].decode("utf-8").split("\t")
        folder = fields[0] == "D" and len(fields) == 2
        if not folder and (fields[0] != "F" or len(fields) != 4):
            raise ValueError("Invalid media entry")
        name = fields[1]
        parent, _, leaf = name.rpartition("/")
        _checked_name(leaf)
        key = _name_key(name)
        if (name.startswith("/") or parent not in directories or key in seen or
                name.count("/") + int(folder) > MAX_DEPTH):
            raise ValueError(f"Invalid media path: {name!r}")
        seen.add(key)
        if len(seen) >= max_entries:
            raise ValueError("Media backup exceeds the selected entry limit")
        if folder:
            directories[name] = None
            if listing is not None:
                listing.append((name, None))
            continue
        _, _, decimal, digest = fields
        if (not re.fullmatch(r"0|[1-9][0-9]{0,19}", decimal) or
                not re.fullmatch(r"[a-f0-9]{64}", digest)):
            raise ValueError("Invalid media size or digest")
        size = int(decimal)
        total += size
        if size >= 1 << 64 or total > max_bytes:
            raise ValueError("Media backup exceeds the selected output byte limit")
        expected, names = objects.setdefault("u-" + digest, (size, []))
        if expected != size:
            raise ValueError("Conflicting sizes for the same media object")
        names.append(name)
        if listing is not None:
            listing.append((name, size))
        files += 1
    summary = {
        "files": files, "bytes": total, "duplicates": files - len(objects),
        "duplicate_bytes": total - sum(size for size, _ in objects.values()),
        "groups": [names for _, names in objects.values() if len(names) > 1],
    }
    if header == _PHOTO_HEADER:
        if not line:
            raise ValueError("Missing photo groups")
        while line:
            if not line.startswith(b"J\t") or not line.endswith(b"\n"):
                raise ValueError("Invalid photo group row")
            fields = line[2:-1].decode("ascii").split("\t")
            prefixes, tail, group = _parse_photos(fields, objects)
            groups["p-" + group[0][0]] = (prefixes + tail, prefixes, group)
            line = rows.readline(_LINE_LIMIT)
        summary["photo_groups"] = len(groups)
        summary["photo_bytes"] = sum((size - prefixes) * (len(group) - 1)
                                     for size, prefixes, group in groups.values())
    return directories, objects, groups, summary


def scan_media(src):
    """Hash every regular file, including sidecars, without changing the input."""
    root = Path(src).absolute()
    signature, data, _, total, count = _snapshot(root)
    _, _, _, summary = _parse_manifest(data, total, count)
    _check_tree(root, signature)
    return summary


class _MediaReader(_Reader):
    def __init__(self, stream, max_bytes, max_entries, *, stage=None, manifest=None,
                 selected=None, listing=None, expected_sha256=None):
        if max_bytes < 0 or max_entries < 1:
            raise ValueError("Invalid media extraction limits")
        super().__init__(stream, max_bytes + _MANIFEST_LIMIT, max_entries + 1,
                         on_entry=self.entry, on_block=self.block)
        self.limits = (max_bytes, max_entries)
        self.manifest = manifest
        self.stage = stage
        self.selected = selected
        self.listing = listing
        self.expected_sha256 = expected_sha256
        self.summary = None
        self.objects = {}
        self.photos = {}

    def entry(self, name, size):
        if name == "." and size is None:
            return
        if self.summary is None:
            if name != _MANIFEST or size is None or size > _MANIFEST_LIMIT:
                raise ValueError("Expected a media backup manifest")
        else:
            obj = self.objects.get(name) or self.photos.get(name)
            if obj is None or size != obj[0]:
                raise ValueError("Unexpected media object or incorrect size")

    def block(self, kind, payload, data):
        self.consume(data)

    def photo_group(self, name):
        data = bytearray()
        self.consume = data.extend
        super().file(None, name)
        _, prefixes, group = self.photos.pop(name)
        tail = memoryview(data)[prefixes:]
        start = 0
        for expected, length, names in group:
            header = memoryview(data)[start:start + length]
            start += length
            digest = hashlib.sha256(header)
            digest.update(tail)
            if digest.hexdigest() != expected:
                raise ValueError("Reconstructed photo SHA-256 mismatch")
            if self.stage is None:
                continue
            if self.selected is not None:
                if self.selected not in names:
                    continue
                names = [""]
                self.summary = {"files": 1, "bytes": length + len(tail)}
            for relative in names:
                if check := _cancel_check.get():
                    check()
                target = self.stage / "result" / relative
                with _available_entry_name(target), target.open("xb") as output:
                    output.write(header)
                    output.write(tail)

    def file(self, path, name):
        if self.summary is None:
            data = bytearray()
            self.consume = data.extend
            super().file(None, name)
            if self.manifest is not None and data != self.manifest:
                raise ValueError("Decoded manifest differs from source")
            dirs, self.objects, self.photos, self.summary = _parse_manifest(data, *self.limits, self.listing)
            if self.stage is not None and self.selected is None:
                for relative in dirs:
                    if check := _cancel_check.get():
                        check()
                    target = self.stage / "result" / relative
                    with _available_entry_name(target):
                        target.mkdir()
            return

        if name in self.photos:
            self.photo_group(name)
            return

        digest = hashlib.sha256()
        self.consume = digest.update
        blob = None
        if self.stage is not None and name in self.objects:
            if self.selected is None or self.selected in self.objects[name][1]:
                blob = self.stage / "object"
        super().file(blob, name)
        if name != "u-" + digest.hexdigest():
            raise ValueError("Media object SHA-256 mismatch")
        size, names = self.objects.pop(name)
        if blob is not None and self.selected is not None:
            blob.rename(self.stage / "result")
            self.summary = {"files": 1, "bytes": size}
        elif blob is not None:
            for index, relative in enumerate(names):
                if check := _cancel_check.get():
                    check()
                target = self.stage / "result" / relative
                with _available_entry_name(target):
                    if index + 1 == len(names):
                        blob.rename(target)
                    else:
                        # Separate files so editing one copy cannot change its siblings.
                        with blob.open("rb") as source, target.open("xb") as output:
                            if _cancel_check.get() is None:
                                shutil.copyfileobj(source, output, BLOCK)
                            else:
                                for offset in range(0, size, BLOCK):
                                    output.write(_read(source, min(BLOCK, size - offset)))

    def read(self):
        try:
            self.archive(None, expected_sha256=self.expected_sha256)
        finally:
            self.on_entry = self.on_block = None
        if self.summary is None or self.objects or self.photos:
            raise ValueError("Incomplete media backup")
        if self.selected is not None and not (self.stage / "result").is_file():
            raise ValueError(f"No file with this exact path in media backup: {self.selected}")
        return self.summary


def _write_object(writer, name, data):
    writer.metadata(b"F" + bytes([len(name)]) + name.encode("ascii"))
    writer.metadata(FILE_SIZE.pack(len(data)))
    view = memoryview(data)
    for start in range(0, len(view), BLOCK):
        writer.blocks([bytes(view[start:start + BLOCK])])


def _write_photos(writer, name, group, originals, copies):
    data = bytearray()
    for digest, length in group:
        path, info = originals.pop("u-" + digest)
        with _open_archive(path) as stream:
            if _source_id(os.fstat(stream.fileno())) != _source_id(info):
                raise ValueError(f"Photo changed before backup: {path}")
            data.extend(_read(stream, length))
            if digest == group[-1][0]:
                remaining = info.st_size - length
                while remaining:
                    count = min(remaining, BLOCK)
                    data.extend(_read(stream, count))
                    remaining -= count
            elif copies is not None:
                copies[path] = digest  # Recheck omitted tails on Windows.
    _write_object(writer, name, data)


def backup_media(src, dst, *, photos=False):
    """Publish only after decoding and checking every object against the scan."""
    root = Path(src).absolute()
    dst = _destination(dst)
    if dst.resolve().is_relative_to(root.resolve()):
        raise ValueError("Choose a backup destination outside the source folder")
    # POSIX source identities include metadata change time. On Windows a
    # same-size edit can preserve mtime, so rehash copies omitted by the writer.
    copies = {} if os.name == "nt" else None
    scans = {} if photos else None
    signature, manifest, originals, total, count = _snapshot(root, copies, scans)
    groups = {}
    if photos:
        manifest, groups = _group_manifest(manifest, scans)
        del scans
    with tempfile.TemporaryDirectory(prefix=".nop-", dir=dst.parent) as stage:
        staged = Path(stage) / "archive"
        with staged.open("xb") as stream:
            writer = _Writer(stream, "fast", None, 1)
            writer.metadata(MAGIC + b"D")
            _write_object(writer, _MANIFEST, manifest)
            for name, group in sorted(groups.items()):
                _write_photos(writer, name, group, originals, copies)
            for name, (path, info) in sorted(originals.items()):
                writer.metadata(b"F" + bytes([len(name)]) + name.encode("ascii"))
                writer.file(path, info)
            writer.metadata(b"E")
            stream.write(writer.digest.digest())
            logical_sha256 = writer.digest.hexdigest()
            _sync(stream)
        del writer, originals, groups  # Release the block history before decoding.
        with _open_archive(staged) as stream:
            summary = _MediaReader(stream, total, count, manifest=manifest,
                                   expected_sha256=logical_sha256).read()
            summary["archive_bytes"] = stream.tell()
            summary["sha256"] = logical_sha256
            if photos:
                summary.setdefault("photo_groups", 0)
                summary.setdefault("photo_bytes", 0)
            _check_tree(root, signature, copies)
        _publish(staged, dst)
    return summary


def list_media(src, *, max_bytes=DEFAULT_MAX_BYTES, max_entries=DEFAULT_MAX_ENTRIES, on_entry=None,
               expected_sha256=None):
    """Verify the entire backup, then visit (original relative path, size or None)."""
    listing = [] if on_entry is not None else None
    with _open_archive(src) as stream:
        summary = _MediaReader(stream, max_bytes, max_entries, listing=listing,
                               expected_sha256=expected_sha256).read()
    if listing is not None:
        for name, size in listing:
            on_entry(name, size)
    return summary


def restore_media(src, dst, *, max_bytes=DEFAULT_MAX_BYTES, max_entries=DEFAULT_MAX_ENTRIES,
                  only=None, expected_sha256=None):
    """Restore each original path after verifying both object and archive digests."""
    if only is not None:
        only = os.fspath(only).replace("\\", "/")
        for component in only.split("/"):
            _checked_name(component)
    src = Path(src).absolute()
    dst = _destination(dst)
    with tempfile.TemporaryDirectory(prefix=".nop-", dir=dst.parent) as stage:
        with _open_archive(src) as stream:
            summary = _MediaReader(stream, max_bytes, max_entries, stage=Path(stage),
                                   selected=only, expected_sha256=expected_sha256).read()
        _publish(Path(stage) / "result", dst)
    return {"files": summary["files"], "bytes": summary["bytes"]}
