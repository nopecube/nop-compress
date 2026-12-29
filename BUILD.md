# Building and testing

These instructions apply to the [open-source core and CLI](README.md#source-code). For the Microsoft Store app or prebuilt packages, see [Downloads](README.md#downloads).

For the source that corresponds to the [1.8.16 release](CHANGELOG.md), start with a fresh checkout of the release tag. The public source tree builds the CLI. The desktop interface ships in the Windows and macOS downloads.

```sh
git clone --branch v1.8.16 --depth 1 https://github.com/nopecube/nop-compress.git
cd nop-compress
```

Use CPython 3.12. The standard library is enough for the unencrypted example below. Installing the optional crypto dependency also enables password protection. The example uses the included format specification.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-crypto.txt
python nop.py --version
python nop.py --help
python nop.py compress FORMAT.md -o example.nop --verify
python nop.py test example.nop
python nop.py extract example.nop -o restored.md
python -B -m unittest discover -v
```

On Windows, activate the environment in PowerShell with `.venv\Scripts\Activate.ps1`.
With Python on PATH, `.\nop.cmd --help` runs the same CLI.
PyCryptodomex is needed for encrypted archives. System libarchive is required
for 7z and certain other external archive formats. RAR creation requires the
separately installed RAR command-line tool.

## Try Hybrid

For the [prebuilt packages](README.md#downloads), follow the [first archive guide](README.md#first-archive). For a source build, run these commands in the checkout after activating the environment. Replace `Project` with your own folder. Use new output paths outside it. A folder archive contains the files inside the folder, so a file named `Project/report.pdf` becomes `Restored/report.pdf`.

```sh
python nop.py c Project -m hybrid --verify -o Project.nop
python nop.py l Project.nop --stats
python nop.py t Project.nop
python nop.py x Project.nop -o Restored
```

The `--verify` option reads the archive back after creation. The `t` command lets you check it again after a transfer. Compare the restored files with your originals before removing anything. Omit `-m` for Balanced, or try `-m fast` and `-m max` with different output names to compare speed and size.

### Share an archive

If the recipient has an older NOP installation, create a separate **unencrypted** archive with `--compatible`. This disables newer encoding methods and cannot be combined with `--encrypt`. If the recipient has no NOP reader, choose ZIP. Use only the command that fits the transfer.

```sh
python nop.py c Project --compatible --verify -o Shared.nop
python nop.py c Project --format zip --verify -o Shared.zip
```

Test the archive with the recipient's reader before relying on it. To open a file made with a newer codec, use a build with the [required decoder](FORMAT.md) or ask the sender to recreate it with compatible settings. Changing the filename extension does not convert an archive.

## Optional native acceleration

Install a C and C++ compiler, Python development headers, and on macOS the
Xcode command-line tools. The Brunsli build also needs zlib and liblzma
headers and libraries on macOS. Run these commands in a Unix shell on macOS or Linux.

```sh
python -m pip install -r requirements-build.txt
python installer/build-numeric.py --output-dir .
python installer/build-brunsli.py --output-dir .
python installer/build-fast-lzma2.py --output-dir .
python -B -m unittest discover -v
```

These commands place platform-specific modules beside the Python files.
The codec builds verify pinned source archives in `installer/third_party`.
Use a fresh source checkout or remove previously built modules before
rebuilding. Set `MACOSX_DEPLOYMENT_TARGET` if the default of 26.0 is unsuitable.
The Brunsli build supports macOS and Linux. Its Windows cross-build option
requires Windows x64 CPython 3.12 and Zig. The [Windows package checks](BENCHMARKS.md#windows-release-validation)
cover the distributed executables. Building native Windows modules directly
from this source checkout remains unverified. Native acceleration is optional
and availability depends on platform and compiler support.

### Check the native codecs

The Brunsli build also provides the JPEG, ICU and TrueType extension. From the same environment, confirm that the module loads and run the focused tests.

```sh
python -c "import nop_repack_native as codec; print(codec.__file__)"
python -B -m unittest -v test_nop_dct test_nop_progressive test_nop_icu_planes test_nop_font_decode
```

Check the reported module path and any skipped tests. A successful Python-only round trip can use fallback methods. Archives that use native-only frames need those decoders for extraction. The [1.8.16 development measurements](BENCHMARKS.md#hybrid-reader-comparison) used an Apple M4 and the native macOS launcher. The Python CLI has a different startup path. See [release package checks](BENCHMARKS.md#release-package-checks) for results from the distributed binaries.

<!-- SPDX-License-Identifier: GPL-3.0-only -->
