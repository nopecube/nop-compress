# SPDX-License-Identifier: GPL-3.0-only
"""Write standard archives with a separately installed RAR command-line tool."""
import os
from pathlib import Path
import subprocess
import zlib

from nop_archive import _cancel_check, _write_exact


def _program():
    configured = os.environ.get("NOP_RAR")
    if configured:
        path = Path(configured)
        if path.is_absolute() and path.is_file() and os.access(path, os.X_OK):
            return str(path)
        raise ValueError("NOP_RAR must point to the installed RAR executable (absolute path)")
    # Search absolute PATH entries only. Never execute a program from the
    # directory containing an archive or from the temporary input tree.
    dirs = [p for p in os.get_exec_path() if os.path.isabs(p)]
    if os.name == "nt":
        dirs += [str(Path(p) / "WinRAR") for key in ("ProgramFiles", "ProgramFiles(x86)")
                 if (p := os.environ.get(key)) and os.path.isabs(p)]
    name = "rar.exe" if os.name == "nt" else "rar"
    for directory in dirs:
        candidate = Path(directory) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise ValueError("Creating RAR requires the RAR command-line tool. Install RAR or set NOP_RAR to its absolute path.")


def write_rar(path, entries, mode):
    program = _program()
    stage = path.parent / "rar-input"
    stage.mkdir()
    empty = True
    for name, folder, _, reader in entries:
        empty = False
        target = stage / name
        if folder:
            target.mkdir()
        else:
            with target.open("xb") as output:
                for data in reader:
                    _write_exact(output, data)
    if empty:
        # RAR CLI exits with "no files" for an empty root. RAR5 represents it
        # with just the mandatory main and end headers, each prefixed by CRC32.
        with path.open("xb") as output:
            output.write(b"Rar!\x1a\x07\x01\x00")
            for header in (bytes((3, 1, 0, 0)), bytes((3, 5, 4, 0))):
                output.write(zlib.crc32(header).to_bytes(4, "little") + header)
        return
    level = {"fast": 1, "smart": 1, "balanced": 3, "max": 5}[mode]
    args = [program, "a", "-cfg-", "-r", f"-m{level}", "-idq", "-y", "--", str(path), "."]
    with subprocess.Popen(args, cwd=stage, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
        try:
            while True:
                if check := _cancel_check.get():
                    check()
                try:
                    status = process.wait(timeout=.2)
                    break
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if status:
        raise ValueError(f"RAR compression failed (exit code {status})")
