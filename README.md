[![NOP Compress by Nopecube. A 171-file folder used 45.8% less space. Every file was restored byte for byte.](nop-cover.png)](https://nopecube.com/projects/nop-compress/)

<p align="center"><a href="#downloads"><b>Downloads</b></a> &nbsp; · &nbsp; <a href="#first-archive">Quick start</a> &nbsp; · &nbsp; <a href="BENCHMARKS.md">Benchmark tables</a> &nbsp; · &nbsp; <a href="https://nopecube.com/projects/nop-compress/">Interactive charts</a></p>

**NOP Compress** packs files locally into a lossless `.nop` archive. Test it before sharing, then extract to a fresh folder. Use **Balanced** for daily work or **Maximum** when a smaller transfer matters more than time.

## Downloads

**[1.8.7 Beta 1](https://github.com/nopecube/nop-compress/releases/tag/v1.8.7-beta.1)** &nbsp;·&nbsp; Choose your operating system and CPU. Keep the originals and a separate backup while testing.

| Platform | Package | Integrity |
|:--|:--|:--|
| macOS 26+ · Apple silicon | [Desktop + CLI ↗](https://github.com/nopecube/nop-compress/releases/download/v1.8.7-beta.1/NOP-1.8.7-macOS-arm64.zip) | [SHA-256](https://github.com/nopecube/nop-compress/releases/download/v1.8.7-beta.1/SHA256SUMS-macOS-arm64.txt) |
| Windows 11 · x64 | [Portable desktop + CLI ↗](https://github.com/nopecube/nop-compress/releases/download/v1.8.7-beta.1/NOP-1.8.7-Windows-x64-Portable.zip) | [SHA-256](https://github.com/nopecube/nop-compress/releases/download/v1.8.7-beta.1/SHA256SUMS-Windows-x64.txt) |
| Ubuntu 24.04 · x86-64 | [Command line ↗][x86] | [SHA-256][x86-sha] |
| Ubuntu 24.04 · ARM64 | [Command line ↗][arm] | [SHA-256][arm-sha] |

**Mac** · Signed by Nopecube LLC and notarized by Apple. Unzip the download and open **NOP.app**. Keep the NOP folder intact for the CLI.

**Windows** · This portable beta is **unsigned**. Windows may warn about the publisher. Check the ZIP’s SHA-256, extract it into a new folder and open **nop.exe**. The terminal program is **nop-cli.exe**.

GitHub’s automatic source archives contain documentation and graphics. NOP Compress is proprietary.

## One folder, six archivers

The same **105,234,120 bytes** went through all six configurations on an Apple M4. NOP Balanced produced the smallest archive. It packed the folder **2.89× as fast as RAR m3** while using **3.99 MB less**. TAR + Zstandard −3 finished first in both directions and used 10.16 MB more than NOP.

[![Archive sizes, packing and extraction times. NOP Balanced produced 57.05 MB in 0.631 s and restored the folder in 0.267 s. TAR plus Zstandard was fastest at 0.111 s and 0.163 s.](nop-chart.png)](BENCHMARKS.md)

In a separate run on the same folder, **Maximum** saved another 2.36 MB. Packing took 3.04 seconds and extraction took 1.02 seconds. For a quick handoff, Balanced kept most of the space savings.

## What changed across 27 inputs?

The same files packed separately tell a different story. NOP led on archive size for **10 of 27** inputs and on packing speed for **17 of 27**. Eight archives grew slightly. The JPEGs accounted for the overall size lead.

[![Six JPEGs totalled 12.59 MB with NOP and 15.24 MB with TAR plus Zstandard. For the other 21 inputs, 7z led at 42.12 MB versus 44.46 MB for NOP.](nop-split.png)](BENCHMARKS.md)

In the expanded 28-input test, adding a generated set of 40,000 small CSV files changed the ranking again. NOP took 2.403 s to pack and 2.348 s to extract, the quickest totals in that workload.

[Read all three comparisons](BENCHMARKS.md) · [Get the 186 measurement rows (CSV)](https://nopecube.com/assets/nop/measurements.csv)

## Platform checks

These are separate **packaged CLI** tests on 26 web assets (4,269,375 bytes). Times are medians of three launches per operation in milliseconds. We checked every restored path, byte count and SHA-256 hash after every run.

| Test environment | Pack | Test | Extract | Files matched |
|:--|--:|--:|--:|--:|
| [macOS 27.2 · M4](https://nopecube.com/assets/nop/macOS.json) | 182.97 | 76.30 | 76.66 | 78/78 |
| [Windows 11 · x64](https://nopecube.com/assets/nop/Windows.json) | 2,324.33 | 1,581.93 | 1,875.92 | 78/78 |
| [Ubuntu 24.04 · ARM64 VM](https://nopecube.com/assets/nop/Linux-ARM64.json) | 226.30 | 121.24 | 120.85 | 78/78 |
| [Ubuntu 24.04 · x86-64 via Rosetta](https://nopecube.com/assets/nop/Linux-x64.json) | 439.28 | 288.31 | 286.20 | 78/78 |

Each CLI produced a **3,687,656-byte** archive. The Windows portable CLI took the longest on this short task. The times include startup, so they cannot tell us how much time the compression engine used on its own.

The Mac desktop app also restored 29 files with matching hashes. On Windows, we confirmed the version in the Settings window. The test suite passed 307 tests and skipped 60. Both large sparse file tests passed.

The Ubuntu ARM64 guest had 4 virtual CPUs and 5 GiB of memory. The x86-64 build ran under Rosetta in that guest. Its numbers describe emulation. The Mac and two Linux test builds also exchanged plain and encrypted archives in six directions. All **312 file checks** passed.

## From Mac to Windows and back

[![All 104 file comparisons passed. Four transfers, each with 26 files, covered plain and encrypted archives in both directions.](nop-exchange.png)](exchange.csv)

We opened the Mac archives on Windows, then sent newly created Windows archives back to the Mac. **Every restored file matched its original SHA-256.** Both systems produced identical unencrypted archives. The encrypted archives differed in bytes and recovered the same files. We also tested a damaged copy of each archive. Both readers rejected the copies and left no partial files.

[Inspect the four transfers and archive digests](exchange.csv)

## First archive

1. **Choose a folder.** Pick an output location outside it. A recipient needs NOP to unpack a `.nop` file. Choose ZIP when the recipient uses a different archiver.
2. **Create and verify.** Use Balanced and enable verification. Run the integrity check again after moving the archive.
3. **Restore separately.** Extract to a new folder. Keep your originals if you need permissions, extended attributes or a recovery copy.

Open a terminal in the unpacked NOP directory. Replace `Project` with your input path. On Windows, replace `./nop` with `.\nop-cli.exe`.

```sh
./nop c Project -o Project.nop -m balanced --verify
./nop t Project.nop
./nop x Project.nop -o Restored
```

<details>
<summary><strong>How do I check the download?</strong></summary>

Compare the full digest with the SHA-256 file for your platform before opening the package. On Linux, put both downloads in the same directory. Use the checksum file that matches your CPU.

```sh
# Ubuntu x86-64
sha256sum --check SHA256SUMS-x86_64.txt

# Ubuntu ARM64
sha256sum --check --ignore-missing SHA256SUMS.txt
```

**macOS** · Run this in the download directory.

    shasum -a 256 -c SHA256SUMS-macOS-arm64.txt

**Windows** · In PowerShell, compare this result with SHA256SUMS-Windows-x64.txt.

    (Get-FileHash .\NOP-1.8.7-Windows-x64-Portable.zip -Algorithm SHA256).Hash

</details>

### Read the guide in your language

[English](https://nopecube.com/projects/nop-compress/) · [Türkçe](https://nopecube.com/tr/projects/nop-compress/) · [العربية](https://nopecube.com/ar/projects/nop-compress/) · [Español](https://nopecube.com/es/projects/nop-compress/) · [Français](https://nopecube.com/fr/projects/nop-compress/) · [Português](https://nopecube.com/pt-br/projects/nop-compress/) · [简体中文](https://nopecube.com/zh-hans/projects/nop-compress/) · [हिन्दी](https://nopecube.com/hi/projects/nop-compress/) · [বাংলা](https://nopecube.com/bn/projects/nop-compress/)

© Nopecube LLC. Third-party components retain their respective licenses.

[x86]: https://github.com/nopecube/nop-compress/releases/download/v1.8.7-beta.1/NOP-1.8.7-Linux-x86_64-CLI.tar.gz
[x86-sha]: https://github.com/nopecube/nop-compress/releases/download/v1.8.7-beta.1/SHA256SUMS-x86_64.txt
[arm]: https://github.com/nopecube/nop-compress/releases/download/v1.8.7-beta.1/NOP-1.8.7-Linux-aarch64-CLI.tar.gz
[arm-sha]: https://github.com/nopecube/nop-compress/releases/download/v1.8.7-beta.1/SHA256SUMS.txt
