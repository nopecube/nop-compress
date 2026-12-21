# SPDX-License-Identifier: GPL-3.0-only
"""Portable external archives. Verify file names and contents before publishing."""
import _compression
import bz2
import io
from contextlib import closing, ExitStack
import gzip
import itertools
from hashlib import sha256
import lzma
import os
from pathlib import Path
import stat
import tarfile
import tempfile
import zipfile
import zlib

import nop_archive as a

from nop_format_ids import WRITE, SUFFIXES, extension, identify

LEVELS = {"fast": 1, "smart": 1, "balanced": 6, "max": 9}
METADATA = 64 << 20
CHUNK = 1 << 20


def _check():
    if check := a._cancel_check.get():
        check()


def _chunks(stream):
    while data := stream.read(CHUNK):
        _check()
        yield data


class _TarInfo(tarfile.TarInfo):
    def _proc_member(self, tf):
        # Bound extension records before tarfile allocates their payload.
        if self.type in (b"x", b"g", b"X", b"L", b"K"):
            tf.nop_extra = getattr(tf, "nop_extra", 0) + self.size
            if not 0 <= self.size <= CHUNK or tf.nop_extra > METADATA:
                raise ValueError("Oversized TAR header")
        elif self.type not in (b"0", b"\0", b"5"):
            raise ValueError("Unsupported TAR entry type")
        return super()._proc_member(tf)

    def _proc_gnusparse_10(self, *args):
        raise ValueError("Sparse TAR entries are unsupported")


def _records(stream, src, fmt, meter, stage, limit):
    if fmt in ("rar", "7z", "tar.zst"):
        import nop_libarchive
        yield from nop_libarchive.read(stream, fmt)
    elif fmt in ("zip", "jar"):
        end = zipfile._EndRecData(stream)
        if not end or end[zipfile._ECD_SIZE] > METADATA or end[zipfile._ECD_ENTRIES_TOTAL] > limit:
            raise ValueError("Missing or oversized ZIP directory")
        with zipfile.ZipFile(stream) as z:
            meter.start(stage, sum(info.file_size for info in z.infolist()))
            for info in z.infolist():
                kind = stat.S_IFMT(info.external_attr >> 16)
                if (kind not in (0, stat.S_IFREG, stat.S_IFDIR) or
                        info.orig_filename != info.filename or info.flag_bits & 1 or
                        info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                    raise ValueError("Unsupported ZIP entry, compression or encryption")
                with z.open(info) as item:
                    yield info.filename, info.is_dir() or kind == stat.S_IFDIR, info.file_size, _chunks(item)
    elif fmt.startswith("tar"):
        with ExitStack() as stack:
            if fmt == "tar.gz":
                stream = stack.enter_context(gzip.GzipFile(fileobj=stream))
            elif fmt == "tar.bz2":
                stream = stack.enter_context(bz2.BZ2File(stream))
            elif fmt == "tar.xz":
                decoder = _compression.DecompressReader(stream, lzma.LZMADecompressor,
                                                       format=lzma.FORMAT_XZ, memlimit=256 << 20)
                stream = stack.enter_context(io.BufferedReader(decoder))
            t = stack.enter_context(tarfile.open(fileobj=stream, mode="r:", tarinfo=_TarInfo))
            for entry in t:
                if not (entry.isdir() or entry.isreg()) or entry.sparse is not None:
                    raise ValueError("Unsupported TAR entry")
                if entry.isdir():
                    yield entry.name, True, entry.size, ()
                else:
                    with t.extractfile(entry) as item:
                        yield entry.name, False, entry.size, _chunks(item)
            # tarfile tolerates bad headers after the first member. Require
            # zero end markers and read through the wrapper checksum as well.
            stream.seek(t.offset)
            tail = stream.read(CHUNK + 1)
            if len(tail) < 1024 or len(tail) > CHUNK or tail.strip(b"\0"):
                raise ValueError("Invalid TAR end or trailing data")
    else:
        raise ValueError("Unknown archive format")


def _parts(name, directory, *, tar_root_sidecar=False):
    if not isinstance(name, str) or len(name) > 32768 or name.startswith("/"):
        raise ValueError("Invalid archive member name")
    if directory and name.endswith("/"):
        name = name[:-1]
    parts = name.split("/")
    if len(parts) > a.MAX_DEPTH + 1:
        raise ValueError("Directory depth limit exceeded")
    while parts and parts[0] == ".":
        parts.pop(0)
    if not parts and not directory:
        raise ValueError("Invalid file name")
    # BSD tar on macOS stores root directory metadata as a literal "._."
    # file. POSIX can restore its exact bytes without applying the metadata.
    if tar_root_sidecar and os.name == "posix" and parts == ["._."] and not directory:
        return parts
    for part in parts:
        a._checked_name(part)
    return parts


def _digest(name, size, data_hash):
    return sha256(name.encode() + b"\0" + str(size).encode() + data_hash).digest()


def _scan(src, fmt, meter, *, root=None, only=None, members=None, on_entry=None,
          max_entries=a.DEFAULT_MAX_ENTRIES, max_bytes=a.DEFAULT_MAX_BYTES, expected=None,
          expected_names=None):
    if max_entries < 1 or max_bytes < 0:
        raise ValueError("Invalid archive limits")
    if members is not None and (only is not None or not isinstance(members, list) or not members):
        raise ValueError("Invalid selection")
    wanted = set(members if members is not None else [only if only is not None else "."])
    parents = set()
    for name in wanted:
        parts = _parts(name, name != "._.", tar_root_sidecar=fmt.startswith("tar"))
        parents.update("/".join(parts[:i]) for i in range(1, len(parts)))
    missing = wanted - {"."}
    # A flat record can imply directories before any explicit header for them.
    seen = {}
    explicit = set()
    total = files = names = 0
    if on_entry:
        on_entry(".", None)
    if root and (only is None or only == "."):
        root.mkdir()
    stage = "extract" if root else "verify"
    with a._open_archive(src) as stream, closing(_records(stream, src, fmt, meter, stage, max_entries)) as records:
        compressed = os.fstat(stream.fileno()).st_size
        meter.start(stage, compressed if fmt.startswith("tar") and fmt != "tar.zst" else 0)
        for name, directory, size, chunks in records:
            _check()
            if size < 0 or (directory and size) or total + size > max_bytes:
                raise ValueError("Archive byte limit exceeded or invalid size")
            parts = _parts(name, directory, tar_root_sidecar=fmt.startswith("tar"))
            full = "/".join(parts)
            if expected_names is not None and (full, directory) not in expected_names:
                raise ValueError("7z filename was changed by the system archive library: "
                                 + ascii(full) + ". Use NOP or ZIP instead.")
            if full in explicit:
                raise ValueError("Duplicate archive member")
            explicit.add(full)
            picked = "." in wanted
            target = None
            for i in range(1, len(parts) + 1):
                label = "/".join(parts[:i])
                folder = i < len(parts) or directory
                picked = picked or label in wanted
                key = a._name_key(label)
                if key in seen:
                    if not folder or seen[key] != (label, True):
                        raise ValueError("Conflicting archive members")
                    continue
                names += len(label.encode())
                if len(seen) >= max_entries or names > METADATA:
                    raise ValueError("Archive entry or name limit exceeded")
                seen[key] = (label, folder)
                missing.discard(label)
                if on_entry:
                    on_entry(label, None if folder else size)
                if root and (picked or (only is None and label in parents)):
                    dest = root / label if not only or only == "." else root.joinpath(*parts[only.count("/")+1:i])
                    if folder:
                        dest.mkdir()
                    else:
                        target = dest
                if folder and expected is not None:
                    expected.remove(_digest(label, None, b""))
            count = 0
            h = sha256() if expected is not None and not directory else None
            with ExitStack() as stack:
                out = stack.enter_context(target.open("xb")) if target else None
                for data in chunks:
                    _check()
                    count += len(data)
                    if count > size:
                        raise ValueError("Archive member size mismatch")
                    if h is not None:
                        h.update(data)
                    if out:
                        a._write_exact(out, data)
                    meter.advance(len(data) if fmt in ("zip", "jar") else max(0, stream.tell()-meter.work))
            if count != size:
                raise ValueError("Truncated archive member")
            if h is not None:
                expected.remove(_digest(full, size, h.digest()))
            if not directory:
                files += 1
                total += count
    if missing or expected:
        raise ValueError("Archive member missing")
    return dict(entries=len(seen)+1, files=files, source_bytes=total, archive_bytes=compressed)


_ERRORS = (zipfile.BadZipFile, tarfile.TarError, lzma.LZMAError, zlib.error, EOFError,
           RuntimeError, KeyError, OverflowError)


def read(src, fmt, *, dst=None, progress=None, **options):
    meter = a._Meter(progress or (lambda _: None))
    try:
        if dst is None:
            result = _scan(src, fmt, meter, **options)
        else:
            dst = a._destination(dst)
            with tempfile.TemporaryDirectory(prefix=".nop-", dir=dst.parent) as tmp:
                path = Path(tmp) / "result"
                result = _scan(src, fmt, meter, root=path, **options)
                meter.start("finish")
                a._publish(path, dst)
    except _ERRORS as exc:
        raise ValueError("Invalid or unsupported archive") from exc
    meter.start("done")
    return result


class _Source:
    def __init__(self, stream, meter):
        self.stream = stream
        self.meter = meter
        self.digest = sha256()
        self.size = 0

    def read(self, n):
        _check()
        data = self.stream.read(n)
        self.size += len(data)
        self.digest.update(data)
        self.meter.advance(len(data))
        return data

    def __iter__(self):
        return _chunks(self)


def _inputs(root, meter, expected, names=None, priority=(), *, jar=False):
    parts = []
    def labeled_entries():
        for header, path, st in a._tree_entries(root, priority=priority):
            if header == b"E":
                if parts:
                    parts.pop()
                continue
            depth = len(parts)
            label = "/".join([*parts, path.name])
            folder = header[:1] == b"D"
            yield label, depth, folder, path, st
            if folder:
                parts.append(path.name)

    entries = iter(labeled_entries())
    first = next(entries, None)
    if jar and first and first[0].upper() == "META-INF" and first[1] == 0 and first[2]:
        # Hold only the META-INF tree metadata. Emit the manifest before the
        # directory record so JarInputStream sees it, then put signature
        # metadata before the entries whose digests it covers. File data is
        # still read and written one chunk at a time below.
        meta = [first]
        pending = None
        for item in entries:
            if item[1] == 0:
                pending = item
                break
            meta.append(item)

        def rank(item):
            name, _, folder, _, _ = item
            upper = name.upper()
            if upper == "META-INF/MANIFEST.MF":
                return 0
            if upper == "META-INF" and folder:
                return 1
            parent, _, leaf = upper.rpartition("/")
            if parent == "META-INF" and leaf.endswith(".SF"):
                return 2
            if parent == "META-INF" and (leaf.endswith((".RSA", ".DSA", ".EC")) or
                                           leaf.startswith("SIG-")):
                return 3
            return 4

        if any(item[0].upper() == "META-INF/MANIFEST.MF" for item in meta):
            meta.sort(key=rank)
        entries = itertools.chain(meta, (pending,) if pending is not None else (), entries)
    elif first is not None:
        entries = itertools.chain((first,), entries)

    for label, _, folder, path, st in entries:
        if names is not None:
            names.add((label, folder))
        if folder:
            expected.add(_digest(label, None, b""))
            yield label, True, 0, ()
        else:
            with a._open_archive(path) as stream:
                if a._source_id(st) != a._source_id(os.fstat(stream.fileno())):
                    raise ValueError("Source changed")
                reader = _Source(stream, meter)
                yield label, False, st.st_size, reader
                if reader.size != st.st_size:
                    raise ValueError("Source size changed")
                expected.add(_digest(label, st.st_size, reader.digest.digest()))


def _write(path, entries, fmt, mode):
    level = LEVELS[mode]
    if fmt == "rar":
        from nop_rar import write_rar
        write_rar(path, entries, mode)
    elif fmt == "7z":
        import nop_libarchive
        nop_libarchive.write7(path, entries, mode)
    elif fmt in ("zip", "jar"):
        with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED, compresslevel=level) as z:
            for name, folder, size, reader in entries:
                if fmt == "jar":
                    info = zipfile.ZipInfo(name + "/" if folder else name)
                    info.create_system = 0  # MS-DOS / FAT attributes
                    info.external_attr = 0x10 if folder else 0x20
                    info.compress_type = zipfile.ZIP_STORED if folder else zipfile.ZIP_DEFLATED
                    info._compresslevel = level
                    if folder:
                        z.writestr(info, b"")
                    else:
                        with z.open(info, "w", force_zip64=size >= 1 << 30) as item:
                            for data in reader:
                                item.write(data)
                elif folder:
                    z.mkdir(name)
                else:
                    with z.open(name, "w", force_zip64=size >= 1 << 30) as item:
                        for data in reader:
                            item.write(data)
    else:
        wrapper = fmt.partition(".")[2]
        kw = {"preset" if wrapper == "xz" else "compresslevel": level} if wrapper else {}
        with tarfile.open(path, "x:" + wrapper, copybufsize=CHUNK, **kw) as t:
            for name, folder, size, reader in entries:
                item = tarfile.TarInfo(name)
                if folder:
                    item.type, item.mode = tarfile.DIRTYPE, 0o755
                item.size = size
                t.addfile(item, None if folder else reader)


def pack(sources, dst, fmt, mode="balanced", *, progress=None):
    """Verify all names, types and content hashes from disk before publishing."""
    if fmt not in WRITE[1:] or mode not in LEVELS:
        raise ValueError("Unsupported output format or mode")
    dst = a._destination(dst)
    selection = a._Selection(sources, dst)
    root = selection
    initial = None
    if len(selection.paths) == 1 and selection.paths[0].is_dir():
        root = selection.paths[0]
        initial = root.lstat()
        a._kind(initial)
    meter = a._Meter(progress or (lambda _: None))
    total = 0

    def count(header, path, st):
        nonlocal total
        if header[:1] == b"F":
            total += st.st_size

    signature = a._tree_signature(root, initial, visit=count)
    expected = set()
    names = set() if fmt == "7z" else None
    try:
        with tempfile.TemporaryDirectory(prefix=".nop-", dir=dst.parent) as tmp:
            path = Path(tmp) / ("result." + fmt)
            meter.start("compress", total)
            priority = ("META-INF",) if fmt == "jar" else ()
            with closing(_inputs(root, meter, expected, names, priority, jar=fmt == "jar")) as entries:
                _write(path, entries, fmt, mode)
            with path.open("r+b") as stream:
                a._sync(stream)
            stats = _scan(path, fmt, meter, expected=expected, max_bytes=total,
                          max_entries=max(1, len(expected)), expected_names=names)
            if a._tree_signature(root, root.lstat() if initial else None) != signature:
                raise ValueError("Source changed during compression")
            meter.start("finish")
            a._publish(path, dst)
    except _ERRORS as exc:
        raise ValueError("Archive write or content check failed") from exc
    meter.raw, meter.stored = total, stats["archive_bytes"]
    meter.start("done")
    return stats
