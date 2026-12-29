# NOP Compress release notes

[Build and test](BUILD.md) · [Try Hybrid](BUILD.md#try-hybrid) · [Archive format](FORMAT.md) · [Download the desktop app](README.md#downloads)

## 1.8.16

December 29, 2026 UTC · [GitHub release](https://github.com/nopecube/nop-compress/releases/tag/v1.8.16) · [Core changes](https://github.com/nopecube/nop-compress/commit/abe8d2d05b4a95ffce42696891d638fd2d87d0d6) · NOPECUBE LLC

**Hybrid is now in the [GitHub downloads](README.md#downloads).** Windows x64 and Apple silicon Macs get the desktop app and CLI. Ubuntu 24.04 packages provide the CLI for ARM64 and x86-64. To try it, select NOP and Hybrid in the desktop app or pass `-m hybrid` on the command line. [Start with a folder](README.md#first-archive).

The [free Microsoft Store app](https://apps.microsoft.com/detail/9N37T48KN454) has a separate update schedule. The self-signed certificate warning applies only to direct Windows downloads from GitHub. Apple notarized the macOS app. [GitHub 1.8.7 Beta 1](https://github.com/nopecube/nop-compress/releases/tag/v1.8.7-beta.1) remains available.

[Release package checks](BENCHMARKS.md#release-package-checks) · [Windows installation checks](BENCHMARKS.md#windows-release-validation) · [SHA-256 for the five downloads](https://github.com/nopecube/nop-compress/releases/download/v1.8.16/SHA256SUMS.txt)

### Codec changes since 1.8.15

The following comparisons used the development CLI on one Apple M4.

- **JPEG.** The reader looks up coefficient models in one table and writes several output bytes together. The six JPEGs produced exactly the same archives as in 1.8.15. When both versions opened the same six archives, 1.8.16 finished sooner in all 24 rounds. The median total fell from 76.49 to 72.40 ms.
- **ICU data.** The encoder uses repeated bytes to decide how far to search for matches. On macOS the reader can reassemble complete ranges while other parts of a block are still decoding. The test archive shrank by 38,435 bytes. The new reader won 11 of 24 command-line rounds, so a consistent extraction speedup remains unconfirmed.
- **TrueType.** Hybrid samples font instructions and spends more time searching one selected packet. It also divides the work on large glyph flag streams unevenly. The font in this test took 15,021 fewer bytes.

[Read the paired extraction results](BENCHMARKS.md#extracting-the-same-archives-from-the-command-line) · [Compare the codec timings](BENCHMARKS.md#decoding-exactly-the-same-bytes)

### Choosing a mode

On one Apple M4, these were the median times for a 171-file folder containing 105,234,120 bytes. The development tests used the native macOS launcher. Results vary with the data, machine, launcher and available codecs.

| Mode | Archive size | Pack | Extract | Rounds |
| --- | ---: | ---: | ---: | ---: |
| Fast | 64,599,958 bytes | 0.133 s | 0.157 s | 51 |
| Hybrid | 56,892,345 bytes | 0.244 s | 0.176 s | 51 |
| Maximum | 53,422,428 bytes | 4.853 s | 1.139 s | 3 |

Fast finished both operations first. Hybrid saved 7,707,613 bytes compared with Fast. Maximum saved another 3,469,917 bytes. Balanced remains the default.

The [full comparison](BENCHMARKS.md#hybrid-reader-comparison) also covers 27 separate inputs and a 28th input containing 40,000 small files. Background activity was high during part of the test. Every restored file matched its original SHA-256 across 1,407 archives and 336 additional file extractions.

### Sharing files

Use a 1.8.16 package for the full set of Hybrid decoders. Version 1.8.16 introduces no new archive fields compared with 1.8.15. The JPEG frames `NJD4` and `NJP1` and ICU `NSI2` layout 3 require a reader at least as recent as 1.8.13 with the relevant native codecs. For an older recipient, [create a compatible unencrypted archive](BUILD.md#share-an-archive) and test it with their reader. Choose ZIP if the recipient uses another archiver.

<!-- SPDX-License-Identifier: GPL-3.0-only -->
