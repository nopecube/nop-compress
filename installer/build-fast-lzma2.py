#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Build the pinned Fast-LZMA2 shared library into a package native/ folder."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parents[1]
LOCK_PATH = Path(__file__).with_name("fast-lzma2.lock.json")
LOCK = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
LICENSE_PATH = ROOT / LOCK["license_file"]


def _run(command: list[str], *, cwd: Path | None = None) -> None:
    subprocess.run(command, cwd=cwd, check=True)


def _source_checkout(source: Path | None, scratch: Path) -> Path:
    if source is None:
        archive = ROOT / LOCK["source_archive"]
        actual_hash = hashlib.sha256(archive.read_bytes()).hexdigest()
        if actual_hash != LOCK["source_archive_sha256"]:
            raise RuntimeError(f"Fast-LZMA2 source archive digest mismatch: {actual_hash}")
        source = scratch / "fast-lzma2"
        source.mkdir()
        with tarfile.open(archive, "r:gz") as tar:
            members = tar.getmembers()
            if any(Path(m.name).is_absolute() or ".." in Path(m.name).parts for m in members):
                raise RuntimeError("Fast-LZMA2 source archive contains an unsafe path")
            tar.extractall(source, filter="data")
        (source / ".pinned-commit").write_text(LOCK["commit"], encoding="ascii")
        return _verify_source(source, pinned_archive=True)
    return _verify_source(source, pinned_archive=False)


def _verify_source(source: Path, *, pinned_archive: bool) -> Path:
    source = source.resolve()
    if pinned_archive:
        actual = (source / ".pinned-commit").read_text(encoding="ascii").strip()
    else:
        actual = subprocess.check_output(
            ["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
        if subprocess.run(["git", "-C", str(source), "diff", "--quiet", "HEAD", "--"],
                          check=False).returncode != 0:
            raise RuntimeError("Fast-LZMA2 source checkout has modified tracked files")
        tracked = set(subprocess.check_output(
            ["git", "-C", str(source), "ls-tree", "-r", "--name-only", actual],
            text=True).splitlines())
        for path in source.iterdir():
            if path.is_file() and path.suffix in (".c", ".h", ".S") and path.name not in tracked:
                raise RuntimeError(f"untracked Fast-LZMA2 build source: {path.name}")
    if actual != LOCK["commit"]:
        raise RuntimeError(f"Fast-LZMA2 source revision mismatch: {actual}")
    license_hash = hashlib.sha256((source / "LICENSE").read_bytes()).hexdigest()
    expected_hash = LOCK["source_sha256"]["LICENSE"]
    if license_hash != expected_hash:
        raise RuntimeError(f"Fast-LZMA2 license digest mismatch: {license_hash}")
    return source


def _target(windows: bool = False) -> tuple[str, str, str]:
    if windows:
        return "windows", "libfast-lzma2.dll", "-shared"
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system == "darwin":
        return "darwin", "libfast-lzma2.dylib", "-dynamiclib"
    if system == "linux":
        return "linux", "libfast-lzma2.so", "-shared"
    if system == "windows":
        return "windows", "libfast-lzma2.dll", "-shared"
    raise RuntimeError(f"unsupported Fast-LZMA2 build platform: {system}/{machine}")


def build(source: Path | None, output_dir: Path, compiler: str | None = None,
          zig: Path | None = None) -> Path:
    target, filename, link_mode = _target(windows=zig is not None)
    cc = ([str(zig.resolve(strict=True)), "cc"] if zig else
          [compiler or os.environ.get("CC") or "cc"])
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nop-fast-lzma2-") as temp:
        checkout = _source_checkout(source, Path(temp))
        sources = sorted(path for path in checkout.glob("*.c") if path.is_file())
        if not sources:
            raise RuntimeError("pinned Fast-LZMA2 checkout has no C sources")
        if target == "windows":
            command = cc + ["-O2", "-s", link_mode, "-DFL2_DLL_EXPORT=1"]
            if zig:
                command.extend(("-target", "x86_64-windows-gnu"))
        else:
            command = cc + ["-O2", "-fPIC", "-pthread", link_mode]
        # Keep the portable C decoder on every target. The vendor .S file is
        # MASM-style and is not accepted by the GNU or Apple assemblers used
        # by the desktop build matrix. NOP reads frames through Python liblzma.
        command.extend(("-I", str(checkout)))
        command.extend(str(path) for path in sources)
        if target == "darwin":
            command.extend(("-mmacosx-version-min=26.0",
                            "-Wl,-install_name,@rpath/libfast-lzma2.dylib"))
        output = output_dir / filename
        command.extend(("-o", str(output)))
        _run(command)

    import ctypes
    library = ctypes.CDLL(str(output))
    for symbol in ("FL2_createCCtxMt", "FL2_compressCCtx", "FL2_freeCCtx"):
        getattr(library, symbol)
    shutil.copyfile(LICENSE_PATH, output_dir / "FAST-LZMA2-LICENSE.txt")
    manifest = {
        "name": LOCK["name"],
        "version": LOCK["tag"],
        "commit": LOCK["commit"],
        "license": LOCK["license"],
        "platform": f"{target}-{platform.machine().lower()}",
        "library": filename,
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
    }
    (output_dir / "fast-lzma2-build.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path,
                        help="existing Fast-LZMA2 checkout at the pinned commit")
    parser.add_argument("--output-dir", type=Path, required=True,
                        help="package native/ directory to receive the library")
    parser.add_argument("--compiler", help="C compiler (defaults to CC or platform compiler)")
    parser.add_argument("--zig", type=Path,
                        help="zig executable for a Windows x64 GNU DLL cross-build")
    args = parser.parse_args()
    try:
        built = build(args.source, args.output_dir, args.compiler, args.zig)
    except (OSError, subprocess.CalledProcessError, RuntimeError) as exc:
        print(f"Fast-LZMA2 build failed: {exc}", file=sys.stderr)
        return 2
    print(built)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
