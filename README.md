# NOP Compress 1.8.16

**[Download for Windows, macOS or Linux](#downloads)** · [Create your first archive](#first-archive) · [Release notes](CHANGELOG.md) · [Package tests](BENCHMARKS.md#release-package-checks) · [Source code](#source-code)

**Hybrid** is available in the [1.8.16 GitHub release](https://github.com/nopecube/nop-compress/releases/tag/v1.8.16). Choose it for a folder that mixes documents, photos and fonts. NOP picks a lossless encoding for the data it finds. NOP compresses and extracts files on your computer.

On our 171-file Mac test, Hybrid packed **105.23 MB into 56.89 MB**. It saved 7.71 MB compared with Fast. Maximum saved a further 3.47 MB and took longer to create and extract the archive. [Compare the modes and test conditions](#compression-and-speed).

Developed by **NOPECUBE LLC**, a U.S. company. The [core and CLI](#source-code) are available under [GPL-3.0-only](LICENSE). This repository uses English for its primary documentation. See [translations](docs/translations/README.md) and the [product guide](https://nopecube.com/projects/nop-compress/).

## Downloads

**Windows** · [Get NOP Compress free on Microsoft Store](https://apps.microsoft.com/detail/9N37T48KN454). The Store manages its own updates. If you need Hybrid, check the installed version or choose a 1.8.16 package below.

### GitHub release 1.8.16

Choose the download for your operating system and CPU. The [SHA-256 list][sums] covers all five packages. [Check your download](#check-your-download) before opening it.

| Platform | Download | Included tools |
|:--|:--|:--|
| Windows 11 · x64 | [Setup installer](https://github.com/nopecube/nop-compress/releases/download/v1.8.16/NOP-1.8.16-Windows-x64-Setup.exe) | Desktop app and CLI |
| Windows 11 · x64 | [Portable ZIP](https://github.com/nopecube/nop-compress/releases/download/v1.8.16/NOP-1.8.16-Windows-x64-Desktop.zip) | Desktop app and CLI |
| macOS 26+ · Apple silicon | [Mac ZIP](https://github.com/nopecube/nop-compress/releases/download/v1.8.16/NOP-1.8.16-macOS-arm64.zip) | Desktop app and CLI |
| Ubuntu 24.04 · x86-64 | [Linux x86-64 tar.gz](https://github.com/nopecube/nop-compress/releases/download/v1.8.16/NOP-1.8.16-Linux-x86_64-CLI.tar.gz) | CLI |
| Ubuntu 24.04 · ARM64 | [Linux ARM64 tar.gz](https://github.com/nopecube/nop-compress/releases/download/v1.8.16/NOP-1.8.16-Linux-aarch64-CLI.tar.gz) | CLI |

> [!IMPORTANT]
> **Windows downloads from GitHub only.** The Setup installer and portable launchers use a self-signed certificate. Windows may display an unknown publisher warning. A matching checksum confirms the file contents against the published list. It cannot establish publisher trust. For installation through Microsoft, use the [free Store app](https://apps.microsoft.com/detail/9N37T48KN454).

- **Windows.** Run Setup for a per-user installation or extract the entire portable ZIP to a new folder. Keep the `engine` folder beside `nop.exe` and `nop-cli.exe`. Open `nop.exe` for the desktop app.
- **macOS.** NOPECUBE LLC signed the app with Developer ID and Apple notarized it. Unzip the download and open **NOP.app**. Keep the `nop` link beside the app for Terminal commands.
- **Linux.** Extract the archive for your CPU. Open a terminal in the resulting `NOP` folder and run `./nop --version`. Both packages target Ubuntu 24.04 with glibc 2.39.

[Older downloads · 1.8.7 Beta 1](https://github.com/nopecube/nop-compress/releases/tag/v1.8.7-beta.1) · [Historical benchmarks](BENCHMARKS.md#nop-187-release-measurements)

## First archive

1. **Pick a folder.** Choose a destination outside it. Select the NOP format and **Hybrid** in the desktop app, or use the commands below.
2. **Check the archive.** Run the integrity check after creation and again after transferring the file.
3. **Restore separately.** Extract to a fresh folder and compare the files with your originals. Keep your originals for permissions, extended attributes and other metadata.

For the GitHub packages, open a terminal in the folder containing `nop`. Replace `Project` with your input path. On Windows, use `.\nop-cli.exe` in place of `./nop`.

```sh
./nop --version
./nop c Project -o Project.nop -m hybrid --verify
./nop t Project.nop
./nop x Project.nop -o Restored
```

**Sharing an archive** · Use NOP 1.8.16 on the receiving computer to read all the Hybrid encodings in this release. If someone uses an older NOP reader, [create a compatible unencrypted archive](BUILD.md#share-an-archive). Choose ZIP for recipients who use another archive tool.

### Check your download

Save [SHA256SUMS.txt][sums] alongside your download. Find the line with your exact filename. On macOS and Windows, compare all 64 hexadecimal digits with the output for that file. Uppercase and lowercase letters represent the same digits.

**macOS** · In Terminal, run this in the download directory.

```sh
shasum -a 256 NOP-1.8.16-macOS-arm64.zip
```

**Windows** · In PowerShell, run the line for your download.

```powershell
(Get-FileHash .\NOP-1.8.16-Windows-x64-Setup.exe -Algorithm SHA256).Hash
(Get-FileHash .\NOP-1.8.16-Windows-x64-Desktop.zip -Algorithm SHA256).Hash
```

**Ubuntu** · Look for your package filename followed by `OK`. The command skips files you did not download.

```sh
sha256sum --check --ignore-missing SHA256SUMS.txt
```

## Source code

The NOP core, command-line interface, archive format specification, build helpers and tests are available under the [GNU General Public License, version 3 only](LICENSE) (`GPL-3.0-only`). You can inspect how NOP chooses a codec, build the CLI and check your own round trip.

| Start here | What you can explore |
| --- | --- |
| [CLI](nop.py) · [Archive engine](nop_archive.py) · [Codecs](nop_codec.py) | Pack, verify and restore files |
| [Format specification](FORMAT.md) | Record layouts, version requirements and integrity checks |
| [Build instructions](BUILD.md) · [Archive tests](test_nop_archive.py) | Optional acceleration, encryption and the test suite |
| [Third-party notices](THIRD_PARTY.md) | Upstream code, licenses and local changes |

Use CPython 3.12 in a fresh directory. Check the version before comparing results with the [release notes](CHANGELOG.md).

```sh
git clone --branch v1.8.16 --depth 1 https://github.com/nopecube/nop-compress.git
cd nop-compress
python3 nop.py --version
python3 nop.py compress FORMAT.md -o sample.nop --verify
python3 nop.py test sample.nop
python3 nop.py extract sample.nop -o restored.md
```

Compare `restored.md` with `FORMAT.md`. See the [source guide](BUILD.md#try-hybrid) for a folder example, instructions for sharing with older readers and optional dependencies.

Copyright © NOPECUBE LLC. The GPL-covered materials come without any warranty, to the extent permitted by law. Third-party code retains its own licenses. The desktop interface, brand artwork, existing binary downloads and Microsoft Store package are outside this source release.

## Compression and speed

**[Package checks](BENCHMARKS.md#release-package-checks)** · The Windows CLI and both Ubuntu packages restored all 171 files in a Mac archive. The Mac CLI then restored all 171 files from each Linux archive. Every file matched its original SHA-256 digest. The Linux x86-64 checks used Rosetta in an ARM64 guest.

Choose **Fast** for short jobs, **Hybrid** for a balance of time and space, or **Maximum** for smaller transfers. Balanced remains the CLI default. The [native codecs](BUILD.md#optional-native-acceleration) handle JPEG entropy data, restore ICU tables in parallel and compress TrueType data in separate streams.

The `NJD4` and `NJP1` JPEG frames and ICU `NSI2` layout 3 require version 1.8.13 or later with the relevant native codecs. Earlier frame types remain readable. Use `--compatible` to share unencrypted archives with older installations.

On our **171-file folder**, Hybrid used **56,892,345 bytes**, compared with 56,945,801 for Hybrid 1.8.15 and 53,422,428 for Maximum. Hybrid packed the folder in 0.2437 s and extracted it in 0.1757 s. Fast took 0.1327 s and 0.1571 s, respectively.

These development measurements are medians from 51 Fast and Hybrid folder rounds on one Mac with the native launcher. We measured Maximum and the previous Hybrid build in three complete rounds. Every restored file matched the original by SHA-256. Results from the Python CLI and distributed applications may differ.

[All three workloads and test methods](BENCHMARKS.md#hybrid-reader-comparison) · [Round totals](docs/runtime-rounds.csv) · [Earlier Hybrid results](BENCHMARKS.md#hybrid-decode-comparison) · [Five alternatives](BENCHMARKS.md#source-build-comparison)

## NOP 1.8.7 downloads and benchmarks

The charts below cover the [1.8.7 release measurements](BENCHMARKS.md#nop-187-release-measurements). For 1.8.16, see the [package checks](BENCHMARKS.md#release-package-checks) and [Hybrid comparison](BENCHMARKS.md#hybrid-reader-comparison).

[![NOP Compress by NOPECUBE LLC. NOP 1.8.7 Balanced used 45.8% less space for a 171-file folder. Every file was restored byte for byte.](nop-cover.png)](https://nopecube.com/projects/nop-compress/)

### One folder, six archivers

The same **105,234,120 bytes** went through all six configurations on an Apple M4. NOP Balanced produced the smallest archive. It packed the folder **2.89× as fast as RAR m3** while using **3.99 MB less**. TAR + Zstandard −3 finished first in both directions and used 10.16 MB more than NOP.

[![Archive sizes, packing and extraction times. NOP Balanced produced 57.05 MB in 0.631 s and restored the folder in 0.267 s. TAR plus Zstandard was fastest at 0.111 s and 0.163 s.](nop-chart.png)](BENCHMARKS.md#one-folder-containing-171-files)

In a separate run on the same folder, **Maximum** saved another 2.36 MB. Packing took 3.04 seconds and extraction took 1.02 seconds. For a quick handoff, Balanced kept most of the space savings.

### What changed across 27 inputs?

The same files packed separately tell a different story. NOP led on archive size for **10 of 27** inputs and on packing speed for **17 of 27**. Eight archives grew slightly. The JPEGs accounted for the overall size lead.

[![Six JPEGs totaled 12.59 MB with NOP and 15.24 MB with TAR plus Zstandard. For the other 21 inputs, 7z led at 42.12 MB versus 44.46 MB for NOP.](nop-split.png)](BENCHMARKS.md#the-same-files-in-27-separate-archives)

In the expanded 28-input test, adding a generated set of 40,000 small CSV files changed the ranking again. NOP took 2.403 s to pack and 2.348 s to extract, the quickest totals in that workload.

[Read all three comparisons](BENCHMARKS.md#nop-187-release-measurements) · [Get the 186 measurement rows (CSV)](https://nopecube.com/assets/nop/measurements.csv)

## Platform checks

These are separate **GitHub 1.8.7 packaged CLI** tests on 26 web assets (4,269,375 bytes). Times are medians of three launches per operation in milliseconds. We checked every restored path, byte count and SHA-256 hash after every run.

| Test environment | Pack | Test | Extract | Files matched |
|:--|--:|--:|--:|--:|
| [macOS 27.2 · M4](https://nopecube.com/assets/nop/macOS.json) | 182.97 | 76.30 | 76.66 | 78/78 |
| [Windows 11 · x64](https://nopecube.com/assets/nop/Windows.json) | 266.33 | 114.78 | 129.35 | 78/78 |
| [Ubuntu 24.04 · ARM64 VM](https://nopecube.com/assets/nop/Linux-ARM64.json) | 226.30 | 121.24 | 120.85 | 78/78 |
| [Ubuntu 24.04 · x86-64 via Rosetta](https://nopecube.com/assets/nop/Linux-x64.json) | 439.28 | 288.31 | 286.20 | 78/78 |

Each CLI produced a **3,687,656-byte** archive. The times include process startup. Each row describes one machine and runtime.

### Faster Windows startup

The portable ZIP unpacks the runtime once. On the same Windows 11 computer, packing the 26 files went from **2152.17 ms to 266.33 ms**. Extracting took **129.35 ms**, down from 1556.69 ms. These figures include the cost of starting the program on every run.

[![Single-file and desktop ZIP medians on Windows. Packing took 2152.17 and 266.33 ms, testing 2262.17 and 114.78 ms, extraction 1556.69 and 129.35 ms.](nop-windows.png)](windows.csv)

[Compare all three Windows layouts](windows.csv) · [Single-file measurements](https://nopecube.com/assets/nop/Windows-single.json) · [Desktop ZIP measurements](https://nopecube.com/assets/nop/Windows.json)

We ran Setup in an isolated folder and checked the installed app, then removed it. The test file survived. The existing installation and the NOP registry entries we checked stayed unchanged. We extracted a fresh copy of the ZIP and tested it independently. All three layouts passed **234 of 234** file comparisons across nine extractions.

The Mac desktop app also restored 29 files with matching hashes. On Windows, we confirmed the version in the Settings window. The test suite passed 307 tests and skipped 60. Both large sparse file tests passed.

The Ubuntu ARM64 guest had 4 virtual CPUs and 5 GiB of memory. The x86-64 build ran under Rosetta in that guest. Its numbers describe emulation. The Mac and two Linux test builds also exchanged plain and encrypted archives in six directions. All **312 file checks** passed.

## From Mac to Windows and back

These transfers used the earlier **1.8.7 Beta 1** packages.

[![All 104 file comparisons passed. Four transfers, each with 26 files, covered plain and encrypted archives in both directions.](nop-exchange.png)](exchange.csv)

We opened the Mac archives on Windows, then sent newly created Windows archives back to the Mac. **Every restored file matched its original SHA-256.** Both systems produced identical unencrypted archives. The encrypted archives differed in bytes and recovered the same files. We also tested a damaged copy of each archive. Both readers rejected the copies and left no partial files.

[Inspect the four transfers and archive digests](exchange.csv)

## Read the guide in your language

[English](https://nopecube.com/projects/nop-compress/) · [Turkish](https://nopecube.com/tr/projects/nop-compress/) · [Arabic](https://nopecube.com/ar/projects/nop-compress/) · [Spanish](https://nopecube.com/es/projects/nop-compress/) · [French](https://nopecube.com/fr/projects/nop-compress/) · [Brazilian Portuguese](https://nopecube.com/pt-br/projects/nop-compress/) · [Simplified Chinese](https://nopecube.com/zh-hans/projects/nop-compress/) · [Hindi](https://nopecube.com/hi/projects/nop-compress/) · [Bengali](https://nopecube.com/bn/projects/nop-compress/)

© NOPECUBE LLC. Third-party components retain their respective licenses.

[sums]: https://github.com/nopecube/nop-compress/releases/download/v1.8.16/SHA256SUMS.txt
