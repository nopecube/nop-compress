# Building and testing

Use CPython 3.12. The Python implementation runs from the source directory. The example uses the included format specification.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-crypto.txt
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
The Brunsli build supports macOS and Linux; its Windows cross-build option
requires Windows x64 CPython 3.12 and Zig. Native Windows builds have not
been verified for this source distribution. Native acceleration is optional
and availability depends on platform and compiler support.

<!-- SPDX-License-Identifier: GPL-3.0-only -->
