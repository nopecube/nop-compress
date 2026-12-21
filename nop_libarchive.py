# SPDX-License-Identifier: GPL-3.0-only
"""Optional, system libarchive bridge. Only ordinary member streams cross this API."""
import ctypes as C
from functools import lru_cache
import os
import sys


_P = C.c_void_p
_I = C.c_int
_S = C.c_char_p
_WRITE = C.CFUNCTYPE(C.c_ssize_t, _P, _P, _P, C.c_size_t)
_REG, _DIR = 0o100000, 0o040000
_ZSTD = 14


@lru_cache(maxsize=1)
def _system():
    """Use OS libraries only. Do not look for DLLs beside an input file."""
    try:
        if os.name == "nt":
            system = C.create_unicode_buffer(32768)
            n = C.windll.kernel32.GetSystemDirectoryW(system, len(system))
            if not 0 < n < len(system):
                raise OSError("Cannot locate Windows system folder")
            return C.CDLL(os.path.join(system.value, "archiveint.dll"), winmode=0x800)
        if sys.platform == "darwin":
            return C.CDLL("/usr/lib/libarchive.2.dylib")
        # Match trusted Linux distribution locations, including multiarch.
        for prefix in ("/usr/lib", "/usr/lib64", "/lib", "/lib64"):
            for arch in ("", "x86_64-linux-gnu", "aarch64-linux-gnu"):
                path = os.path.join(prefix, arch, "libarchive.so.13")
                if os.path.isfile(path):
                    return C.CDLL(path)
        raise OSError("libarchive.so.13 missing")
    except OSError as exc:
        raise ValueError("This archive format requires the system libarchive library.") from exc


def _bind(lib, name, result, *args):
    try:
        fn = getattr(lib, "archive_" + name)
    except AttributeError as exc:
        raise ValueError("This system libarchive does not support the requested format.") from exc
    fn.restype = result
    fn.argtypes = args
    return fn


def _check(lib, handle, status):
    # Negative return values include warnings; never treat those as success.
    if status != 0:
        error = lib.archive_error_string(handle)
        message = error[:256].decode("utf-8", "replace") if error else "Invalid archive"
        raise ValueError("libarchive: " + message)


@lru_cache(maxsize=1)
def _reader():
    lib = _system()
    _bind(lib, "error_string", _S, _P)
    _bind(lib, "read_new", _P)
    _bind(lib, "read_next_header", _I, _P, C.POINTER(_P))
    _bind(lib, "read_data", C.c_ssize_t, _P, _P, C.c_size_t)
    _bind(lib, "read_open_fd", _I, _P, _I, C.c_size_t)
    _bind(lib, "filter_code", _I, _P, _I)
    for key in ("filter_count", "read_has_encrypted_entries", "read_free", "read_close",
                "entry_size_is_set", "entry_is_encrypted"):
        _bind(lib, key, _I, _P)
    _bind(lib, "entry_filetype", C.c_ushort if os.name == "nt" or sys.platform == "darwin" else C.c_uint, _P)
    _bind(lib, "entry_size", C.c_int64, _P)
    _bind(lib, "entry_pathname_utf8", _S, _P)
    for key in ("entry_symlink", "entry_hardlink", "entry_symlink_w", "entry_hardlink_w"):
        _bind(lib, key, _P, _P)
    if os.name == "nt":
        _bind(lib, "entry_pathname_w", C.c_wchar_p, _P)
    return lib


def _chunks(lib, handle, buf, size):
    while True:
        count = lib.archive_read_data(handle, buf, len(buf))
        if count < 0:
            _check(lib, handle, count)
        if not count:
            if size:
                raise ValueError("Incomplete archive member")
            break
        if count > min(size, len(buf)):
            raise ValueError("Unexpected archive member size")
        size -= count
        yield C.string_at(buf, count)


def read(stream, fmt):
    """Yield (path, is_directory, size, chunks). Consume each before advancing."""
    if fmt not in ("7z", "rar", "tar.zst"):
        raise ValueError("Unsupported archive format")
    if isinstance(stream, (str, bytes, os.PathLike)):
        with open(stream, "rb", buffering=0) as opened:
            yield from read(opened, fmt)
        return
    lib = _reader()
    handle = lib.archive_read_new()
    if not handle:
        raise MemoryError
    try:
        if fmt == "rar":
            position = stream.tell()
            stream.seek(0)
            version = "rar5" if stream.read(8) == b"Rar!\x1a\x07\x01\x00" else "rar"
            stream.seek(position)
        else:
            version = "7zip" if fmt == "7z" else "tar"
        enable = _bind(lib, "read_support_format_" + version, _I, _P)
        _check(lib, handle, enable(handle))
        if fmt == "tar.zst":
            option = _bind(lib, "read_set_format_option", _I, _P, _S, _S, _S)
            _check(lib, handle, option(handle, b"tar", b"hdrcharset", b"UTF-8"))
            # Without native zstd support libarchive returns ARCHIVE_WARN.
            # Refuse that fallback before opening input (it runs a program).
            enable = _bind(lib, "read_support_filter_zstd", _I, _P)
            _check(lib, handle, enable(handle))
        # Read from the same descriptor whose identity the caller pins and
        # rechecks. Reopening a pathname here could make validation consume a
        # different file during a concurrent replacement.
        stream.seek(0)
        os.lseek(stream.fileno(), 0, os.SEEK_SET)
        rc = lib.archive_read_open_fd(handle, stream.fileno(), 65536)
        _check(lib, handle, rc)
        if fmt == "tar.zst" and (lib.archive_filter_code(handle, 0) != _ZSTD
                                 or lib.archive_filter_count(handle) != 2):
            raise ValueError("Expected a Zstandard compressed TAR")
        buf = C.create_string_buffer(256 * 1024)
        entry = _P()
        while True:
            rc = lib.archive_read_next_header(handle, C.byref(entry))
            if rc == 1:  # ARCHIVE_EOF
                break
            _check(lib, handle, rc)
            if lib.archive_entry_is_encrypted(entry):
                raise ValueError("Encrypted RAR and 7z are not supported")
            kind = lib.archive_entry_filetype(entry)
            if (kind not in (_REG, _DIR) or lib.archive_entry_hardlink(entry)
                    or lib.archive_entry_symlink(entry) or lib.archive_entry_hardlink_w(entry)
                    or lib.archive_entry_symlink_w(entry)):
                raise ValueError("Archive links and special files are not supported")
            size = lib.archive_entry_size(entry)
            directory = kind == _DIR
            if ((not directory and not lib.archive_entry_size_is_set(entry))
                    or size < 0 or (directory and size)):
                raise ValueError("Invalid archive member size")
            name = lib.archive_entry_pathname_w(entry) if os.name == "nt" else None
            if name is None:
                raw = lib.archive_entry_pathname_utf8(entry)
                if not raw:
                    raise ValueError("Cannot decode the archive member name")
                name = raw.decode("utf-8")
            if fmt != "7z" and sys.platform == "darwin":
                import unicodedata
                name = unicodedata.normalize("NFC", name)
            if directory:
                yield name, True, 0, ()
                continue
            chunks = _chunks(lib, handle, buf, size)
            try:
                yield name, directory, size, chunks
            finally:
                chunks.close()  # Do not let callers retain a freed native handle.
        if lib.archive_read_has_encrypted_entries(handle) > 0:
            raise ValueError("Encrypted RAR and 7z are not supported")
        _check(lib, handle, lib.archive_read_close(handle))
    finally:
        lib.archive_read_free(handle)


@lru_cache(maxsize=1)
def _writer():
    lib = _system()
    _bind(lib, "error_string", _S, _P)
    _bind(lib, "write_new", _P)
    _bind(lib, "entry_new", _P)
    _bind(lib, "entry_free", None, _P)
    _bind(lib, "entry_set_filetype", None, _P, C.c_uint)
    _bind(lib, "entry_set_perm", None, _P, C.c_uint)
    _bind(lib, "entry_set_size", None, _P, C.c_int64)
    _bind(lib, "entry_copy_pathname_w", None, _P, C.c_wchar_p)
    _bind(lib, "write_set_format_option", _I, _P, _S, _S, _S)
    _bind(lib, "write_set_bytes_in_last_block", _I, _P, _I)
    _bind(lib, "write_open", _I, _P, _P, _P, _WRITE, _P)
    _bind(lib, "write_header", _I, _P, _P)
    _bind(lib, "write_data", C.c_ssize_t, _P, _S, C.c_size_t)
    for key in ("write_free", "write_close", "write_finish_entry", "write_set_format_7zip"):
        _bind(lib, key, _I, _P)
    return lib


def write7(path, entries, mode):
    """Write LZMA2 to a new scratch file. Caller owns cleanup and publication."""
    lib = _writer()
    levels = {"fast": b"1", "balanced": b"5", "smart": b"3", "max": b"9"}
    level = levels[mode]
    with open(path, "xb") as out:
        # Keep Windows CRT file descriptors on the Python side.
        @_WRITE
        def write(_archive, _client, data, size):
            try:
                return out.write(C.string_at(data, size))
            except BaseException:
                return -1  # Exceptions cannot cross a C callback.

        handle = lib.archive_write_new()
        if not handle:
            raise MemoryError
        try:
            _check(lib, handle, lib.archive_write_set_format_7zip(handle))
            for key, value in ((b"compression", b"lzma2"), (b"compression-level", level)):
                _check(lib, handle, lib.archive_write_set_format_option(handle, None, key, value))
            _check(lib, handle, lib.archive_write_set_bytes_in_last_block(handle, 1))
            _check(lib, handle, lib.archive_write_open(handle, None, None, write, None))
            for name, directory, size, chunks in entries:
                if "\0" in name or not 0 <= size < (1 << 63) or (directory and size):
                    raise ValueError("Invalid 7z member")
                # The macOS reader normalizes UTF-16 names before its public
                # getters. A matching readback cannot prove the stored spelling.
                # Fail closed until an independent exact-name verifier exists.
                if sys.platform == "darwin" and not name.isascii():
                    raise ValueError("7z filename cannot be verified exactly on macOS: "
                                     + ascii(name) + ". Use NOP or ZIP instead.")
                entry = lib.archive_entry_new()
                if not entry:
                    raise MemoryError
                try:
                    lib.archive_entry_copy_pathname_w(entry, name)
                    lib.archive_entry_set_filetype(entry, _DIR if directory else _REG)
                    lib.archive_entry_set_perm(entry, 0o755 if directory else 0o644)
                    lib.archive_entry_set_size(entry, size)
                    _check(lib, handle, lib.archive_write_header(handle, entry))
                    for chunk in chunks:
                        if len(chunk) > size:
                            raise ValueError("Unexpected 7z member size")
                        count = lib.archive_write_data(handle, chunk, len(chunk))
                        if count != len(chunk):
                            _check(lib, handle, -1)
                        size -= count
                    if size:
                        raise ValueError("Incomplete 7z member")
                    _check(lib, handle, lib.archive_write_finish_entry(handle))
                finally:
                    lib.archive_entry_free(entry)
            _check(lib, handle, lib.archive_write_close(handle))
        finally:
            lib.archive_write_free(handle)
