#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Build the pinned Brunsli JPEG codec as a self-contained Python extension."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parents[1]
LOCK_PATH = ROOT / "installer" / "third_party" / "brunsli" / "lock.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _extract_pinned_source(destination: Path, lock: dict) -> Path:
    archive = ROOT / lock["source_archive"]
    if _sha256(archive) != lock["source_archive_sha256"]:
        raise RuntimeError("Brunsli source archive SHA-256 mismatch")
    destination.mkdir()
    with tarfile.open(archive, "r:gz") as source:
        members = source.getmembers()
        for member in members:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or not (member.isdir() or member.isfile()):
                raise RuntimeError(f"unsafe Brunsli source archive member: {member.name}")
        source.extractall(destination, filter="data")
    for path, expected in lock["source_sha256"].items():
        actual = _sha256(destination / path)
        if actual != expected:
            raise RuntimeError(f"Brunsli source file hash mismatch: {path}")
    patch = ROOT / lock["source_patch"]["patch_file"]
    if _sha256(patch) != lock["source_patch"]["patch_sha256"]:
        raise RuntimeError("Brunsli bounded-block patch SHA-256 mismatch")
    return destination


def _arm64_jpeg_writer(source: Path, scratch: Path) -> Path:
    """Specialize only the sequential block call in a temporary, verified source copy."""
    text = source.read_text(encoding="utf-8")
    declaration = "bool EncodeDCTBlockSequential("
    call = "ok = EncodeDCTBlockSequential("
    if text.count(declaration) != 1 or text.count(call) != 1:
        raise RuntimeError("unexpected Brunsli JPEG writer layout")
    # Let the compiler select the target even when cross-compiling on an arm64 host.
    guard = "#if defined(__aarch64__) && defined(__ARM_NEON) && !defined(__AARCH64EB__)"
    text = f"{guard}\n#include <arm_neon.h>\n#endif\n" + text
    text = text.replace(declaration, f'{guard}\n#include "nop_jpeg_writer.h"\n'
                        '#else\n#define NopDCTBlock EncodeDCTBlockSequential\n#endif\n'
                        + declaration)
    generated = scratch / "nop_jpeg_writer.cc"
    generated.write_text(text.replace(call, "ok = NopDCTBlock("), encoding="utf-8")
    return generated


def _compile_source(compiler: list[str], flags: list[str], source: Path, output: Path,
                    *, windows: bool) -> None:
    # Zig can rewrite Windows path separators before expanding __FILE__. Give
    # it only the source basename so neither spelling can disclose a profile.
    cwd = source.parent if windows else None
    filename = source.name if windows else str(source)
    if windows:
        # Zig emits CodeView paths into intermediate COFF objects by default.
        flags = [*flags, "-g0"]
    subprocess.run(compiler + flags + ["-c", filename, "-o", str(output)],
                   cwd=cwd, check=True)


def _compile_objects(source_root: Path, scratch: Path, cc: list[str], cxx: list[str],
                     common_flags: list[str], *, windows: bool) -> list[Path]:
    brunsli = source_root / "brunsli" / "c"
    brotli = source_root / "brotli" / "c"
    sources = sorted([*brunsli.glob("common/*.cc"), *brunsli.glob("dec/*.cc"),
                      *brunsli.glob("enc/*.cc"), *brotli.glob("common/*.c"),
                      *brotli.glob("dec/*.c"), *brotli.glob("enc/*.c")])
    # These two optional C entrypoint wrappers only add exported symbols and
    # require CMake's generated brunsli_export.h. The binding calls the lower
    # level C++ API directly, so compiling them is unnecessary.
    sources = [source for source in sources if not (
        source.parent.name == "dec" and source.name == "decode.cc" or
        source.parent.name == "enc" and source.name == "encode.cc")]
    if not sources:
        raise RuntimeError("pinned archive has no Brunsli/Brotli core sources")
    includes = ["-I", str(brunsli / "include"), "-I", str(brotli / "include")]
    objects: list[Path] = []
    for index, source in enumerate(sources):
        object_path = scratch / f"codec-{index:03d}.o"
        compiler = cxx if source.suffix == ".cc" else cc
        flags = common_flags + includes
        if source.name == "jpeg_data_writer.cc":
            flags += ["-I", str(source.parent), "-I", str(ROOT)]
            source = _arm64_jpeg_writer(source, scratch)
        if not windows:
            flags += ["-fPIC"]
        if source.suffix == ".cc":
            flags += ["-std=c++17"]
        else:
            flags += ["-std=c99", "-DBROTLI_BUILD_PORTABLE"]
        _compile_source(compiler, flags, source, object_path, windows=windows)
        objects.append(object_path)
    return objects


def build(output_dir: Path, zig: Path | None = None) -> Path:
    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    is_windows = zig is not None
    system = platform.system().lower()
    if is_windows:
        if sys.version_info[:2] != (3, 12) or sysconfig.get_platform() != "win-amd64":
            raise RuntimeError("--zig builds require CPython 3.12 Windows x64")
        zig = zig.resolve(strict=True)
        cc = [str(zig), "cc", "-target", "x86_64-windows-gnu"]
        cxx = [str(zig), "c++", "-target", "x86_64-windows-gnu"]
        python_lib = (Path(sys.base_prefix) / "libs" / "python312.lib").resolve(strict=True)
        module_name = "nop_repack_native.pyd"
        link_args = ["-shared", "-s"]
        link_inputs = [str(python_lib)]
        common_target = []
        target_name = "windows-x86_64-gnu"
    else:
        if system not in ("darwin", "linux"):
            raise RuntimeError(f"unsupported Brunsli build platform: {system}")
        cc = [os.environ.get("CC", "cc")]
        cxx = [os.environ.get("CXX", "c++")]
        module_name = "nop_repack_native.so"
        link_inputs = []
        if system == "darwin":
            deployment = os.environ.get("MACOSX_DEPLOYMENT_TARGET", "26.0")
            common_target = [f"-mmacosx-version-min={deployment}"]
            link_args = ["-bundle", "-undefined", "dynamic_lookup", *common_target]
            target_name = f"darwin-{platform.machine().lower()}-macos{deployment}"
        else:
            common_target = []
            link_args = ["-shared"]
            target_name = f"linux-{platform.machine().lower()}"

    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / module_name
    if output.exists():
        raise RuntimeError(f"refusing to overwrite existing module: {output}")
    with tempfile.TemporaryDirectory(prefix="nop-brunsli-build-") as temp_name:
        temp = Path(temp_name)
        source_root = _extract_pinned_source(temp / "source", lock)
        scratch = temp / "objects"
        scratch.mkdir()
        optimization = ["-O3", "-flto=thin"] if not is_windows and system == "darwin" else ["-O2"]
        common_flags = [*optimization, "-DNDEBUG", *common_target]
        # Remap headers as well as primary sources. On Windows the compiler
        # may use native or forward slashes when expanding a file macro.
        for path, replacement in ((ROOT, "."), (temp, "build")):
            for prefix in dict.fromkeys((str(path), path.as_posix())):
                common_flags.append(f"-ffile-prefix-map={prefix}={replacement}")
        if not is_windows:
            common_flags.append("-fPIC")
        objects = _compile_objects(source_root, scratch, cc, cxx, common_flags,
                                   windows=is_windows)
        if not is_windows and system == "darwin":
            font_object = scratch / "nop_font_decode.o"
            subprocess.run(cxx + common_flags + [
                "-std=c++17", "-I", str(source_root / "brotli" / "c" / "include"),
                "-c", str(ROOT / "nop_font_decode.cc"), "-o", str(font_object),
            ], check=True)
            objects.append(font_object)
            link_inputs.extend(["-llzma", "-lz"])
        cython_cpp = scratch / "nop_repack_native.cpp"
        subprocess.run([
            sys.executable, "-I", "-m", "cython", "-3", "--cplus", "--no-docstrings",
            "-X", "annotation_typing=False,infer_types=False,emit_code_comments=False",
            "-o", str(cython_cpp), str(ROOT / "nop_repack_native.pyx"),
        ], check=True)
        bridge_object = scratch / "nop_brunsli_bridge.o"
        binding_object = scratch / "nop_repack_native.o"
        py_include = sysconfig.get_path("include")
        strips_object = scratch / "nop_jpeg_strips.o"
        lanes_object = scratch / "nop_lanes.o"
        planes_object = scratch / "nop_icu_planes.o"
        objects.extend((lanes_object, planes_object))
        for source, target, compiler, extra in (
            (ROOT / "nop_icu_planes.cc", planes_object, cxx, ["-std=c++17"]),
            (ROOT / "nop_lanes.c", lanes_object, cc, ["-std=c99"]),
            (ROOT / "nop_jpeg_strips.cc", strips_object, cxx, ["-std=c++17"]),
            (ROOT / "nop_brunsli_bridge.cc", bridge_object, cxx, ["-std=c++17"]),
            (cython_cpp, binding_object, cxx, ["-std=c++17", "-I", py_include]),
        ):
            _compile_source(compiler, common_flags + extra + [
                "-I", str(ROOT), "-I", str(source_root / "brunsli" / "c" / "include"),
                "-I", str(source_root / "brotli" / "c" / "include"),
            ], source, target, windows=is_windows)
        subprocess.run(cxx + common_flags + link_args + [
            "-o", str(output), str(binding_object), str(bridge_object), str(strips_object),
            *(str(path) for path in objects), *link_inputs,
        ], check=True)
        if not is_windows and system == "darwin":
            # The native CLI uses these bounded codec entry points before starting CPython.
            decoder = output_dir / "libnop-jpeg.dylib"
            subprocess.run(cxx + common_flags + [
                "-dynamiclib", "-Wl,-install_name,@rpath/libnop-jpeg.dylib",
                "-Wl,-dead_strip,-exported_symbol,_nr_decode,-exported_symbol,_nr_free,-exported_symbol,_nr_encode_auto,-exported_symbol,_nr_encode_dct",
                "-Wl,-exported_symbol,_nr_encode_dct_record",
                "-Wl,-exported_symbol,_nop_lanes_encode,-exported_symbol,_nop_lanes_decode",
                "-Wl,-exported_symbol,_nop_planes_encode,-exported_symbol,_nop_planes_decode",
                "-Wl,-exported_symbol,_nop_planes_quick,-exported_symbol,_nop_lanes_quick",
                "-Wl,-exported_symbol,_nop_lanes_hybrid,-exported_symbol,_nop_planes_hybrid",
                "-Wl,-exported_symbol,_nop_font_decode,-exported_symbol,_nop_font_quick",
                "-Wl,-exported_symbol,_nop_font_hybrid", "-llzma", "-lz",
                "-o", str(decoder), str(bridge_object), str(strips_object), *map(str, objects),
            ], check=True)

    for source_name, destination_name in (
        ("brunsli.LICENSE", "BRUNSLI-LICENSE.txt"),
        ("brotli.LICENSE", "BROTLI-LICENSE.txt"),
    ):
        source_license = ROOT / "installer" / "third_party" / "brunsli" / source_name
        expected_license = lock["source_sha256"][
            "brunsli/LICENSE" if source_name == "brunsli.LICENSE" else "brotli/LICENSE"]
        if _sha256(source_license) != expected_license:
            raise RuntimeError(f"Brunsli dependency license hash mismatch: {source_name}")
        shutil.copyfile(source_license, output_dir / destination_name)
    manifest = {
        "name": lock["name"], "version": lock["tag"],
        "commit": lock["commit"], "brotli_commit": lock["brotli_commit"],
        "license": "MIT (Brunsli and Brotli)", "platform": target_name,
        "module": module_name, "module_sha256": _sha256(output),
        "source_archive_sha256": lock["source_archive_sha256"],
    }
    (output_dir / "brunsli-build.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True,
                        help="fresh package stage/native directory")
    parser.add_argument("--zig", type=Path,
                        help="Zig compiler for Windows x64 GNU extension builds")
    args = parser.parse_args()
    try:
        print(build(args.output_dir, args.zig))
    except (OSError, subprocess.CalledProcessError, RuntimeError, tarfile.TarError) as exc:
        print(f"Brunsli build failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
