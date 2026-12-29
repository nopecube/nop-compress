# SPDX-License-Identifier: GPL-3.0-only
"""Streaming NOP v1 file and directory container."""

import contextlib
import hashlib
from functools import partial
import hmac
import math
from time import monotonic
import os
import stat
import struct
import sys
import tempfile
import unicodedata
from collections import deque
from contextvars import ContextVar
from itertools import islice
from pathlib import Path
from threading import Lock

from nop_codec import EMBEDDED, _RANK, decode_block, encode_block, encode_embedded
from nop_delta import BlockHistory
import nop_whole


MAGIC = b"NOP\x1a\x01"
BLOCK = 1 << 20
_ZERO_BLOCK = bytes(BLOCK)
BLOCK_HEADER = struct.Struct("<BI")
FILE_SIZE = struct.Struct("<Q")
# V1 directory extension, independent of the rolling block history.
SOLID = 12                  # Statistics only, never a block method.
XOR_FILE = nop_whole.XOR
SOLID_HEADER = struct.Struct("<BHII")
SOLID_ROW = struct.Struct("<BH")
SOLID_FILE = 4096
SOLID_COUNT = 4096
SOLID_BYTES = 1 << 20
MAX_DEPTH = 128
DEFAULT_MAX_BYTES = 64 << 30
DEFAULT_MAX_ENTRIES = 1_000_000
# Optional per-operation checkpoint. A desktop cancellation cannot affect
# unrelated CLI/library work running in another context.
_cancel_check = ContextVar("nop_cancel_check", default=None)
_DEVICES = {"AUX", "PRN", "CON", "NUL", "CONIN$", "CONOUT$"} | {
    prefix + digit for prefix in ("COM", "LPT") for digit in "0123456789¹²³"
}


def _read(stream, size):
    if check := _cancel_check.get():
        check()
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("Truncated NOP archive or input")
    return data


def _checked_name(name):
    if (not name or name.endswith((" ", ".")) or
            any(ord(ch) < 32 or ch in '<>:"/\\|?*' for ch in name) or
            name.split(".")[0].rstrip(" ").upper() in _DEVICES):
        raise ValueError(f"Unsupported archive entry name: {name!r}")
    encoded = name.encode("utf-8")
    if len(encoded) > 255:
        raise ValueError(f"Entry name exceeds 255 UTF-8 bytes: {name!r}")
    return encoded


def _name_key(name):
    return unicodedata.normalize("NFC", name.casefold())


class SourcePathError(ValueError):
    """A source item was rejected before following or opening its target."""

    def __init__(self, message, path=None, *, reason):
        self.source_path = str(Path(path).absolute()) if path is not None else None
        self.reason = reason
        super().__init__(message + (f": {self.source_path}" if self.source_path else ""))


def _kind(st, path=None):
    if getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_OFFLINE", 0x1000):
        raise SourcePathError("Offline items cannot be archived", path, reason="offline")
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise SourcePathError("Links and reparse points cannot be archived", path, reason="link")
    if stat.S_ISREG(st.st_mode):
        return b"F"
    if stat.S_ISDIR(st.st_mode):
        return b"D"
    raise ValueError("Only regular files and directories can be archived")


class _DirectoryLinks:
    """Pin Windows source paths and materialize only in-root directory links."""

    def __init__(self, roots):
        import ctypes
        from ctypes import wintypes

        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                        wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        self.api.CreateFileW.restype = wintypes.HANDLE
        self.api.CloseHandle.argtypes = (wintypes.HANDLE,)
        self.api.CloseHandle.restype = wintypes.BOOL
        self.invalid = ctypes.c_void_p(-1).value
        self.handles = {}
        self.observed = {}
        self.seen = set()
        self.roots = []
        self.root_paths = []
        self.active = False
        try:
            for source in roots:
                source = Path(source).absolute()
                info = source.lstat()
                if _kind(info, source) == b"D":
                    self.root_paths.append(source)
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *ignored):
        self.close()

    def close(self):
        for handle in reversed(list(self.handles.values())):
            self.api.CloseHandle(handle)
        self.handles.clear()

    def pin(self, path, *, link=False):
        import ctypes

        path = Path(path).absolute()
        for parent in (*reversed(path.parents), path):
            key = str(parent)
            if key in self.handles:
                continue
            protected = any(str(parent) == str(root) or
                            str(parent).startswith(str(root).rstrip("\\") + "\\")
                            for root in (*self.root_paths, *self.roots))
            # Deny writes inside the sources, including changes to reparse
            # data. Ancestors share writes so publishing a sibling archive
            # works, but cannot be deleted while source roots are pinned.
            handle = self.api.CreateFileW(str(parent), 0x81, 1 if protected else 3,
                                          None, 3, 0x02200000, None)
            if handle == self.invalid:
                raise ctypes.WinError(ctypes.get_last_error())
            self.handles[key] = handle
            info = parent.lstat()
            if parent != path or not link:
                _kind(info, parent)

    def directory(self, path, info):
        if not self.active:
            return
        self.pin(path)
        if _source_id(path.lstat()) != _source_id(info):
            raise ValueError(f"Input changed before compression: {path}")

    def target(self, path, info, ancestors):
        # Cloud placeholders and arbitrary reparse implementations are not
        # ordinary directory aliases and must keep the strict rejection.
        allowed = (0xA0000003, 0xA000000C)
        attrs = getattr(info, "st_file_attributes", 0)
        if (getattr(info, "st_reparse_tag", 0) not in allowed or
                not attrs & stat.FILE_ATTRIBUTE_DIRECTORY or attrs & 0x1000):
            raise SourcePathError("Links and reparse points cannot be archived", path, reason="link")
        if not self.active:
            for root in self.root_paths:
                self.pin(root)
                self.roots.append(root.resolve(strict=True))
            self.active = True
        self.pin(path, link=True)
        if _source_id(path.lstat()) != _source_id(info):
            raise ValueError(f"Input changed before compression: {path}")
        try:
            raw = os.readlink(path)
            # Inspect the pinned reparse data before resolving anything. Reject
            # UNC/device paths and out-of-root targets without contacting them.
            if raw.startswith(("\\\\?\\UNC\\", "\\\\.\\", "\\\\?\\GLOBALROOT\\")):
                raise ValueError("Non-local link target")
            if raw.startswith(("\\\\?\\", "\\??\\")):
                raw = raw[4:]
                if len(raw) < 3 or raw[0] not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz" or raw[1:3] != ":\\":
                    raise ValueError("Unsupported link target namespace")
            target = Path(os.path.abspath(os.path.join(path.parent, raw)))
            inside = any(str(target) == str(root) or str(target).startswith(str(root).rstrip("\\") + "\\")
                         for root in self.roots)
            if len(target.drive) != 2 or target.drive[1] != ":" or not inside:
                raise ValueError("Out-of-root link target")
            self.pin(target)
            target = target.resolve(strict=True)
        except (OSError, RuntimeError, ValueError) as error:
            raise SourcePathError("Links and reparse points cannot be archived", path, reason="link") from error
        inside = any(str(target) == str(root) or str(target).startswith(str(root).rstrip("\\") + "\\")
                     for root in self.roots)
        if not inside or target in ancestors:
            raise SourcePathError("Links and reparse points cannot be archived", path, reason="link")
        target_info = target.lstat()
        if _kind(target_info, target) != b"D":
            raise SourcePathError("Links and reparse points cannot be archived", path, reason="link")
        signature = (_source_id(info), attrs, target, _source_id(target_info))
        if path in self.observed and self.observed[path] != signature:
            raise ValueError(f"Input changed during compression: {path}")
        self.observed[path] = signature
        self.seen.add(path)
        return target, target_info


def _destination(dst):
    dst = Path(dst).absolute()
    if os.path.lexists(dst):
        raise FileExistsError(f"Destination already exists: {dst}")
    if not dst.parent.is_dir():
        raise FileNotFoundError(f"Destination parent directory does not exist: {dst.parent}")
    return dst


def _publish(staged, dst):
    """Publish a verified result without replacing a concurrent writer's output."""
    if check := _cancel_check.get():
        check()
    if os.name == "nt":
        os.rename(staged, dst)  # Windows rename fails if the destination already exists.
        return
    if staged.is_file():
        os.link(staged, dst)
        return
    # POSIX rename alone can silently replace an existing empty directory.
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        rc = libc.renameat2(-100, os.fsencode(staged), -100, os.fsencode(dst), 1)
    elif sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        rc = libc.renamex_np(os.fsencode(staged), os.fsencode(dst), 4)
    else:
        raise OSError("This platform lacks exclusive directory rename")
    if rc:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), str(dst))


def _source_id(st):
    # These fields are comparable between lstat and fstat on Windows and POSIX.
    change = st.st_ctime_ns if os.name == "posix" else None
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, change


def _sync(stream):
    stream.flush()
    os.fsync(stream.fileno())


@contextlib.contextmanager
def _open_archive(src, *, buffering=-1):
    """Pin an ordinary archive or sidecar and recheck before publishing."""
    path = Path(src).absolute()
    initial = path.stat()
    if not stat.S_ISREG(initial.st_mode):
        raise ValueError("Expected a regular archive or index file")
    identity = _source_id(initial)
    with path.open("rb", buffering=buffering) as stream:
        if _source_id(os.fstat(stream.fileno())) != identity:
            raise ValueError("Archive or index changed while opening")
        yield stream
        if (_source_id(os.fstat(stream.fileno())) != identity or
                _source_id(path.stat()) != identity):
            raise ValueError("Archive or index changed during the operation")


@contextlib.contextmanager
def open_content(src, password=None):
    from nop_crypto import reader
    with _open_archive(src) as stream:
        yield reader(stream, password)


def _tree_entries(path, depth=0, *, skipped_links=None, followed=None, ancestors=(), priority=()):
    if followed is not None and not isinstance(path, _Selection):
        followed.directory(path, path.lstat())
        ancestors = (*ancestors, path.resolve(strict=True))
    previous = None
    children = sorted(path.iterdir(), key=lambda p: _name_key(p.name))
    if priority:
        # JAR streaming readers expect META-INF/MANIFEST.MF first. Keep
        # equivalent names adjacent so the existing collision check still runs.
        preferred = _name_key(priority[0])
        children.sort(key=lambda p: _name_key(p.name) != preferred)
    for child in children:
        if check := _cancel_check.get():
            check()
        name = _checked_name(child.name)
        key = _name_key(child.name)
        if key == previous:
            raise ValueError(f"Names collide on portable filesystems: {child.name!r}")
        previous = key
        info = child.lstat()
        selected_root = depth == 0 and isinstance(path, _Selection)
        try:
            kind = _kind(info, child)
        except SourcePathError as error:
            if followed is not None and not selected_root and error.reason == "link":
                child, info = followed.target(child, info, ancestors)
                kind = b"D"
            elif (skipped_links is None or selected_root or error.reason != "link" or
                  os.name == "nt" and getattr(info, "st_reparse_tag", 0) not in (0xA0000003, 0xA000000C)):
                raise
            else:
                skipped_links[child] = (_source_id(info), info.st_mode,
                                        getattr(info, "st_file_attributes", 0))
                continue
        if depth == 0 and isinstance(path, _Selection):
            if (kind, _source_id(info)) != path.observed[child]:
                raise ValueError(f"Selected input changed during compression: {child}")
        yield kind + bytes((len(name),)) + name, child, info
        if kind == b"D":
            if depth >= MAX_DEPTH:
                raise ValueError("Directory depth limit exceeded")
            yield from _tree_entries(child, depth + 1, skipped_links=skipped_links,
                                     followed=followed, ancestors=ancestors,
                                     priority=priority[1:] if priority and key == preferred else ())
    yield b"E", path, None


def _tree_signature(root, initial, writer=None, *, visit=None, plan=None, skipped_links=None, followed=None):
    # Walk in archive order. Framed names and directory ends distinguish paths.
    # Rechecking metadata costs a second walk, without rereading file contents.
    digest = hashlib.sha256()
    if initial is not None:
        digest.update(repr(_source_id(initial)).encode("ascii"))
    walk = _tree_entries(root, skipped_links=skipped_links, followed=followed) if plan is None else plan

    def consume(item):
        entry, path, info = item
        digest.update(entry)
        if info is not None:
            digest.update(repr(_source_id(info)).encode("ascii"))
            if visit is not None:
                visit(entry, path, info)
            if writer is not None:
                writer.entries += 1
        if isinstance(writer, _Writer) and not writer.compatible:
            writer.child(entry, path, info)
        elif writer is not None:
            writer.metadata(entry)
            if entry.startswith(b"F"):
                writer.file(path, info)

    if isinstance(writer, _Writer) and (writer.whole_prefetch_enabled or
                                        (writer.mode == "hybrid" and not writer.compatible)):
        iterator = iter(walk)
        try:
            # Include nearby subdirectories in the same bounded lookahead.
            while batch := list(islice(iterator, 256)):
                if writer.mode == "hybrid":
                    # Whole-file JPEG frames bypass the block dictionary.
                    # Keep potential duplicates in its bounded history even
                    # with one worker and no asynchronous prefetch.
                    seen = set()
                    writer.shared_sizes.clear()
                    for entry, _, info in batch:
                        if entry.startswith(b"F") and 256 << 10 <= info.st_size <= 8 << 20:
                            if info.st_size in seen:
                                writer.shared_sizes.add(info.st_size)
                            seen.add(info.st_size)
                writer.prefetch_whole_files(batch)
                for item in batch:
                    consume(item)
        finally:
            writer.finish_whole_prefetch()
    else:
        for item in walk:
            consume(item)
    return digest.digest()


def _plan(root, *, skipped_links=None, followed=None):
    """Count source bytes. Reuse this metadata walk for ordinary-size trees."""
    total, metadata, entries = 0, 0, []
    for item in _tree_entries(root, skipped_links=skipped_links, followed=followed):
        metadata += len(item[0])
        if item[0].startswith(b"F"):
            total += item[2].st_size
            metadata += FILE_SIZE.size
        if entries is not None:
            if len(entries) == 4096:
                entries = None
            else:
                entries.append(item)
    return total, metadata, entries


class _Meter:
    """Per-operation, stage-local estimates. Never inspect names or passwords."""
    def __init__(self, notify):
        self.notify = notify
        self.raw = self.stored = 0
        self.metadata = 0
        self.grouped = 0
        self.sealed = False
        self.start("prepare")

    def start(self, stage, total=0):
        self.stage, self.total = stage, total
        self.work = self.sample = self.prepaid = 0
        self.rate = None
        self.last = self.began = monotonic()
        self.report(100 if stage == "done" else (0 if total else None), None)

    def report(self, percent, eta):
        savings = 100 * (self.raw - self.stored) / self.raw if self.raw else None
        if self.stage == "compress" and self.raw and self.total:
            # Names, lengths and framing are known up front. Charging them
            # against the full input avoids bias from queued or empty entries.
            extra = self.metadata
            if self.grouped:
                # A solid payload already includes its members' names and
                # sizes. Project the amount of displaced metadata as well.
                extra = max(len(MAGIC) + 1 + 32, extra - self.grouped * self.total // self.raw)
            if self.sealed:
                from nop_crypto import CHUNK, PREFIX, TAG
                projected = extra + self.stored * self.total // self.raw
                extra += PREFIX + TAG * ((projected + CHUNK - 1) // CHUNK)
            savings -= 100 * extra / self.total
        self.notify(dict(stage=self.stage, percent=percent, eta=eta, savings=savings))

    def advance(self, work, raw=0, stored=0):
        # Candidate analysis can prepay part of a file before its codec is chosen.
        used = min(work, self.prepaid)
        self.prepaid -= used
        self.work += work - used
        self.raw += raw
        self.stored += stored
        now = monotonic()
        dt = now - self.last
        if dt < .2 or not self.total or self.work == self.sample:
            return
        rate = (self.work - self.sample) / dt
        elapsed = now - self.began
        if self.rate is None or elapsed < 3:
            self.rate = self.work / elapsed
        else:
            # Three-second smoothing adapts to changes in file type and CPU load.
            self.rate += -math.expm1(-dt / 3) * (rate - self.rate)
        self.last, self.sample = now, self.work
        left = self.total - self.work
        # Parallel workers finish the first few trials in bursts. Let the
        # estimate warm up unless a substantial fraction has been done.
        ready = elapsed >= 1 or self.work * 10 >= self.total
        eta = math.ceil(left / self.rate) if ready and left > 0 and self.rate > 0 else None
        self.report(min(99, 100 * self.work // self.total), eta)

    def verified(self, kind, payload, data):
        self.advance(len(data))


def _transpose(rows, width):
    return b"".join(rows[i::width] for i in range(width))


def _columns(entries):
    sizes, groups = bytearray(), {}
    for name, data in entries:
        sizes.extend(SOLID_ROW.pack(len(name), len(data)))
        groups.setdefault(len(name) + len(data), []).append(name + data)
    for width, group in groups.items():
        sizes.extend(_transpose(b"".join(group), width) if len(group) > 1 else group[0])
    return bytes(sizes)


def _column_rows(raw, count, max_bytes):
    groups = {}
    pos = SOLID_ROW.size * count
    expected = pos
    for i, (n, size) in enumerate(SOLID_ROW.iter_unpack(raw[:pos])):
        if not n or size > min(SOLID_FILE, max_bytes):
            raise ValueError("Invalid solid member or output limit")
        max_bytes -= size
        groups.setdefault(n + size, []).append((i, n))
        expected += n + size
    if expected != len(raw):
        raise ValueError("Invalid solid column lengths")
    entries = [None] * count
    for width, group in groups.items():
        end = pos + width * len(group)
        records = _transpose(raw[pos:end], len(group))
        pos = end
        for j, (i, n) in enumerate(group):
            off = j * width
            entries[i] = records[off:off+n], records[off+n:off+width]
    return entries


def _encode_solid(entries, mode, executor=None):
    import zlib
    raw = b"".join(SOLID_ROW.pack(len(name), len(data)) + name + data for name, data in entries)
    level = 1 if mode == "fast" else 6
    best = zlib.compress(raw, level)
    method = 1
    columns = None
    if len(raw) <= 512 * len(entries) or mode == "max":
        columns = _columns(entries)
        candidate = zlib.compress(columns, level if mode == "fast" else 9)
        if len(candidate) < len(best):
            method, best = 5, candidate
    if mode != "fast" and (len(best) < .8 * len(raw) or mode == "max"):
        import lzma
        # Probe the most promising layout first. Maximum mode also tries the
        # other layout and a deeper match search on larger compressible groups.
        layout = method & 4
        trials = [(layout, 1)]
        if columns and mode == "max":
            trials.append((4 - layout, 1))
            if len(raw) >= 65536 and len(best) * 5 < len(raw) * 4:
                trials.append((layout, 4))

        def compress(layout, preset):
            data = columns if layout else raw
            if preset == 1:
                return lzma.compress(data, preset=1)
            filters = [{"id": lzma.FILTER_LZMA2, "preset": preset, "dict_size": SOLID_BYTES}]
            return lzma.compress(data, filters=filters)

        # The calling thread owns the group. Consume results in trial order to
        # keep tie breaking identical with one or several workers.
        pending = [executor.submit(compress, *trial) for trial in trials[1:]] if executor else []
        for i, (layout, preset) in enumerate(trials):
            candidate = pending[i - 1].result() if i and pending else compress(layout, preset)
            if len(candidate) < len(best):
                method, best = layout + 3, candidate
        if columns and (len(best) * 16 < len(raw) or mode == "max"):
            import bz2
            from nop_codec import _packed_differences
            delta = columns[:1] + _packed_differences(columns, 1)
            candidate = bz2.compress(delta)
            if len(candidate) < len(best):
                method, best = 10, candidate
    if len(best) >= len(raw):
        method, best = 0, raw
    return b"S" + SOLID_HEADER.pack(method, len(entries), len(raw), len(best)) + best


def _solid_header(header, max_entries, max_bytes):
    method, count, decoded, stored = SOLID_HEADER.unpack(header)
    if (method not in (0, 1, 3, 5, 7, 10) or not 2 <= count <= min(SOLID_COUNT, max_entries)
            or not 4 * count <= decoded <= min(SOLID_BYTES, 258 * count + min(SOLID_FILE * count, max_bytes))
            or not 0 < stored <= decoded or (method == 0 and stored != decoded)):
        raise ValueError("Invalid solid frame dimensions or extraction limits")
    return method, count, decoded, stored


def _read_solid(stream, max_entries, max_bytes):
    header = _read(stream, SOLID_HEADER.size)
    method, count, decoded, stored = _solid_header(header, max_entries, max_bytes)
    payload = _read(stream, stored)
    raw = decode_block(method & 3, payload, decoded)
    if method == 10:
        from itertools import accumulate
        raw = bytes(x & 255 for x in accumulate(raw))
    if method >= 5:
        return header, payload, _column_rows(raw, count, max_bytes)
    pos, entries = 0, []
    for _ in range(count):
        if pos + SOLID_ROW.size > decoded:
            raise ValueError("Truncated solid frame")
        n, size = SOLID_ROW.unpack_from(raw, pos)
        pos += SOLID_ROW.size
        end = pos + n + size
        if not n or size > min(SOLID_FILE, max_bytes) or end > decoded:
            raise ValueError("Invalid solid member or output limit")
        max_bytes -= size
        entries.append((raw[pos:pos+n], raw[pos+n:end]))
        pos = end
    if pos != decoded:
        raise ValueError("Trailing data in solid frame")
    return header, payload, entries


try:
    from nop_numeric import read_tiny as _native_tiny
except ImportError:
    _native_tiny = None


try:
    from nop_numeric import read_tiny_batch as _native_tiny_batch
except ImportError:
    _native_tiny_batch = None


def _read_tiny_group(items):
    if (os.name == "posix" and _native_tiny is not None and
            _native_tiny_batch is not None and 2 <= len(items) <= 64):
        rows = _native_tiny_batch(tuple((name, os.fsencode(path), _source_id(info))
                                        for name, path, info in items))
        if rows is not None:
            return rows
    rows = []
    for name, path, expected in items:
        identity = _source_id(expected)
        if (os.name == "posix" and _native_tiny is not None and
                all(-(1 << 63) <= ns < (1 << 63) for ns in identity[3:])):
            data = _native_tiny(os.fsencode(path), *identity)
        else:
            with path.open("rb", buffering=0) as source:
                before = os.fstat(source.fileno())
                if _kind(before, path) != b"F" or _source_id(before) != identity:
                    raise ValueError(f"Input changed before compression: {path}")
                data = source.read(expected.st_size + 1)
                final = path.lstat()
                if (len(data) != expected.st_size or _source_id(os.fstat(source.fileno())) != identity
                        or _kind(final, path) != b"F" or _source_id(final) != identity):
                    raise ValueError(f"Input changed during compression: {path}")
        rows.append((name, data))
    return rows


def _prefetch_whole_payload(path, identity, sample, size, kind, encode, mode, workers, check):
    """Try one independent whole-file frame without touching writer state."""
    with path.open("rb", buffering=0) as source:
        before = os.fstat(source.fileno())
        if _kind(before, path) != b"F" or _source_id(before) != identity:
            raise ValueError(f"Input changed before compression: {path}")
        if check is None:
            raw = _read(source, size)
        else:
            # Keep desktop cancellation responsive while reading a slow volume.
            from io import BytesIO
            with BytesIO() as blocks:
                remaining = size
                while remaining:
                    check()
                    chunk = _read(source, min(BLOCK, remaining))
                    blocks.write(chunk)
                    remaining -= len(chunk)
                raw = blocks.getvalue()
        if not raw.startswith(sample):
            raise ValueError(f"Input changed before compression: {path}")
        if (source.read(1) or _source_id(before) != _source_id(os.fstat(source.fileno()))):
            raise ValueError(f"Input changed during compression: {path}")
        final = path.lstat()
        if _kind(final, path) != b"F" or _source_id(final) != identity:
            raise ValueError(f"Input path changed during compression: {path}")
    payload = encode(raw, mode, workers)
    return kind, payload if payload and len(payload) < size else None, raw


class _Writer:
    def __init__(self, stream, mode, executor, workers, *, embedded=False, compatible=False):
        self.encode = partial(encode_block, compatible=True) if compatible else encode_block
        self.stream = stream
        self.mode = mode
        self.compatible = compatible
        self.small = []
        self.small_size = 0
        self.embedded = embedded
        self.history = BlockHistory(encoding=True)
        self.digest = hashlib.sha256()
        self.executor = executor
        self.workers = workers
        self.entries = 1
        self.logical_bytes = 0
        self.meter = None
        self.batch = []
        self.after = []
        self.queued_metadata = 0
        self.window = (min(12, 3 * workers) if executor and mode == "max" and not embedded
                       else workers)
        self.whole_prefetch_enabled = bool(
            executor and workers > 1 and mode in ("fast", "balanced", "max", "hybrid") and
            not embedded and not compatible
        )
        self.shared_sizes = set()
        self.whole_prefetch = {}
        self.whole_prefetch_pending = deque()
        self.whole_prefetch_bytes = 0

    def prefetch_whole_files(self, entries):
        if not self.whole_prefetch_enabled:
            return
        check = _cancel_check.get()
        for entry, path, info in entries:
            if (not entry.startswith(b"F") or info.st_size < 65536 or
                    info.st_size > nop_whole.LIMIT):
                continue
            if check:
                check()
            identity = _source_id(info)
            with path.open("rb", buffering=0) as source:
                before = os.fstat(source.fileno())
                if _kind(before, path) != b"F" or _source_id(before) != identity:
                    raise ValueError(f"Input changed before compression: {path}")
                sample = source.read(min(65536, info.st_size))
                if len(sample) != min(65536, info.st_size):
                    raise ValueError(f"Input changed during compression: {path}")
            from nop_xor import candidate as xor_candidate
            from nop_predict import learn
            if learn(sample, info.st_size) or xor_candidate(sample, info.st_size):
                continue
            codec = nop_whole.encoder(sample, info.st_size, self.mode)
            if codec is None:
                continue
            kind, encode = codec
            # A declined DCT trial must still reach the JPEG block fallback.
            if self.mode == "hybrid" and kind == nop_whole.JPEG:
                continue
            # Large codecs can occupy the critical path long after nearby
            # small members finish. Give their internal lanes a wider pool.
            inner_workers = (self.workers if info.st_size >= 16 << 20
                             else max(1, self.workers // 3))
            self.whole_prefetch_pending.append(
                (path, identity, sample, info.st_size, kind, encode, inner_workers, check)
            )
        self.refill_whole_prefetch()

    def refill_whole_prefetch(self):
        # Never bypass an earlier candidate that is waiting for memory. The
        # archive cursor must reach each candidate only after it is scheduled.
        slots = min(16, 3 * (self.workers - 1))
        ready = []
        while self.whole_prefetch_pending and len(self.whole_prefetch) + len(ready) < slots:
            size = self.whole_prefetch_pending[0][3]
            if self.whole_prefetch_bytes + size > 96 << 20:
                break
            ready.append(self.whole_prefetch_pending.popleft())
            self.whole_prefetch_bytes += size
        # Reserve the entire contiguous prefix before scheduling by size.
        # A long member can overlap shorter ones without bypassing a member
        # that did not fit, or changing archive order and the logical digest.
        for path, identity, sample, size, kind, encode, workers, check in sorted(
                ready, key=lambda item: item[3], reverse=True):
            future = self.executor.submit(
                _prefetch_whole_payload, path, identity, sample, size,
                kind, encode, self.mode, workers, check,
            )
            self.whole_prefetch[path] = (future, size)

    def release_whole_prefetch(self, size):
        self.whole_prefetch_bytes -= size
        self.refill_whole_prefetch()

    def finish_whole_prefetch(self):
        pending, self.whole_prefetch = self.whole_prefetch, {}
        self.whole_prefetch_pending.clear()
        first_error = None
        for future, _size in pending.values():
            try:
                future.result()
            except BaseException as error:
                if first_error is None:
                    first_error = error
        if first_error is not None:
            raise first_error

    def child(self, entry, path, info):
        if entry[:1] == b"F" and info.st_size <= min(BLOCK, SOLID_FILE):
            n = len(entry) + 1 + info.st_size
            if self.small and (len(self.small) == SOLID_COUNT or self.small_size + n > SOLID_BYTES):
                self.finish_small()
            self.small.append((entry[2:], path, info))
            self.logical_bytes += info.st_size
            self.small_size += n
            return
        if self.small:
            self.finish_small()
        self.metadata(entry)
        if entry[:1] == b"F":
            self.file(path, info)

    def finish_small(self):
        items, self.small = self.small, []
        self.small_size = 0
        if len(items) >= 128 and self.executor:
            batches = (items[i:i+64] for i in range(0, len(items), 64))
            group = []
            for batch in self.executor.map(_read_tiny_group, batches):
                if check := _cancel_check.get():
                    check()
                group.extend(batch)
        else:
            group = _read_tiny_group(items)
        if len(group) < 16:
            self.ordinary_members(group)
            return
        self.flush()
        # A dense solid group amortizes a deeper search across its members.
        # Keep a single layout on small batches and incompressible samples.
        effort = self.mode
        if effort == "hybrid":
            effort = "balanced"
            if len(group) >= 64:
                import zlib
                probe = b"".join(name + data[:64] for name, data in group[::max(1, len(group) // 64)])
                if len(zlib.compress(probe, 1)) * 2 < len(probe):
                    effort = "max"
        frame = _encode_solid(group, effort, self.executor)
        total = sum(len(data) for name, data in group)
        metadata = sum(10 + len(name) for name, data in group)
        # Even a one-byte reference needs a block header. Beating this
        # minimum saves thousands of separate codec searches. Otherwise
        # compare with actual ordinary records using the same history.
        floor = metadata + sum(6 for name, data in group if data)
        # On a large, highly compressible group a second full per-file
        # search costs more than the solid encode. Keep that comparison
        # when earlier files offer cheap exact references, or in Max.
        dense_group = (self.mode in ("fast", "balanced", "hybrid") and len(group) >= 64 and
                       len(frame) * (2 if self.mode in ("fast", "hybrid") else 4) <= total and
                       not any(data in self.history.exact for _, data in group if data))
        if len(frame) >= floor and not dense_group:
            if self.mode in ("fast", "hybrid") and len(frame) * 20 >= 19 * (total + floor):
                # Negligible savings. Skip the trial and keep independent
                # payloads reusable by byte-level patches after a rename.
                self.ordinary_members(group)
                return
            from copy import deepcopy
            from io import BytesIO
            scratch = BytesIO()
            trial = _Writer(scratch, self.mode, self.executor, self.workers, embedded=self.embedded)
            trial.history = deepcopy(self.history)
            trial.digest = self.digest.copy()
            trial.ordinary_members(group)
            trial.flush()
            if scratch.tell() <= len(frame):
                self.stream.write(scratch.getvalue())
                self.digest, self.history = trial.digest, trial.history
                if self.meter:
                    self.meter.advance(total, total, scratch.tell() - metadata)
                return
        self.stream.write(frame)
        for name, data in group:
            if check := _cancel_check.get():
                check()
            self.digest.update(b"F" + bytes((len(name),)) + name + FILE_SIZE.pack(len(data)))
            self.digest.update(data)
        if self.meter:
            self.meter.grouped += metadata
            self.meter.advance(total, total, len(frame))

    def ordinary_members(self, group):
        for name, data in group:
            if check := _cancel_check.get():
                check()
            self.metadata(b"F" + bytes((len(name),)) + name + FILE_SIZE.pack(len(data)))
            if data:
                self.queue(data)

    def queue(self, data):
        self.batch.append(data)
        self.after.append(bytearray())
        if len(self.batch) == self.window:
            self.flush()

    def metadata(self, data):
        if self.batch:
            # Keep entry boundaries in archive order even when different
            # files share a worker batch. Bound long runs of empty entries.
            self.after[-1].extend(data)
            self.queued_metadata += len(data)
            if self.queued_metadata >= 65536:
                self.flush()
            return
        self.stream.write(data)
        self.digest.update(data)

    def flush(self):
        if self.batch:
            self.blocks(self.batch)
            self.batch.clear()
            self.after.clear()
            self.queued_metadata = 0

    def emit(self, pos, data, kind, payload):
        self.stream.write(BLOCK_HEADER.pack(kind, len(payload)))
        self.stream.write(payload)
        self.digest.update(data)
        if self.after and self.after[pos]:
            self.stream.write(self.after[pos])
            self.digest.update(self.after[pos])

    def blocks(self, batch):
        if self.executor and self.mode == "max" and not self.embedded and len(batch) > 1:
            return self.max_batch(batch)
        # Literal candidates are independent. References, deltas and the
        # checksum must still see blocks in file order. Only this thread owns
        # history. Workers never wait for further tasks in the same pool.
        pending = {}
        if self.executor and len(batch) > 1:
            new = [block for block in dict.fromkeys(batch) if block not in self.history.exact]
            for block in new[1:]:
                pending[block] = self.executor.submit(self.encode, block, self.mode)
        spare = self.workers - 1 - len(pending)

        def literal(block, mode, *, ceiling=BLOCK):
            if block in pending:
                return pending[block].result()
            if spare:
                return self.encode(block, mode, executor=self.executor, parallel_bzip=spare >= 2,
                                    ceiling=ceiling)
            if ceiling < BLOCK:
                return self.encode(block, mode, ceiling=ceiling)
            return self.encode(block, mode)

        # A standalone projection cannot change the history slot. Once a
        # block's exact size budget is known, dispatch that trial while this
        # thread resolves the next block. Never submit from a pool worker.
        if self.embedded:
            def project(data, kind, payload):
                asset = encode_embedded(data, self.mode, len(payload))
                return (EMBEDDED, asset) if asset is not None else (kind, payload)

            delayed = []
            for data in batch[:-1]:
                if check := _cancel_check.get():
                    check()
                kind, payload = self.history.encode(data, self.mode, literal, bounded=True)
                delayed.append(self.executor.submit(project, data, kind, payload))
            if check := _cancel_check.get():
                check()
            data = batch[-1]
            last = project(data, *self.history.encode(data, self.mode, literal, bounded=True))
        for pos, data in enumerate(batch):
            if self.embedded:
                kind, payload = delayed[pos].result() if pos < len(delayed) else last
            else:
                kind, payload = self.history.encode(data, self.mode, literal, bounded=True)
            self.emit(pos, data, kind, payload)
            if self.meter:
                self.meter.advance(len(data), len(data), len(payload) + BLOCK_HEADER.size)

    def max_batch(self, batch):
        # In max only the raw bytes and exact references determine future
        # history. Reserve slots in order, so even speculative trials get
        # the exact reuse ceiling. hard_to_compress is unused by max.
        results, jobs = [], []
        check = _cancel_check.get()
        lock = Lock()

        def score(pair, index):
            # A literal wins a size tie against reuse. Exact references
            # never schedule trials. Index breaks plain/filtered XZ ties.
            return len(pair[1]), _RANK.get(pair[0], len(_RANK)), index

        estimates = {}
        for data in batch:
            if check:
                check()
            trials = []

            def literal(block, mode, *, ceiling=BLOCK):
                return self.encode(block, mode, ceiling=ceiling, _trials=trials)

            initial = self.history.encode(data, "max", literal, bounded=True)
            winner = [score(initial, 0), initial]
            results.append(winner)
            if self.meter:
                if trials:
                    # Account for work as trials finish, before the entire batch
                    # is written. Savings only use blocks with a decided winner.
                    estimates[id(winner)] = [len(data), sum(w for w, _ in trials), len(data)]
                else:
                    self.meter.advance(len(data), len(data), len(initial[1]) + BLOCK_HEADER.size)
            for index, (weight, trial) in enumerate(trials, 1):
                jobs.append((weight, trial, winner, index))

        # Run the longest trials first. All threads, including the caller,
        # drain the same bounded queue. Workers never wait for another worker.
        queue = deque(sorted(jobs, key=lambda item: item[0], reverse=True))

        def work(checkpoint=None):
            while True:
                try:
                    weight, trial, winner, index = queue.popleft()
                except IndexError:
                    return
                try:
                    if checkpoint:
                        checkpoint()
                    pair = trial()
                    if pair[1] is not None:
                        rank = score(pair, index)
                        with lock:
                            if rank < winner[0]:
                                winner[:] = rank, pair
                    if self.meter:
                        with lock:
                            state = estimates[id(winner)]
                            raw, weights, units = state
                            credit = units * weight // weights
                            state[1] -= weight
                            state[2] -= credit
                            if state[1]:
                                self.meter.advance(credit)
                            else:
                                self.meter.advance(credit, raw, len(winner[1][1]) + BLOCK_HEADER.size)
                    del pair
                except BaseException:
                    queue.clear()
                    raise

        pending = [self.executor.submit(work) for _ in range(min(self.workers, len(jobs)) - 1)]
        work(check)
        for task in pending:
            task.result()
        for pos, (data, (_, (kind, payload))) in enumerate(zip(batch, results)):
            if check:
                check()
            self.emit(pos, data, kind, payload)

    def try_grammar(self, source, size, first):
        from nop_xor import Grammar, MAX_PAYLOAD, TableFull, candidate
        from nop_predict import learn
        grammar = learn(first, size)
        if grammar is None:
            if not candidate(first, size):
                return False
            grammar = Grammar()
        # Metadata and any preceding queued file must already be in the hash.
        self.flush()
        digest = self.digest.copy()
        data = first
        remaining = size
        credited = 0
        try:
            while remaining:
                digest.update(data)
                grammar.feed(data)
                if self.meter:
                    work = len(data) // 2
                    self.meter.advance(work)
                    credited += work
                remaining -= len(data)
                if remaining:
                    data = _read(source, min(BLOCK, remaining))
            payload = grammar.encode(size)
        except TableFull:
            payload = None
        finally:
            if self.meter:
                self.meter.prepaid += credited
        if not payload or len(payload) > min(size, MAX_PAYLOAD):
            source.seek(len(first))
            return False

        wire_size = BLOCK_HEADER.size + len(payload)
        # Every ordinary nonempty block needs a header and at least one byte.
        # When that alone settles the comparison, skip ordinary encoding.
        blocks = (size + BLOCK - 1) // BLOCK
        if wire_size >= blocks * (BLOCK_HEADER.size + 1):
            from copy import deepcopy
            from io import BytesIO
            stream = BytesIO()
            trial = _Writer(stream, self.mode, self.executor, self.workers, embedded=self.embedded)
            trial.history = deepcopy(self.history)
            trial.digest = self.digest.copy()
            source.seek(len(first))
            remaining, data = size, first
            while remaining:
                trial.queue(data)
                remaining -= len(data)
                if not remaining:
                    trial.flush()
                if stream.tell() > wire_size:
                    break
                if remaining:
                    data = _read(source, min(BLOCK, remaining))
            if not remaining and stream.tell() <= wire_size:
                self.stream.write(stream.getvalue())
                self.history, self.digest = trial.history, trial.digest
                if self.meter:
                    self.meter.advance(size, size, stream.tell())
                return True
            source.seek(size)
        self.stream.write(BLOCK_HEADER.pack(XOR_FILE, len(payload)))
        self.stream.write(payload)
        self.digest = digest
        if self.meter:
            self.meter.advance(size, size, wire_size)
        return True

    def write_compressed_media(self, source, size, first):
        # Containers with already-compressed image/font data usually gain
        # little from the full block search. Keep exact history references.
        import zlib
        from nop_codec import RAW, DEFLATE, JPEG_ESCAPES
        jpeg_runs = jpeg_escapes = None
        if self.mode == "hybrid" and first.startswith(b"\xff\xd8\xff"):
            from nop_repack import _native
            jpeg_runs = getattr(_native, "encode_jpeg_runs", None)
            jpeg_escapes = getattr(_native, "encode_jpeg_escapes", None)

        def literal(data, _mode, *, ceiling=BLOCK):
            # Keep block references and sparse patches, but avoid re-running
            # DEFLATE over a complete media block for a small header saving.
            if jpeg_escapes is not None:
                packed = jpeg_escapes(data)
                if packed and len(packed) < min(len(data), ceiling):
                    return JPEG_ESCAPES, packed
            if jpeg_runs is not None:
                packed = jpeg_runs(data)
                if packed and len(packed) < min(len(data), ceiling):
                    return DEFLATE, packed
            if self.mode in ("fast", "hybrid"):
                return RAW, data
            middle = len(data) // 2
            sample = data[:2048] + data[middle:middle+2048] + data[-2048:]
            if len(zlib.compress(sample, 1)) < len(sample) * 0.97:
                packed = zlib.compress(data, 1)
                if len(packed) < min(len(data), ceiling):
                    return DEFLATE, packed
            return RAW, data

        self.flush()
        data = first
        while size:
            kind, payload = self.history.encode(data, "fast", literal, bounded=True)
            self.stream.write(BLOCK_HEADER.pack(kind, len(payload)))
            self.stream.write(payload)
            self.digest.update(data)
            if self.meter:
                self.meter.advance(len(data), len(data), BLOCK_HEADER.size + len(payload))
            size -= len(data)
            if size:
                data = _read(source, min(BLOCK, size))

    def try_whole_file(self, source, size, first, path=None):
        if self.mode not in ("fast", "balanced", "max", "hybrid") or self.embedded:
            return False
        state = self.whole_prefetch.pop(path, None) if path is not None else None
        if state is not None:
            future, reserved_bytes = state
            try:
                kind, payload, data = future.result()
            except BaseException:
                self.whole_prefetch_bytes -= reserved_bytes
                raise
            if data[:len(first)] != first:
                self.whole_prefetch_bytes -= reserved_bytes
                raise ValueError(f"Input changed during compression: {path}")
            source.seek(size)
            if not payload:
                return data, reserved_bytes
            self.flush()
            self.stream.write(BLOCK_HEADER.pack(kind, len(payload)))
            self.stream.write(payload)
            self.digest.update(data)
            if self.meter:
                self.meter.advance(size, size, BLOCK_HEADER.size + len(payload))
            del state, future, payload, data
            self.release_whole_prefetch(reserved_bytes)
            return True
        codec = nop_whole.encoder(first, size, self.mode)
        if codec is None:
            return False
        kind, encode = codec
        if self.mode == "hybrid" and kind == nop_whole.JPEG and size in self.shared_sizes:
            return False
        data = first
        if size != len(first):
            source.seek(0)
            data = _read(source, size)
        payload = encode(data, self.mode, self.workers)
        if not payload or len(payload) >= size:
            source.seek(len(first))
            return False
        self.flush()
        self.stream.write(BLOCK_HEADER.pack(kind, len(payload)))
        self.stream.write(payload)
        self.digest.update(data)
        if self.meter:
            self.meter.advance(size, size, BLOCK_HEADER.size + len(payload))
        return True

    def file(self, path, expected):
        with path.open("rb") as source:
            initial = os.fstat(source.fileno())
            if _kind(initial, path) != b"F" or _source_id(initial) != _source_id(expected):
                raise ValueError(f"Input changed before compression: {path}")
            remaining = initial.st_size
            self.logical_bytes += remaining
            self.metadata(FILE_SIZE.pack(remaining))
            if remaining:
                first = _read(source, min(BLOCK, remaining))
                if not self.compatible and remaining >= 65536:
                    if self.try_grammar(source, remaining, first):
                        remaining = 0
                    else:
                        whole = self.try_whole_file(source, remaining, first, path=path)
                        if whole is True:
                            remaining = 0
                        elif isinstance(whole, tuple):
                            data, reserved_bytes = whole
                            for offset in range(0, len(data), BLOCK):
                                self.queue(data[offset:offset + BLOCK])
                            del whole, data
                            self.release_whole_prefetch(reserved_bytes)
                            remaining = 0
                if (remaining and not self.compatible and not self.embedded and self.mode in ("fast", "balanced", "hybrid")
                        and remaining >= 32768 and
                        (first.startswith((b"\x89PNG\r\n\x1a\n", b"wOF2", b"\xff\xd8\xff")) or
                         first.startswith(b"RIFF") and first[8:12] == b"WEBP")):
                    self.write_compressed_media(source, remaining, first)
                    remaining = 0
                if remaining:
                    self.queue(first)
                    remaining -= len(first)
            while remaining:
                data = _read(source, min(BLOCK, remaining))
                self.queue(data)
                remaining -= len(data)
            if (source.read(1) or
                    _source_id(initial) != _source_id(os.fstat(source.fileno()))):
                raise ValueError(f"Input changed during compression: {path}")
            final = path.lstat()
            if _kind(final, path) != b"F" or _source_id(initial) != _source_id(final):
                raise ValueError(f"Input path changed during compression: {path}")


class _Selection:
    """Virtual directory. Both signature walks see the real selected paths."""

    def __init__(self, sources, dst):
        self.paths = [Path(source).absolute() for source in sources]
        self.observed = {}
        if not self.paths:
            raise ValueError("Select at least one file or folder")
        names = set()
        roots = set()
        destination = dst.resolve()
        for path in self.paths:
            if check := _cancel_check.get():
                check()
            _checked_name(path.name)
            name = _name_key(path.name)
            info = path.lstat()
            kind = _kind(info, path)
            real = path.resolve()
            if name in names or real in roots:
                raise ValueError(f"Duplicate source or name: {path}")
            names.add(name)
            roots.add(real)
            self.observed[path] = kind, _source_id(info)
            if kind == b"D" and destination.is_relative_to(real):
                raise ValueError("Choose an archive destination outside all selected folders")
        for root in roots:
            if any(parent in roots for parent in root.parents):
                raise ValueError(f"Overlapping selected paths: {root}")

    def iterdir(self):
        return iter(self.paths)


class PostCreateError(ValueError):
    pass


def pack(src, dst, mode="balanced", *, workers=None, verify_output=False, embedded=False,
         stats=False, compatible=False, password=None, trash=False, recovery_copy=False, progress=None,
         skip_links=False, follow_links=False):
    if type(follow_links) is not bool:
        raise ValueError("Invalid follow-links option")
    if follow_links and (skip_links or trash):
        raise ValueError("Following links cannot be combined with skipping links or moving originals to Trash")
    if follow_links and os.name != "nt":
        raise ValueError("Following internal directory links currently requires Windows")
    roots = src if isinstance(src, (list, tuple)) else [src]
    with (_DirectoryLinks(roots) if follow_links else contextlib.nullcontext(None)) as followed:
        return _pack(src, dst, mode, workers=workers, verify_output=verify_output, embedded=embedded,
                     stats=stats, compatible=compatible, password=password, trash=trash,
                     recovery_copy=recovery_copy, progress=progress, skip_links=skip_links, followed=followed)


def _pack(src, dst, mode="balanced", *, workers=None, verify_output=False, embedded=False,
          stats=False, compatible=False, password=None, trash=False, recovery_copy=False, progress=None,
          skip_links=False, followed=None):
    """Compress a file, directory, or list of named roots. Stats imply verification."""
    if mode not in ("fast", "smart", "balanced", "max", "hybrid"):
        raise ValueError("Unknown compression mode")
    if type(trash) is not bool or type(recovery_copy) is not bool:
        raise ValueError("Invalid post-creation options")
    if type(skip_links) is not bool:
        raise ValueError("Invalid skip-links option")
    if skip_links and trash:
        raise ValueError("Skipping links cannot be combined with moving originals to Trash")
    if password is not None and compatible:
        raise ValueError("Encrypted archives require NOP 1.5 or later")
    automatic = workers is None
    if automatic:
        cpus = os.cpu_count() or 1
        # On ten-core Apple Silicon six concurrent trials improve archive times.
        apple_silicon = sys.platform == "darwin" and os.uname().machine == "arm64"
        wide = cpus >= 12 or (apple_silicon and cpus >= 10)
        workers = min(6 if wide and not embedded else 3, cpus) if mode in ("fast", "balanced", "max", "hybrid") else 1
    if type(workers) is not int or not 1 <= workers <= 6:
        raise ValueError("Choose 1 to 6 workers")
    if workers > 1 and mode not in ("fast", "balanced", "max", "hybrid"):
        raise ValueError("Multiple workers require fast, balanced, max or hybrid mode")
    dst = _destination(dst)
    if isinstance(src, (list, tuple)):
        src = _Selection(src, dst)
        initial, root_kind = None, b"D"
    else:
        src = Path(src).absolute()
        initial = src.lstat()
        root_kind = _kind(initial, src)
        if root_kind == b"D" and dst.resolve().is_relative_to(src.resolve()):
            raise ValueError("Choose an archive destination outside the source directory")
        if automatic and mode in ("fast", "balanced", "hybrid") and root_kind == b"F" and initial.st_size <= BLOCK:
            workers = 1
    meter = _Meter(progress) if progress is not None else None
    plan = None
    skipped = {} if skip_links else None
    if meter:
        total, metadata, plan = ((initial.st_size, FILE_SIZE.size, None) if root_kind == b"F"
                                 else _plan(src, skipped_links=skipped, followed=followed))
        meter.metadata = len(MAGIC) + 1 + metadata + 32
        meter.sealed = password is not None
    if trash:
        import nop_trash
        roots = src.paths if isinstance(src, _Selection) else [src]
        nop_trash.preflight(roots)
    if recovery_copy:
        recovery_path = _destination(dst.with_suffix(".nopr") if dst.suffix.lower() == ".nop"
                                     else dst.with_name(dst.name + ".nopr"))
        if recovery_path == dst:
            raise ValueError("Archive and repair file destinations must differ")
    with tempfile.TemporaryDirectory(prefix=".nop-", dir=dst.parent) as stage:
        staged = Path(stage) / "archive"
        if workers > 1:
            from concurrent.futures import ThreadPoolExecutor
        pool = (ThreadPoolExecutor(max_workers=workers - 1) if workers > 1
                else contextlib.nullcontext(None))
        with staged.open("xb") as physical, pool as executor:
            stream = physical
            if password is not None:
                from nop_crypto import Sealed
                stream = Sealed(physical, password)
            writer = _Writer(stream, mode, executor, workers, embedded=embedded, compatible=compatible)
            if meter:
                meter.start("compress", total)
                writer.meter = meter
            writer.metadata(MAGIC + root_kind)
            if root_kind == b"F":
                writer.file(src, initial)
            else:
                if skipped is not None and plan is None:
                    skipped.clear()
                if followed is not None and plan is None:
                    followed.seen.clear()
                signature = _tree_signature(src, initial, writer, plan=plan,
                                            skipped_links=skipped, followed=followed)
                plan = None
                first_followed = set(followed.seen) if followed is not None else None
            writer.flush()
            stream.write(writer.digest.digest())
            if password is not None:
                stream.finish()
            _sync(physical)
        checksum = writer.digest.hexdigest()
        logical_bytes, entries = writer.logical_bytes, writer.entries
        del writer  # The read-back decoder maintains its own 32-slot history.
        if meter:
            meter.raw, meter.stored = logical_bytes, staged.stat().st_size
        if verify_output or stats or password is not None or trash or recovery_copy or skip_links or followed is not None:
            if meter:
                meter.start("verify", logical_bytes)
            verify(staged, _meter=meter, password=password, max_bytes=logical_bytes, max_entries=entries,
                   expected_sha256=checksum)
        if meter:
            meter.start("finish")
        current = None
        if initial is not None:
            current = src.lstat()
            if _kind(current, src) != root_kind or _source_id(current) != _source_id(initial):
                raise ValueError(f"Input changed during compression: {src}")
        if root_kind == b"D":
            current_skipped = {} if skip_links else None
            if followed is not None:
                followed.seen.clear()
            current_signature = _tree_signature(src, current, skipped_links=current_skipped, followed=followed)
            if (signature != current_signature or skipped != current_skipped or
                    followed is not None and first_followed != followed.seen):
                raise ValueError(f"Directory changed during compression: {src}")
        if stats:
            summary = {"source_bytes": logical_bytes, "entries": entries,
                       "archive_bytes": staged.stat().st_size, "sha256": checksum}
            if skip_links:
                summary["skipped_links"] = len(skipped)
            if followed is not None and followed.seen:
                summary["followed_links"] = len(followed.seen)
        _publish(staged, dst)
        if trash or recovery_copy:
            try:
                if recovery_copy:
                    if meter:
                        meter.start("recovery")
                    from nop_recovery import protect
                    protect(dst, recovery_path, expected_sha256=checksum, password=password,
                            max_bytes=logical_bytes, max_entries=entries)
                if trash:
                    if meter:
                        meter.start("trash")
                    from nop_cleanup import recycle_verified
                    recycle_verified(roots, src, initial, root_kind,
                                     signature if root_kind == b"D" else None, dst,
                                     checksum, password, logical_bytes, entries)
            except (Exception, KeyboardInterrupt) as error:
                raise PostCreateError(f"Saved {dst}. Check the originals and Trash. {error}") from error
        if meter:
            meter.start("done")
        if stats:
            return summary
        if verify_output:
            return checksum


def _enable_sparse(target):
    if os.name != "nt":
        return True
    import ctypes
    import msvcrt
    from ctypes import wintypes

    handle = wintypes.HANDLE(msvcrt.get_osfhandle(target.fileno()))
    returned = wintypes.DWORD()
    # FSCTL_SET_SPARSE. A volume that declines it gets ordinary writes.
    return bool(ctypes.windll.kernel32.DeviceIoControl(
        handle, 0x900C4, None, 0, None, 0, ctypes.byref(returned), None))


def _write_block(target, data, sparse, last):
    if sparse is not False and len(data) >= 65536 and _ZERO_BLOCK.startswith(data):
        if sparse is None:
            sparse = _enable_sparse(target)
        if sparse:
            # Windows CRT truncate may allocate the trailing hole. Set EOF
            # by writing its last byte, which is known to be zero.
            if last:
                target.seek(len(data) - 1, os.SEEK_CUR)
                _write_exact(target, b"\0")
            else:
                target.seek(len(data), os.SEEK_CUR)
            return sparse
    _write_exact(target, data)
    return sparse


@contextlib.contextmanager
def _available_entry_name(path):
    """Free a Windows-generated 8.3 alias needed as a real archive name."""
    if path is None or os.name != "nt" or len(path.name) > 12 or not path.exists():
        yield
        return

    # The incoming name may be an alias of an earlier restored sibling.
    # Temporarily move that sibling out of the directory. Once the incoming
    # entry claims its real name, NTFS generates a different alias on return.
    existing = path.resolve(strict=True)
    if (existing.parent != path.parent.resolve(strict=True) or
            _name_key(existing.name) == _name_key(path.name)):
        raise ValueError(f"Conflicting archive entry name: {path.name!r}")
    with tempfile.TemporaryDirectory(prefix=".nop-name-", dir=path.parent) as scratch:
        saved = Path(scratch) / "entry"
        existing.rename(saved)
        yield
        saved.rename(existing)


def _write_exact(target, data):
    if target.write(data) != len(data):
        raise OSError("Short write during extraction")


def _write_batch(rows):
    conflicts = []
    for path, data in rows:
        try:
            target = open(path, "xb", buffering=0)
        except (FileExistsError, PermissionError):
            # A generated DOS alias can also refer to a directory.
            if len(os.path.basename(path)) > 12 or not os.path.exists(path):
                raise
            conflicts.append((path, data))
            continue
        with target:
            _write_exact(target, data)
    return conflicts


def _restore_independent(kind, payload, size, target):
    # A duplicate of an exclusively created staging handle, or no disk output.
    with (target if target is not None else contextlib.nullcontext()):
        data = nop_whole.decode_independent(kind, payload, size)
        if target is not None:
            view = memoryview(data)
            sparse = None
            for offset in range(0, size, BLOCK):
                sparse = _write_block(target, view[offset:offset+BLOCK], sparse,
                                      last=offset + BLOCK >= size)
        return data


class _OrderedRestore:
    """Decode independent members concurrently while hashing exactly in wire order."""

    MAX_BYTES = 96 << 20
    MAX_JOBS = 5
    MAX_PARTS = 1024

    def __init__(self, resources, digest, meter):
        self.meter = meter
        self.resources = resources
        self.hash = digest
        self.queue = deque()
        self.bytes = self.jobs = 0
        self.pool = None

    def _consume(self):
        if check := _cancel_check.get():
            check()
        data, cost, wire_bytes = self.queue.popleft()
        self.bytes -= cost
        if wire_bytes:
            self.jobs -= 1
            data = data.result()
            if self.meter:
                self.meter.advance(wire_bytes)
        self.hash.update(data)

    def _reserve(self, cost):
        while self.queue and (self.bytes + cost > self.MAX_BYTES or
                              len(self.queue) >= self.MAX_PARTS):
            self._consume()

    def update(self, data):
        self._reserve(len(data))
        if self.queue:
            self.queue.append((data, len(data), 0))
            self.bytes += len(data)
        else:
            self.hash.update(data)

    def submit(self, kind, payload, size, target):
        from concurrent.futures import ThreadPoolExecutor
        cost = size + len(payload)
        self._reserve(cost)
        while self.jobs >= self.MAX_JOBS:
            self._consume()
        if self.pool is None:
            self.pool = self.resources.enter_context(ThreadPoolExecutor(max_workers=self.MAX_JOBS))
        handle = os.fdopen(os.dup(target.fileno()), "wb") if target is not None else None
        try:
            result = self.pool.submit(_restore_independent, kind, payload, size, handle)
        except BaseException:
            if handle is not None:
                handle.close()
            raise
        self.queue.append((result, cost, BLOCK_HEADER.size + len(payload)))
        self.bytes += cost
        self.jobs += 1

    def finish(self):
        while self.queue:
            self._consume()


class _Reader:
    def __init__(self, stream, max_bytes, max_entries, on_entry=None, *, only=None, stats=False,
                 on_block=None):
        if max_bytes < 0 or max_entries < 1:
            raise ValueError("Invalid extraction limits")
        self.stream = stream
        self.digest = hashlib.sha256()
        self.history = BlockHistory()
        self.remaining_bytes = max_bytes
        self.remaining_entries = max_entries - 1  # Includes the root.
        self.on_entry = on_entry
        self.on_block = on_block
        self.only = only
        self.block_counts = {} if stats else None
        self.meter = None
        self.count_encoded = False
        self.solid_data = None
        self._restore = self._pool = self._batch = None
        self._parallel = None

    def _flush_files(self):
        if self._pool is None:
            from concurrent.futures import ThreadPoolExecutor
            self._pool = self._restore.enter_context(ThreadPoolExecutor(max_workers=8))
        rows = self._batch
        chunks = (rows[i:i + 16] for i in range(0, len(rows), 16))
        conflicts = []
        for pending in self._pool.map(_write_batch, chunks):
            if check := _cancel_check.get():
                check()
            conflicts.extend(pending)
        # Relocate an alias only after all siblings' handles have closed.
        for path, data in conflicts:
            if check := _cancel_check.get():
                check()
            with _available_entry_name(Path(path)), open(path, "xb", buffering=0) as target:
                _write_exact(target, data)
        rows.clear()

    def metadata(self, size):
        data = _read(self.stream, size)
        self.digest.update(data)
        if self.count_encoded:
            self.meter.advance(size)
        return data

    def entry_kind(self):
        tag = _read(self.stream, 1)
        if tag != b"S":
            self.digest.update(tag)
        if self.count_encoded:
            self.meter.advance(1)
        return tag

    def solid(self):
        header, payload, entries = _read_solid(self.stream, self.remaining_entries, self.remaining_bytes)
        self.solid_bytes = len(header) + len(payload)
        return entries

    def children(self):
        while True:
            kind = self.entry_kind()
            if kind == b"E":
                return
            if kind == b"S":
                members = self.solid()
                if self._restore is not None and len(members) >= 64:
                    self._batch = []
                completed = 0
                for i, (name, data) in enumerate(members):
                    if check := _cancel_check.get():
                        check()
                    self.solid_name, self.solid_data = name, data
                    yield b"F", name
                    if self._batch is not None:
                        if len(self._batch) < 256 and i + 1 < len(members):
                            continue
                        self._flush_files()
                    if self.count_encoded:
                        position = self.solid_bytes * (i + 1) // len(members)
                        self.meter.advance(position - completed)
                        completed = position
                self._batch = None
                self.solid_name = self.solid_data = None
                del members
            elif kind in (b"F", b"D"):
                yield kind, self.metadata(self.metadata(1)[0])
            else:
                raise ValueError("Unknown directory entry type")

    def solid_file(self, path, name):
        data, leaf = self.solid_data, self.solid_name
        size = len(data)
        self.remaining_bytes -= size
        self.digest.update(b"F" + bytes((len(leaf),)) + leaf + FILE_SIZE.pack(size))
        self.digest.update(data)
        if self.on_entry:
            self.on_entry(name or ".", size)
        if data and self.on_block:
            self.on_block(SOLID, b"", data)
        if self.block_counts is not None:
            self.block_counts[SOLID] = self.block_counts.get(SOLID, 0) + 1
        if path is not None:
            with path.open("xb") as target:
                _write_exact(target, data)

    def whole_frame(self, kind, payload, size):
        """Notify wire/index readers once, independently of decoded chunk boundaries."""

    def whole_file(self, kind, payload, size, target):
        if (self._parallel and kind != XOR_FILE and size + len(payload) <= self._parallel.MAX_BYTES):
            self._parallel.submit(kind, payload, size, target)
            return
        self.whole_frame(kind, payload, size)
        if self.block_counts is not None:
            self.block_counts[kind] = self.block_counts.get(kind, 0) + 1
        remaining, sparse = size, None
        wire_size = BLOCK_HEADER.size + len(payload)
        counted = 0
        for data in nop_whole.expand(kind, payload, size, BLOCK):
            if check := _cancel_check.get():
                check()
            if not 0 < len(data) <= min(BLOCK, remaining):
                raise ValueError("Invalid whole-file expansion")
            remaining -= len(data)
            self.digest.update(data)
            if self.on_block is not None:
                self.on_block(kind, b"", data)
            if target is not None:
                sparse = _write_block(target, data, sparse, last=not remaining)
            if self.meter:
                if self.count_encoded:
                    position = wire_size * (size - remaining) // size
                    self.meter.advance(position - counted)
                    counted = position
                else:
                    self.meter.advance(len(data))
        if remaining:
            raise ValueError("Incomplete whole-file expansion")

    def file(self, path, name):
        if self.solid_data is not None:
            return self.solid_file(path, name)
        size, = FILE_SIZE.unpack(self.metadata(FILE_SIZE.size))
        if size > self.remaining_bytes:
            raise ValueError("Archive exceeds the selected output byte limit")
        self.remaining_bytes -= size
        if self.meter and not self.count_encoded:
            self.meter.start("extract", size)
        if self.on_entry:
            self.on_entry(name or ".", size)
        sparse = None
        file_size = size
        with (path.open("xb") if path is not None else contextlib.nullcontext()) as target:
            while size:
                raw_size = min(BLOCK, size)
                kind, stored = BLOCK_HEADER.unpack(_read(self.stream, BLOCK_HEADER.size))
                if kind in nop_whole.KINDS:
                    if size != file_size or not nop_whole.dimensions(kind, size, stored):
                        raise ValueError("Invalid XOR file frame" if kind == XOR_FILE else "Invalid whole-file frame")
                    self.whole_file(kind, _read(self.stream, stored), size, target)
                    return
                if stored > raw_size:
                    raise ValueError("Block payload exceeds original size")
                payload = _read(self.stream, stored)
                data = self.history.decode(kind, payload, raw_size, decode_block)
                if len(data) != raw_size:
                    raise ValueError("Decoded block size mismatch")
                if self.on_block is not None:
                    self.on_block(kind, payload, data)
                if self.block_counts is not None:
                    self.block_counts[kind] = self.block_counts.get(kind, 0) + 1
                self.digest.update(data)
                size -= raw_size
                if target is not None:
                    sparse = _write_block(target, data, sparse, last=not size)
                if self.meter:
                    self.meter.advance(BLOCK_HEADER.size + stored if self.count_encoded else raw_size)

    def directory(self, path, depth, prefix):
        if self.on_entry:
            self.on_entry(prefix or ".", None)
        if path is not None:
            path.mkdir()
        previous = None
        for kind, encoded in self.children():
            if not self.remaining_entries:
                raise ValueError("Archive exceeds the selected entry limit")
            self.remaining_entries -= 1
            name = encoded.decode("utf-8")
            _checked_name(name)
            key = _name_key(name)
            if previous is not None and key <= previous:
                raise ValueError("Archive contains duplicate or unsorted names")
            previous = key
            if self._batch is not None:
                # Only disk writes run concurrently. Validate and hash in archive order.
                self.solid_file(None, "")
                self._batch.append((os.fspath(path) + os.sep + name, self.solid_data))
                continue
            child = path / name if path is not None else None
            relative = ""
            if self.on_entry or self.only:
                relative = f"{prefix}/{name}" if prefix else name
            if relative == self.only:
                child = self.selected_target
            with _available_entry_name(child):
                if kind == b"F":
                    self.file(child, relative)
                elif depth < MAX_DEPTH:
                    self.directory(child, depth + 1, relative)
                else:
                    raise ValueError("Directory depth limit exceeded")

    def archive(self, staged, *, expected_sha256=None, meter=None):
        expected = None
        if expected_sha256 is not None:
            if not isinstance(expected_sha256, str) or len(expected_sha256) != 64:
                raise ValueError("Expected 64 hexadecimal digits for the NOP content SHA-256")
            expected = bytes.fromhex(expected_sha256)
            if len(expected) != 32:
                raise ValueError("Invalid content SHA-256")
            # Reject a different archive before writing or listing its contents.
            end = self.stream.seek(0, os.SEEK_END)
            if end < 32:
                raise ValueError("Truncated NOP checksum")
            self.stream.seek(end - 32)
            if not hmac.compare_digest(expected, _read(self.stream, 32)):
                raise ValueError("Archive differs from the expected NOP content SHA-256")
            self.stream.seek(0)
        self.selected_target = staged
        # Even unselected files populate history and contribute to the digest.
        root = None if self.only else staged
        if self.metadata(len(MAGIC)) != MAGIC:
            raise ValueError("Unknown NOP format or version")
        root_kind = self.metadata(1)
        self.meter = meter
        if root_kind == b"F":
            self.file(root, "")
        elif root_kind == b"D":
            if meter:
                # Trees have no aggregate decoded size. Count encoded content
                # after each block/entry, excluding the checksum and any seal.
                start = self.stream.tell()
                if expected is None:
                    end = self.stream.seek(0, os.SEEK_END)
                    self.stream.seek(start)
                self.count_encoded = True
                meter.start("extract", max(0, end - 32 - start))
            # ExitStack joins writers even on cancellation, before staging cleanup.
            with contextlib.ExitStack() as resources:
                if (sys.platform in ("win32", "darwin") and root is not None and type(self) is _Reader
                        and self.on_entry is None and self.on_block is None):
                    self._restore = resources
                if (type(self) is _Reader and not self.only and not self.on_entry
                        and not self.on_block and self.block_counts is None
                        and (os.name != "nt" or root is None)):
                    self._parallel = _OrderedRestore(resources, self.digest, meter)
                    self.digest = self._parallel
                try:
                    self.directory(root, 0, "")
                    if self._parallel:
                        self._parallel.finish()
                finally:
                    if self._parallel:
                        self.digest = self._parallel.hash
                        self._parallel = None
                    self._restore = self._pool = self._batch = None
        else:
            raise ValueError("Unknown archive root type")
        if not hmac.compare_digest(_read(self.stream, 32), self.digest.digest()):
            raise ValueError("Archive content checksum mismatch")
        if expected is not None and not hmac.compare_digest(expected, self.digest.digest()):
            raise ValueError("Archive differs from the expected NOP content SHA-256")
        if self.stream.read(1):
            raise ValueError("Unexpected data after NOP checksum")


def _check_wire_size(size, max_bytes, max_entries):
    # Names, type/length fields, one possible short block per entry, and
    # the extra headers for complete blocks. Root + digest cost at most 46.
    limit = 46 + 270 * max_entries + max_bytes + 5 * (max_bytes // BLOCK)
    if max_bytes < 0 or max_entries < 1 or not 39 <= size <= limit:
        raise ValueError("Invalid physical archive size or extraction limits")


class _WireReader(_Reader):
    """Verify logical content while fingerprinting the actual encoded stream."""

    def __init__(self, stream, max_bytes, max_entries, visit=None):
        super().__init__(stream, max_bytes, max_entries, on_block=self.block)
        self.visit = visit
        self.wire = hashlib.sha256()

    def observe(self, data, payload=False):
        self.wire.update(data)
        if self.visit is not None:
            self.visit(data, payload)

    def metadata(self, size):
        data = super().metadata(size)
        self.observe(data)
        return data

    def entry_kind(self):
        tag = super().entry_kind()
        self.observe(tag)
        return tag

    def solid(self):
        header, payload, entries = _read_solid(self.stream, self.remaining_entries, self.remaining_bytes)
        self.observe(header)
        self.observe(payload, True)
        return entries

    def whole_frame(self, kind, payload, size):
        self.observe(BLOCK_HEADER.pack(kind, len(payload)))
        self.observe(payload, True)

    def block(self, kind, payload, data):
        if self.solid_data is not None or kind in nop_whole.KINDS:
            return
        self.observe(BLOCK_HEADER.pack(kind, len(payload)))
        self.observe(payload, True)

    def scan(self, expected_sha256=None):
        try:
            self.archive(None, expected_sha256=expected_sha256)
            self.observe(self.digest.digest())
            return self.wire.digest(), self.digest.hexdigest()
        finally:
            self.on_block = None


def unpack(src, dst, *, max_bytes=DEFAULT_MAX_BYTES, max_entries=DEFAULT_MAX_ENTRIES,
           only=None, expected_sha256=None, password=None, progress=None):
    """Verify the archive, restoring the root or one exact member to a new path."""
    if only is not None:
        only = os.fspath(only).replace("\\", "/").removesuffix("/")
        if only == ".":
            only = None
        else:
            for component in only.split("/"):
                _checked_name(component)
    src = Path(src).absolute()
    dst = _destination(dst)
    meter = _Meter(progress) if progress is not None else None
    with tempfile.TemporaryDirectory(prefix=".nop-", dir=dst.parent) as stage:
        staged = Path(stage) / "result"
        with open_content(src, password) as stream:
            reader = _Reader(stream, max_bytes, max_entries, only=only)
            reader.archive(staged, expected_sha256=expected_sha256, meter=meter)
        if only and not staged.exists():
            raise ValueError(f"Arşivde bu yol bulunamadı: {only}")
        if meter:
            meter.start("finish")
        _publish(staged, dst)
    if meter:
        meter.start("done")


def verify(src, *, max_bytes=DEFAULT_MAX_BYTES, max_entries=DEFAULT_MAX_ENTRIES, on_entry=None,
           stats=False, expected_sha256=None, password=None, _meter=None):
    """Decode without writing. Optionally visit (relative name, size or None).

    Entries are visited in stream order. With stats=True return verified sizes
    and block counts by method. Limits apply to all logical bytes and entries.
    """
    with open_content(src, password) as stream:
        reader = _Reader(stream, max_bytes, max_entries, on_entry, stats=stats,
                         on_block=_meter.verified if _meter else None)
        reader.archive(None, expected_sha256=expected_sha256)
        if stats:
            return {"source_bytes": max_bytes - reader.remaining_bytes,
                    "archive_bytes": os.fstat(stream.fileno()).st_size, "blocks": reader.block_counts,
                    "sha256": reader.digest.hexdigest()}
