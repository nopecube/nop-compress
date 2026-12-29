# NOP Compress benchmarks

**[1.8.16 release notes](CHANGELOG.md)** · [Release package checks](#release-package-checks) · [Hybrid development comparison](#hybrid-reader-comparison) · [GitHub 1.8.7 package measurements](#nop-187-release-measurements) · [Downloads](README.md#downloads)

The tables separate the 1.8.16 GitHub downloads, the development CLI on one Mac and earlier 1.8.7 measurements. The Microsoft Store app has its own distribution. Compare configurations run on the same inputs in the same series.

**Earlier source tests** · [Hybrid decoding](#hybrid-decode-comparison) · [Hybrid timing](#hybrid-timing-comparison) · [Hybrid JPEG and ICU](#hybrid-jpeg-and-icu-comparison) · [Hybrid pipeline](#hybrid-pipeline-comparison) · [Hybrid prediction](#hybrid-prediction-comparison) · [Hybrid entropy](#hybrid-entropy-comparison) · [Hybrid DCT](#hybrid-dct-comparison) · [Hybrid transforms](#hybrid-lossless-transforms) · [Hybrid resources](#hybrid-resource-comparison) · [Hybrid codecs](#hybrid-codec-comparison) · [Mixed data](#hybrid-on-mixed-data) · [Hybrid streams](#hybrid-stream-comparison) · [JPEG, ICU and TrueType](#jpeg-icu-and-truetype-on-macos) · [Hybrid on macOS](#hybrid-mode-on-macos) · [macOS CLI speed comparison](#macos-cli-speed-comparison) · [Source build comparison](#source-build-comparison) · [Source measurements (CSV)](docs/source-results.csv)

## Release package checks

On December 29, 2026 UTC, NOPECUBE LLC tested [1.8.16 GitHub packages](README.md#downloads) with Hybrid. These measurements include starting the CLI for each operation. The development benchmarks below used a different workload and command sequence.

### Hybrid on 26 web files

We packed the same 4,269,375 bytes three times per package, tested each archive, extracted it to a fresh folder and compared the paths, file sizes and SHA-256 digests. Times are medians in milliseconds. Each archive was 3,994,163 bytes. The 78 checks in each row represent 26 files extracted three times.

| Environment | Pack | Test | Extract | Matching files |
| --- | ---: | ---: | ---: | ---: |
| macOS 27.2 · Apple M4 | 185.40 | 74.43 | 125.42 | 78/78 |
| Windows 11 · x64 · Portable ZIP | 347.14 | 204.86 | 210.07 | 78/78 |
| Windows 11 · x64 · Setup installation | 452.23 | 215.57 | 237.96 | 78/78 |
| Ubuntu 24.04 · ARM64 VM | 231.23 | 128.00 | 186.20 | 78/78 |
| Ubuntu 24.04 · x86-64 via Rosetta | 612.82 | 557.00 | 437.51 | 78/78 |

The Windows rows cover the portable and installed copies of the same CLI. The Mac and Linux figures come from separate three-run measurements after the initial package checks. Both Linux packages ran in an Ubuntu 24.04 ARM64 virtual machine with five virtual CPUs and 5 GiB of RAM. Rosetta translated the x86-64 CLI in that guest. Its times describe emulation. The host and guest shared resources, so the timings cannot rank hardware platforms.

### Reading and repacking the same folder

The test started from a 56,892,345-byte Mac archive containing 171 files. Each CLI tested it, extracted it and compared the output with a file manifest from the original input. We then repacked those files with `-m hybrid --verify`, tested and extracted the new archive, checked all the files again and verified that the inputs stayed unchanged.

| Environment | Original files matched | Repacked bytes | Repacked files matched |
| --- | ---: | ---: | ---: |
| macOS 27.2 · Apple M4 | 171/171 | 56,889,802 | 171/171 |
| Windows 11 · x64 | 171/171 | 61,406,476 | 171/171 |
| Ubuntu 24.04 · ARM64 VM | 171/171 | 61,406,476 | 171/171 |
| Ubuntu 24.04 · x86-64 via Rosetta | 171/171 | 61,406,476 | 171/171 |

The Windows CLI and both Linux CLIs produced archives with the same SHA-256 digest. We also tested and extracted each Linux archive with the signed Mac CLI. Both runs matched the original 171-file SHA-256 manifest.

The same files can produce different archive sizes depending on the launcher, platform and command options. On the Mac, creating with `-m hybrid --no-progress` and testing separately reproduced the reference archive byte for byte. Using `--verify` during creation yielded the smaller Mac archive above. Both restored every file.

### Windows release validation

On Windows 11 x64, we selected Hybrid in both the installed desktop app and the portable copy. Both CLIs restored the same 26 files three times, passing all 156 file comparisons. Uninstalling the test installation left the test document intact, removed its application files and preserved the existing NOP executables and registry entries we checked. The test suite passed 321 tests, skipped 144 and reported no failures or errors.

We checked four Windows signatures against the expected self-signed certificate. This check establishes no public chain of trust. Separately, the Windows SDK verified unpacking the 1.8.16.0 MSIX package with 192 payload files. See the [Microsoft Store](https://apps.microsoft.com/detail/9N37T48KN454) for current availability.

### macOS release validation

The Apple silicon app targets macOS 26 or later. We ran it on macOS 27.2. We checked the Developer ID signatures and timestamps on 113 Mach-O components, Apple's notarization ticket and Gatekeeper acceptance after unpacking the ZIP. The desktop quick actions restored all 29 test files. We also selected Hybrid in the compiled Qt interface and verified the three restored files by SHA-256.

In a separate run, the packaged CLI created 27 archives from the 171 real files, totaling 56,890,744 bytes. A 28th input added 40,000 generated CSV files, bringing the total to 56,900,273 bytes. We compared the paths, sizes, SHA-256 digests and directories after each extraction. All 40,171 files matched. The 27-input result is a subset of that run.

The Mac CLI rejected a modified archive, a truncated archive and a copy with both types of damage. It left no extraction destination in any of the three cases. Separate ZIP, JAR, TAR, TAR.GZ, TAR.BZ2, TAR.XZ and 7z tests each restored three files with matching digests.

## Hybrid reader comparison

On December 29, 2026 UTC, NOPECUBE LLC compared the **1.8.16 development build** with [Hybrid 1.8.15](#hybrid-decode-comparison). The new Hybrid build compressed the 171-file folder to **56,892,345 bytes**. This saved **53,456 bytes** and closed 1.52% of the previous gap to Maximum. Hybrid used **3,469,917 more bytes** than Maximum. Compared with Fast, Hybrid used 83.60% more time to pack and 11.84% more time to extract.

[All 1,065 trials](docs/runtime-trials.csv) · [Round totals](docs/runtime-rounds.csv) · [Archive format](FORMAT.md)

Across the main series, the 12 additional file-type rounds and the 18 additional folder rounds, **1,407 archives** yielded **642,354 successful file comparisons**. This includes repeated extractions. The first three rounds of the 27-input series reuse the real files from the 28-input runs. The separate in-memory codec checks are excluded.

### Size and speed together

**Hybrid missed the combined target.** The ICU file saved 38,435 bytes and the TrueType file saved 15,021 bytes. The six JPEG archives retained their original sizes.

We checked whether Hybrid used at most as many bytes as Maximum and finished both packing and extraction at least as quickly as Fast in the same round. Maximum produced a constant archive size for each workload in its three rounds. The folder threshold was 53,422,428 bytes. The counts below include ties.

| Workload | Rounds | At most Maximum bytes | Pack and extract within Fast times | All three |
|---|---:|---:|---:|---:|
| 171 files in one folder | 51 | 0 | 1 | 0 |
| 27 real inputs | 9 | 0 | 0 | 0 |
| 28 inputs | 3 | 0 | 1 | 0 |

The six JPEG files and the ICU resource together account for 2,351,133 bytes of the gap on separate inputs. The other 20 inputs account for 1,116,736 bytes. Even matching Maximum on every JPEG and the ICU file would leave work on other inputs.

In the 28-input workload, Hybrid beat Fast in 2 of three packing rounds and 1 of three extraction rounds. This workload includes 40,000 generated files, so it does not establish a speed advantage for the 27 real inputs or the single folder.

### How Hybrid handles these files

The previous Hybrid build, Fast and Maximum reproduced the corresponding archive SHA-256 values from the previous benchmark for all 87 cases per mode, including repeat runs. We kept the original Fast settings.

For sequential JPEG scans, the NJD4 decoder uses a single table to find the next entropy model from the coefficient position and the number of remaining symbols. It writes output four bytes at a time on supported little-endian targets. The progressive JPEG decoder now prepares the Huffman bits and amplitude widths together. All six JPEG archives matched 1.8.15 byte for byte.

For large ICU data files, the macOS reader can start restoring a range once both of its byte streams are available. A worker signals when it has decoded three quarters of a compressed block of at least 1 MiB. Ranges that cross that boundary wait for the rest. The encoder measures adjacent repeats to choose the search depth for upper bytes of text and uses a shorter history for table offsets.

For eligible TrueType fonts, Hybrid samples adjacent operands and gives one packet a deeper match search. It starts work on the low bytes of two-byte operands early and splits large flag streams in a 2 to 3 ratio. No new archive fields are required.

The `NJD4` and `NJP1` JPEG frames and ICU `NSI2` layout 3 require version 1.8.13 or later with the relevant native codecs. Earlier frame types remain readable. Use `--compatible` to share unencrypted archives with older installations.

### JPEG frame choices and measured changes

The six JPEG archives used `NJD4` (5), `NJP1` (1), with counts in parentheses. Each input produced identical archive bytes across its nine Hybrid runs. Case numbers match the trial CSV. The table compares the three rounds that included both Hybrid builds. A positive time change means 1.8.16 took longer. The last row compares the medians of the six-file totals from those rounds.

| Case | Hybrid method | 1.8.15 bytes | 1.8.16 bytes | Bytes saved | Pack change (ms) | Extract change (ms) |
|---|---|---:|---:|---:|---:|---:|
| JPEG 5 | NJP1 | 2,344,972 | 2,344,972 | 0 | -0.93 | +7.99 |
| JPEG 6 | NJD4 | 4,328,086 | 4,328,086 | 0 | -11.36 | -8.59 |
| JPEG 7 | NJD4 | 2,380,476 | 2,380,476 | 0 | -4.30 | -1.63 |
| JPEG 12 | NJD4 | 1,240,586 | 1,240,586 | 0 | +1.62 | +4.04 |
| JPEG 13 | NJD4 | 1,062,324 | 1,062,324 | 0 | +3.33 | +3.62 |
| JPEG 19 | NJD4 | 2,024,078 | 2,024,078 | 0 | -7.35 | +3.87 |
| All six | — | 13,380,522 | 13,380,522 | 0 | -9.17 | +1.17 |

### JPEG, ICU and TrueType sizes

These rows compare six JPEGs, one ICU data file and one TrueType font as separate inputs. A positive number in the saved column means the new build produced a smaller archive.

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 13,380,522 | 13,380,522 | 0 | 12,300,343 |
| ICU | 9,639,698 | 9,601,263 | 38,435 | 8,330,309 |
| TrueType | 12,031,952 | 12,016,931 | 15,021 | 11,480,737 |

The ICU archive used `NSI2` layout 3 for 1,494 regions. The TrueType encoder used six independent streams for each of channels 9 and 11. Both files produced identical archives across the nine Hybrid runs for that input.

Across the 27 real inputs, the difference between Hybrid and Maximum was 3,467,869 bytes. These eight files accounted for 2,887,327 bytes of the difference. The other 19 inputs accounted for 580,542 bytes.

Even if Hybrid matched Maximum on all eight inputs, it would still need to save 580,542 bytes elsewhere to match the total. Cases 27 and 4 account for 445,645 of those bytes.

### Where time changed since 1.8.15

These timings use the three rounds with both Hybrid builds. We added the individual command times for each file type within each round, then took the median of the three totals.

| Input | 1.8.15 pack | 1.8.16 pack | 1.8.15 extract | 1.8.16 extract |
|---|---:|---:|---:|---:|
| JPEG | 200.54 ms | 191.37 ms | 142.45 ms | 143.62 ms |
| ICU | 81.49 ms | 105.95 ms | 86.02 ms | 65.48 ms |
| TrueType | 83.87 ms | 69.54 ms | 73.53 ms | 65.14 ms |

### Additional timing check on eight inputs

To check whether the timing changes held up, we repeated the eight inputs in a separate [12-round comparison](docs/runtime-focus.csv), rotating the order of the three configurations. Each entry is the median of the round totals for that file type. The two rightmost columns count rounds in which Hybrid 1.8.16 took less time than each comparison build. These 288 additional archives matched the corresponding archive digests from the main comparison. All 288 restored files matched the originals by SHA-256. We kept these timings and counts separate from the main tables.

| Input | Operation | Hybrid 1.8.15 | Hybrid 1.8.16 | Fast 1.8.16 | Faster than 1.8.15 | Faster than Fast |
|---|---|---:|---:|---:|---:|---:|
| JPEG | Pack | 117.46 ms | 115.59 ms | 76.99 ms | 6/12 | 0/12 |
| JPEG | Extract | 98.60 ms | 100.81 ms | 63.19 ms | 8/12 | 0/12 |
| ICU | Pack | 69.45 ms | 74.17 ms | 65.36 ms | 5/12 | 3/12 |
| ICU | Extract | 67.09 ms | 62.88 ms | 66.16 ms | 7/12 | 8/12 |
| TrueType | Pack | 65.75 ms | 63.66 ms | 56.03 ms | 7/12 | 2/12 |
| TrueType | Extract | 61.54 ms | 60.50 ms | 61.99 ms | 8/12 | 7/12 |

Median JPEG extraction time was 2.24% higher than in 1.8.15. The new build finished sooner in 8 of 12 rounds. Median ICU extraction time was 6.28% lower than in 1.8.15. The new build finished sooner in 7 of 12 rounds. These are full command timings on a shared machine. The in-memory measurements below isolate the codecs and exclude filesystem work.

### Extracting the same archives from the command line

In a separate [24-round follow-up](docs/runtime-replay.csv), both readers extracted the same 1.8.16 archives, alternating which reader went first for each file. Each time includes process startup, reading, decoding, the internal checksum and writing to disk. The JPEG row sums six commands per round. The independent SHA-256 check ran after timing and matched all 336 outputs. These repeated extractions are separate from the 1,407 archive creations above.

| Input | 1.8.15 (ms) | 1.8.16 (ms) | Paired saving (ms) | Middle 50% (ms) | 1.8.16 faster |
|---|---:|---:|---:|---:|---:|
| JPEG | 76.49 | 72.40 | 4.48 | 3.51 to 5.42 | 24/24 |
| ICU | 56.69 | 56.13 | -0.21 | -1.24 to 1.63 | 11/24 |

The 1.8.16 reader extracted the six JPEGs faster in all 24 rounds. Median elapsed time fell by 5.34%. With ICU, the medians were 0.56 ms apart, but the new reader won only 11 of 24 pairs. The measurements do not establish a consistent ICU speedup for the full command.

For each round we subtracted the new time from the old time. Positive values mean faster extraction. The table shows the median of these paired differences and the medians of their lower and upper halves. This measures variation across repeated reads of the same files on a shared Mac.

### Decoding exactly the same bytes

In [48 rounds](docs/runtime-readers.csv) we timed only native decoding. The six JPEGs had identical payloads in both builds. For ICU we fed each encoder’s output to both readers. We alternated the two JPEG configurations and repeated every ordering of the four ICU configurations twice. Each row reports medians of elapsed time and CPU time across all threads. The JPEG row sums six calls per round. All 768 restored buffers matched the original SHA-256 digests. Verification and the warm-up calls were outside the timed samples.

| Same input | Encoded by | Reader 1.8.15 (ms) | Reader 1.8.16 (ms) | 1.8.16 faster | CPU 1.8.15 (ms) | CPU 1.8.16 (ms) |
|---|---|---:|---:|---:|---:|---:|
| JPEG | 1.8.15 | 42.90 | 39.04 | 46/48 | 193.08 | 170.77 |
| ICU | 1.8.15 | 14.18 | 14.06 | 22/48 | 110.24 | 110.46 |
| ICU | 1.8.16 | 13.89 | 13.37 | 30/48 | 108.55 | 108.24 |

On identical JPEG bytes, the new decoder reduced median time by 9.01% and won 46 of 48 pairs. For ICU archives created by 1.8.16 it reduced median time by 3.77% and won 30 pairs. For ICU bytes produced by the previous build it won 22 pairs. These comparisons isolate the decoder from changes to the encoder.

### Six JPEGs in memory

In [24 paired rounds](docs/runtime-jpeg.csv), we alternated which version ran first. Each time is the median of the six codec calls summed within a round. These timings exclude CLI startup, file access, archive framing and SHA-256 checks. All 288 restored buffers matched the original digests and every encoded payload matched its CLI counterpart.

| Hybrid | Payload bytes | Pack (ms) | Extract (ms) |
|---|---:|---:|---:|
| 1.8.15 | 13,380,097 | 44.93 | 42.40 |
| 1.8.16 | 13,380,097 | 44.34 | 36.94 |

### ICU compression and decoding in memory

We measured the native codecs in memory over [48 rounds](docs/runtime-icu.csv), using each of the 24 possible execution orders twice. The table reports medians. Pack CPU time sums all threads. The timed intervals exclude command startup, file I/O and independent SHA-256 verification. Every restored buffer matched the source. Every encoded payload matched the corresponding command-line archive. This check is separate from the full extraction times above.

| Codec | Pack workers | Payload (bytes) | Pack (ms) | Extract (ms) | Pack CPU (ms) |
|---|---:|---:|---:|---:|---:|
| Fast 1.8.15 | 6 | 11,819,321 | 26.20 | 14.80 | 129.50 |
| Fast 1.8.16 | 6 | 11,819,321 | 26.47 | 14.56 | 130.37 |
| Hybrid 1.8.15 | 10 | 9,639,632 | 37.49 | 15.31 | 246.07 |
| Hybrid 1.8.16 | 10 | 9,601,197 | 40.63 | 15.50 | 256.98 |

### Compression and extraction by file type

Each time below sums the individual median times for the group, including a separate CLI launch for each input. For Fast and Hybrid this uses nine rounds, and for Maximum it uses three. The folder test uses a single launch per operation.

| Input | Fast pack | Hybrid pack | Fast extract | Hybrid extract |
|---|---:|---:|---:|---:|
| JPEG | 82.21 ms | 131.02 ms | 65.33 ms | 104.30 ms |
| ICU | 66.92 ms | 78.95 ms | 61.67 ms | 60.66 ms |
| TrueType | 59.72 ms | 69.89 ms | 67.51 ms | 58.76 ms |

| Input | Hybrid pack | Maximum pack | Hybrid extract | Maximum extract | Extra bytes saved by Maximum |
|---|---:|---:|---:|---:|---:|
| JPEG | 131.02 ms | 1,485.79 ms | 104.30 ms | 524.39 ms | 1,080,179 |
| ICU | 78.95 ms | 1,700.77 ms | 60.66 ms | 474.40 ms | 1,270,954 |
| TrueType | 69.89 ms | 1,576.19 ms | 58.76 ms | 302.41 ms | 536,194 |

### 171 files in one folder

The folder contained 105,234,120 bytes in 28 directories. Hybrid beat Fast on packing time in 2 of 51 rounds and on extraction time in 9 of 51. Against TAR + Zstandard -3 the counts were 17 and 45, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 56,892,345 | 0.2437 | 0.1757 | 0.1967 |
| Previous Hybrid | 3 | 56,945,801 | 0.2301 | 0.1936 | 0.3594 |
| NOP Fast | 51 | 64,599,958 | **0.1327** | **0.1571** | **0.1842** |
| NOP Maximum | 3 | **53,422,428** | 4.8535 | 1.1388 | 1.1373 |
| TAR + Zstandard -3 | 51 | 67,205,038 | 0.2260 | 0.2681 | 0.2254 |

### Folder timing ranges and memory

For individual inputs of 512 KiB or more on the native path, the macOS launcher hashes the data on a separate queue. This lets the codec schedule its own parallel work. It waits for the digest before completing the archive.

The macOS launcher can reserve up to 88 MiB of decoded data for lookahead during extraction. This limit covers only the lookahead buffer. The last two columns report the median of each round's sampled peak resident memory across the process tree. We sampled every 8 ms, so brief spikes may be missed. Time ranges show the minimum and maximum across the same rounds as the folder table.

| Configuration | Pack range (ms) | Extract range (ms) | Pack peak (MiB) | Extract peak (MiB) |
|---|---:|---:|---:|---:|
| Hybrid 1.8.16 | 149.1–553.3 | 132.1–348.8 | 336.8 | 204.8 |
| Hybrid 1.8.15 | 222.4–342.8 | 170.5–259.0 | 341.6 | 184.2 |
| Fast | 90.3–336.5 | 113.9–283.3 | 297.0 | 189.5 |
| Maximum | 3,710.6–7,713.1 | 1,042.2–2,427.5 | 687.8 | 491.3 |
| TAR + Zstandard -3 | 106.5–611.1 | 138.6–516.4 | 136.6 | 9.2 |

### 27 real inputs

We packed the same files as 27 separate inputs. Compared with Fast, Hybrid used 17.05% more time to pack and 0.25% more time to extract. Hybrid beat Fast on packing time in 0 of 9 rounds and on extraction time in 1 of 9. Against TAR + Zstandard -3 the counts were 7 and 9, respectively. Across individual inputs, Hybrid beat TAR + Zstandard -3 on archive size for 23 of 27, median packing time for 14 and median extraction time for 22.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 56,890,744 | 0.6039 | 0.4848 | 2.0399 |
| Previous Hybrid | 3 | 56,944,200 | 0.7835 | 0.6052 | 3.2459 |
| NOP Fast | 9 | 64,598,357 | **0.5159** | **0.4835** | 2.1180 |
| NOP Maximum | 3 | **53,422,875** | 11.6010 | 2.5367 | 4.8100 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.6157 | 0.6091 | **0.8303** |

### 28 inputs including 40,000 generated CSV files

This set contained 40,171 files and 105,699,720 bytes. Compared with Fast, Hybrid used 54.19% more time to pack and 12.93% more time to extract. Hybrid beat Fast on packing time in 2 of 3 rounds and on extraction time in 1 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively. With only three rounds, small timing differences may reflect system load.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 56,900,273 | 5.5061 | 3.4262 | 3.7223 |
| Previous Hybrid | 3 | 56,953,729 | 6.3603 | 6.4740 | 3.7951 |
| NOP Fast | 3 | 64,622,797 | **3.5709** | **3.0340** | 3.2190 |
| NOP Maximum | 3 | **53,432,404** | 31.5065 | 7.0779 | 5.2470 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 10.8679 | 8.1328 | **1.3862** |

For case 21 alone, Hybrid used 9,529 bytes and Fast used 24,440. The table below shows the time variation for this generated folder. These runs are already included in the 28-input totals.

| Round | Hybrid pack | Fast pack | Hybrid extract | Fast extract |
|---|---:|---:|---:|---:|
| 1 | 4.7880 s | 1.9992 s | 4.7966 s | 2.3079 s |
| 2 | 4.8971 s | 5.9827 s | 2.3765 s | 4.5030 s |
| 3 | 2.5612 s | 2.9102 s | 2.8245 s | 2.4956 s |

### Both Hybrid builds in the same rounds

Three of the original folder rounds included 1.8.15. This table uses folder medians from those same three rounds for all configurations shown.

| Build | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Previous Hybrid | 230.11 | 193.60 |
| Hybrid | 223.30 | 154.89 |
| Fast | 199.79 | 134.59 |

### Additional folder comparison

We ran another [18 folder rounds](docs/runtime-folder.csv) to check the comparison with the previous development build. Each mode ran first, second and third six times. Compared with Hybrid 1.8.15, Hybrid 1.8.16 packed faster in 9 of 18 rounds and extracted faster in 11 of 18 rounds. All 54 archives matched their corresponding main-run SHA-256 digests. All 9,234 file comparisons passed. These medians and counts are separate from the main results.

| Mode | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Hybrid 1.8.15 | 208.12 | 185.00 |
| Hybrid 1.8.16 | 211.58 | 182.43 |
| Fast 1.8.16 | 143.43 | 159.00 |

### Test conditions and integrity checks

We ran local builds on an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. The native macOS launcher and optional codecs can change the timings and archive sizes compared with the Python CLI. The Mac was shared with other workloads. The table shows the one-minute system load average at the start and end of each series. During the second full round, the one-minute load average reached 105.99 at 20:25 UTC. The three rounds with 40,000 small files were particularly sensitive to competing work. Treat those timings as observations on this machine, with limited value for predicting performance on an idle system. The matched comparisons above use the same rounds for both builds.

| Series | Start | End |
|---|---:|---:|
| Full set | 30.52 | 31.04 |
| Additional folder rounds | 31.04 | 17.18 |
| Additional real inputs | 17.18 | 11.13 |

- We used `nop c INPUT -o ARCHIVE -m hybrid --no-progress`, substituting `fast` or `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. We timed each command from launch to exit. The test column measures archive verification separately from extraction.
- We rotated all five configurations across three complete rounds, followed by 48 additional folder rounds and six additional real-input rounds with Fast, Hybrid and TAR + Zstandard -3. The workload tables show medians of round totals. The 27-input series reuses the first three complete rounds with case 21, the generated CSV directory, excluded.
- Across **1,065 archives**, all **632,832 restored-file comparisons** matched by path, size and SHA-256. Hybrid 1.8.16 accounted for 130,260 comparisons. We included repeated trials and counted each extraction once. All directory lists matched. The 261 Fast, Maximum and previous Hybrid archives in the three complete rounds also matched the archive SHA-256 digests from the earlier run.
- Outside the timed series, the previous 1.8.15 CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed series, the public source CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed series, the development CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed runs, a separate decoder read all six JPEGs, the ICU data and the paired Mach-O packets. The portable Python reader restored the TrueType font. All nine SHA-256 digests matched the source files.
- For the nine files we also tested indexed extraction, reading previous Hybrid archives and restoring new archives from the public CLI with the native macOS build. All three checks matched the original SHA-256 values.
- The 1.8.15 development CLI restored a separate JPEG test fixture packed with `--compatible`.
- Of 3,587 altered or truncated inputs, the JPEG reader rejected 3,579 during decoding. Archive tests and extraction rejected the other 8 after a checksum mismatch.
- The trial and round CSV files label the earlier build `prior-hybrid`. The development build uses `candidate-fast`, `candidate-hybrid` and `candidate-max`. The reference is `tar-zstd3`. Trial and round times are in nanoseconds. The in-memory ICU table uses milliseconds.

## Hybrid decode comparison

On December 29, 2026 UTC, NOPECUBE LLC compared the **1.8.15 development build** with [Hybrid 1.8.14](#hybrid-timing-comparison). The new Hybrid build compressed the 171-file folder to **56,945,801 bytes**. This saved **54,364 bytes** and closed 1.52% of the previous gap to Maximum. Hybrid used **3,523,373 more bytes** than Maximum. Compared with Fast, Hybrid used 64.46% more time to pack and 18.91% more time to extract.

[All 1,065 trials](docs/decode-trials.csv) · [Round totals](docs/decode-rounds.csv) · [Archive format](FORMAT.md)

Across the main series, the 12 additional file-type rounds and the 18 additional folder rounds, **1,407 archives** yielded **642,354 successful file comparisons**. This includes repeated extractions. The first three rounds of the 27-input series reuse the real files from the 28-input runs. The separate in-memory codec checks are excluded.

### Size and speed together

**Hybrid missed the combined target.** Fast had lower median times for both operations on all three workloads. The folder was 54,364 bytes smaller than in 1.8.14. The ICU resource accounted for 42,737 bytes and a wide record file for 11,627 bytes.

We checked whether Hybrid used at most as many bytes as Maximum and finished both packing and extraction at least as quickly as Fast in the same round. Maximum produced a constant archive size for each workload in its three rounds. The folder threshold was 53,422,428 bytes. The counts below include ties.

| Workload | Rounds | At most Maximum bytes | Pack and extract within Fast times | All three |
|---|---:|---:|---:|---:|
| 171 files in one folder | 51 | 0 | 0 | 0 |
| 27 real inputs | 9 | 0 | 0 | 0 |
| 28 inputs | 3 | 0 | 1 | 0 |

The six JPEG files and the ICU resource together account for 2,389,568 bytes of the gap on separate inputs. The other 20 inputs account for 1,131,757 bytes. Even matching Maximum on every JPEG and the ICU file would leave work on other inputs.

In the 28-input workload, Hybrid beat Fast in 2 of three packing rounds and 1 of three extraction rounds. This workload includes 40,000 generated files, so it does not establish a speed advantage for the 27 real inputs or the single folder.

### How Hybrid handles these files

The previous Hybrid build, Fast and Maximum reproduced the corresponding archive SHA-256 values from the previous benchmark for all 87 cases per mode, including repeat runs. We kept the original Fast settings.

The JPEG reader assembles entropy bytes in a 4 KiB buffer for each active packet. It inserts the required zeros after `FF` bytes in a separate pass. For sequential scans the reader prepares the Huffman code and the width of its amplitude together. All six JPEG archives were byte-identical to their 1.8.14 counterparts.

The ICU reader sorts large offset indexes in two passes. It can restore four ranges of low bytes independently, then interleave them with the original high bytes. The encoder samples repeated pairs and zero bytes to decide which groups justify a longer search. Shorter searches on table offsets help balance the work.

On macOS the Hybrid encoder also samples wide record columns and increases the match table for those with a small alphabet. It limits this work to eight concurrent jobs. The line reader can copy short suffixes a word at a time when both buffers have space. These changes keep the existing archive formats.

The `NJD4` and `NJP1` JPEG frames and ICU `NSI2` layout 3 require version 1.8.13 or later with the relevant native codecs. Earlier frame types remain readable. Use `--compatible` to share unencrypted archives with older installations.

### JPEG frame choices and measured changes

The six JPEG archives used `NJD4` (5), `NJP1` (1), with counts in parentheses. Each input produced identical archive bytes across its nine Hybrid runs. Case numbers match the trial CSV. The table compares the three rounds that included both Hybrid builds. A positive time change means 1.8.15 took longer. The last row compares the medians of the six-file totals from those rounds.

| Case | Hybrid method | 1.8.14 bytes | 1.8.15 bytes | Bytes saved | Pack change (ms) | Extract change (ms) |
|---|---|---:|---:|---:|---:|---:|
| JPEG 5 | NJP1 | 2,344,972 | 2,344,972 | 0 | -2.09 | +0.83 |
| JPEG 6 | NJD4 | 4,328,086 | 4,328,086 | 0 | -5.79 | +6.58 |
| JPEG 7 | NJD4 | 2,380,476 | 2,380,476 | 0 | -7.93 | +0.93 |
| JPEG 12 | NJD4 | 1,240,586 | 1,240,586 | 0 | +3.37 | -0.83 |
| JPEG 13 | NJD4 | 1,062,324 | 1,062,324 | 0 | -0.11 | -1.07 |
| JPEG 19 | NJD4 | 2,024,078 | 2,024,078 | 0 | +3.65 | +1.37 |
| All six | — | 13,380,522 | 13,380,522 | 0 | -5.28 | -2.39 |

### JPEG, ICU and TrueType sizes

These rows compare six JPEGs, one ICU data file and one TrueType font as separate inputs. A positive number in the saved column means the new build produced a smaller archive.

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 13,380,522 | 13,380,522 | 0 | 12,300,343 |
| ICU | 9,682,435 | 9,639,698 | 42,737 | 8,330,309 |
| TrueType | 12,031,952 | 12,031,952 | 0 | 11,480,737 |

The ICU archive used `NSI2` layout 3 for 1,494 regions. The TrueType encoder used six independent streams for each of channels 9 and 11. Both files produced identical archives across the nine Hybrid runs for that input.

Across the 27 real inputs, the difference between Hybrid and Maximum was 3,521,325 bytes. These eight files accounted for 2,940,783 bytes of the difference. The other 19 inputs accounted for 580,542 bytes.

Even if Hybrid matched Maximum on all eight inputs, it would still need to save 580,542 bytes elsewhere to match the total. Cases 27 and 4 account for 445,645 of those bytes.

### Where time changed since 1.8.14

These timings use the three rounds with both Hybrid builds. We added the individual command times for each file type within each round, then took the median of the three totals.

| Input | 1.8.14 pack | 1.8.15 pack | 1.8.14 extract | 1.8.15 extract |
|---|---:|---:|---:|---:|
| JPEG | 160.72 ms | 155.44 ms | 134.59 ms | 132.20 ms |
| ICU | 81.63 ms | 69.50 ms | 61.74 ms | 63.07 ms |
| TrueType | 62.52 ms | 64.06 ms | 59.89 ms | 63.46 ms |

### Additional timing check on eight inputs

To check whether the timing changes held up, we repeated the eight inputs in a separate [12-round comparison](docs/decode-focus.csv), rotating the order of the three configurations. Each entry is the median of the round totals for that file type. The two rightmost columns count rounds in which Hybrid 1.8.15 took less time than each comparison build. These 288 additional archives matched the corresponding archive digests from the main comparison. All 288 restored files matched the originals by SHA-256. We kept these timings and counts separate from the main tables.

| Input | Operation | Hybrid 1.8.14 | Hybrid 1.8.15 | Fast 1.8.15 | Faster than 1.8.14 | Faster than Fast |
|---|---|---:|---:|---:|---:|---:|
| JPEG | Pack | 121.71 ms | 125.27 ms | 67.76 ms | 6/12 | 0/12 |
| JPEG | Extract | 101.61 ms | 102.83 ms | 57.13 ms | 7/12 | 0/12 |
| ICU | Pack | 69.92 ms | 69.65 ms | 66.13 ms | 7/12 | 3/12 |
| ICU | Extract | 64.31 ms | 61.98 ms | 64.09 ms | 8/12 | 9/12 |
| TrueType | Pack | 62.15 ms | 67.34 ms | 53.79 ms | 7/12 | 0/12 |
| TrueType | Extract | 62.52 ms | 60.04 ms | 66.99 ms | 8/12 | 10/12 |

Median JPEG extraction time was 1.20% higher than in 1.8.14. The new build finished sooner in 7 of 12 rounds. Median ICU extraction time was 3.63% lower than in 1.8.14. The new build finished sooner in 8 of 12 rounds. These are full command timings on a shared machine. The in-memory measurements below isolate the codecs and exclude filesystem work.

### Extracting the same archives from the command line

The 12-round comparison showed small differences in extraction time. In a separate [24-round follow-up](docs/decode-replay.csv), both readers extracted the same 1.8.15 archives, alternating which reader went first for each file. Each time includes process startup, reading, decoding, the internal checksum and writing to disk. The JPEG row sums six commands per round. The independent SHA-256 check ran after timing and matched all 336 outputs. These repeated extractions are separate from the 1,407 archive creations above.

| Input | 1.8.14 (ms) | 1.8.15 (ms) | 1.8.15 faster |
|---|---:|---:|---:|
| JPEG | 83.70 | 80.47 | 20/24 |
| ICU | 57.17 | 56.72 | 11/24 |

The new reader finished the six JPEGs sooner in 20 of 24 rounds. For ICU, the small drop in median extraction time came with only 11 wins in 24 rounds. The results support a JPEG decoding improvement, while the end-to-end ICU timings remain mixed.

### Decoding exactly the same bytes

In [48 rounds](docs/decode-readers.csv) we timed only native decoding. The six JPEGs had identical payloads in both builds. For ICU we fed each encoder’s output to both readers. We alternated the two JPEG configurations and repeated every ordering of the four ICU configurations twice. Each row reports medians of elapsed time and CPU time across all threads. The JPEG row sums six calls per round. All 768 restored buffers matched the original SHA-256 digests. Verification and the warm-up calls were outside the timed samples.

| Same input | Encoded by | Reader 1.8.14 (ms) | Reader 1.8.15 (ms) | 1.8.15 faster | CPU 1.8.14 (ms) | CPU 1.8.15 (ms) |
|---|---|---:|---:|---:|---:|---:|
| JPEG | 1.8.14 | 46.22 | 43.35 | 40/48 | 215.95 | 197.43 |
| ICU | 1.8.14 | 16.99 | 15.57 | 35/48 | 117.53 | 111.03 |
| ICU | 1.8.15 | 16.54 | 16.35 | 32/48 | 117.29 | 111.71 |

### Six JPEGs in memory

In [24 paired rounds](docs/decode-jpeg.csv), we alternated which version ran first. Each time is the median of the six codec calls summed within a round. These timings exclude CLI startup, file access, archive framing and SHA-256 checks. All 288 restored buffers matched the original digests and every encoded payload matched its CLI counterpart.

| Hybrid | Payload bytes | Pack (ms) | Extract (ms) |
|---|---:|---:|---:|
| 1.8.14 | 13,380,097 | 49.65 | 47.27 |
| 1.8.15 | 13,380,097 | 48.84 | 45.03 |

### ICU compression and decoding in memory

We measured the native codecs in memory over [48 rounds](docs/decode-icu.csv), using each of the 24 possible execution orders twice. The table reports medians. Pack CPU time sums all threads. The timed intervals exclude command startup, file I/O and independent SHA-256 verification. Every restored buffer matched the source. Every encoded payload matched the corresponding command-line archive. This check is separate from the full extraction times above.

| Codec | Pack workers | Payload (bytes) | Pack (ms) | Extract (ms) | Pack CPU (ms) |
|---|---:|---:|---:|---:|---:|
| Fast 1.8.14 | 6 | 11,819,321 | 27.61 | 15.28 | 132.07 |
| Fast 1.8.15 | 6 | 11,819,321 | 28.54 | 17.15 | 132.56 |
| Hybrid 1.8.14 | 10 | 9,682,369 | 39.52 | 16.66 | 237.02 |
| Hybrid 1.8.15 | 10 | 9,639,632 | 38.49 | 18.98 | 238.08 |

### Compression and extraction by file type

Each time below sums the individual median times for the group, including a separate CLI launch for each input. For Fast and Hybrid this uses nine rounds, and for Maximum it uses three. The folder test uses a single launch per operation.

| Input | Fast pack | Hybrid pack | Fast extract | Hybrid extract |
|---|---:|---:|---:|---:|
| JPEG | 87.06 ms | 157.27 ms | 73.17 ms | 130.31 ms |
| ICU | 83.27 ms | 88.15 ms | 79.61 ms | 74.28 ms |
| TrueType | 62.54 ms | 75.43 ms | 82.17 ms | 69.76 ms |

| Input | Hybrid pack | Maximum pack | Hybrid extract | Maximum extract | Extra bytes saved by Maximum |
|---|---:|---:|---:|---:|---:|
| JPEG | 157.27 ms | 1,340.00 ms | 130.31 ms | 465.96 ms | 1,080,179 |
| ICU | 88.15 ms | 1,549.93 ms | 74.28 ms | 464.39 ms | 1,309,389 |
| TrueType | 75.43 ms | 1,152.13 ms | 69.76 ms | 194.85 ms | 551,215 |

### 171 files in one folder

The folder contained 105,234,120 bytes in 28 directories. Hybrid beat Fast on packing time in 0 of 51 rounds and on extraction time in 9 of 51. Against TAR + Zstandard -3 the counts were 4 and 37, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 56,945,801 | 0.1883 | 0.1657 | 0.1739 |
| Previous Hybrid | 3 | 57,000,165 | 0.2030 | 0.1921 | 0.3373 |
| NOP Fast | 51 | 64,599,958 | **0.1145** | **0.1393** | **0.1406** |
| NOP Maximum | 3 | **53,422,428** | 5.7561 | 1.3009 | 1.0168 |
| TAR + Zstandard -3 | 51 | 67,205,006 | 0.1467 | 0.1803 | 0.1513 |

### Folder timing ranges and memory

For individual inputs of 512 KiB or more on the native path, the macOS launcher hashes the data on a separate queue. This lets the codec schedule its own parallel work. It waits for the digest before completing the archive.

The macOS launcher can reserve up to 88 MiB of decoded data for lookahead during extraction. This limit covers only the lookahead buffer. The last two columns report the median of each round's sampled peak resident memory across the process tree. We sampled every 8 ms, so brief spikes may be missed. Time ranges show the minimum and maximum across the same rounds as the folder table.

| Configuration | Pack range (ms) | Extract range (ms) | Pack peak (MiB) | Extract peak (MiB) |
|---|---:|---:|---:|---:|
| Hybrid 1.8.15 | 155.7–254.1 | 135.4–299.1 | 331.7 | 204.2 |
| Hybrid 1.8.14 | 173.3–269.5 | 169.0–213.5 | 336.7 | 204.6 |
| Fast | 93.4–190.6 | 116.7–302.2 | 297.5 | 193.3 |
| Maximum | 3,590.4–6,672.2 | 1,059.7–1,978.2 | 769.9 | 486.8 |
| TAR + Zstandard -3 | 114.6–310.6 | 147.7–432.7 | 146.2 | 9.2 |

### 27 real inputs

We packed the same files as 27 separate inputs. Compared with Fast, Hybrid used 12.39% more time to pack and 5.70% more time to extract. Hybrid beat Fast on packing time in 0 of 9 rounds and on extraction time in 1 of 9. Against TAR + Zstandard -3 the counts were 7 and 9, respectively. Across individual inputs, Hybrid beat TAR + Zstandard -3 on archive size for 23 of 27, median packing time for 17 and median extraction time for 20.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 56,944,200 | 0.6552 | 0.5600 | 3.0139 |
| Previous Hybrid | 3 | 56,998,564 | 0.6619 | 0.5524 | 2.2814 |
| NOP Fast | 9 | 64,598,357 | **0.5830** | **0.5298** | 2.8301 |
| NOP Maximum | 3 | **53,422,875** | 8.6316 | 2.1474 | 3.5279 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.7000 | 0.6477 | **0.9737** |

### 28 inputs including 40,000 generated CSV files

This set contained 40,171 files and 105,699,720 bytes. Compared with Fast, Hybrid used 6.87% more time to pack and 1.21% more time to extract. Hybrid beat Fast on packing time in 2 of 3 rounds and on extraction time in 1 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively. With only three rounds, small timing differences may reflect system load.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 56,953,729 | 2.2305 | 3.1505 | 2.6885 |
| Previous Hybrid | 3 | 57,008,093 | **2.0681** | **2.8609** | 2.4569 |
| NOP Fast | 3 | 64,622,797 | 2.0872 | 3.1129 | 2.5431 |
| NOP Maximum | 3 | **53,432,404** | 9.4630 | 3.9005 | 3.6710 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 2.7242 | 5.5170 | **1.2392** |

For case 21 alone, Hybrid used 9,529 bytes and Fast used 24,440. The table below shows the time variation for this generated folder. These runs are already included in the 28-input totals.

| Round | Hybrid pack | Fast pack | Hybrid extract | Fast extract |
|---|---:|---:|---:|---:|
| 1 | 1.6290 s | 1.5328 s | 3.0038 s | 2.5639 s |
| 2 | 1.6023 s | 1.8094 s | 2.5579 s | 2.5579 s |
| 3 | 1.0214 s | 1.2850 s | 1.9522 s | 2.9921 s |

### Both Hybrid builds in the same rounds

Three of the original folder rounds included 1.8.14. This table uses folder medians from those same three rounds for all configurations shown.

| Build | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Previous Hybrid | 202.97 | 192.10 |
| Hybrid | 207.42 | 188.04 |
| Fast | 153.39 | 144.17 |

### Additional folder comparison

We ran another [18 folder rounds](docs/decode-folder.csv) to check the comparison with the previous development build. Each mode ran first, second and third six times. Compared with Hybrid 1.8.14, Hybrid 1.8.15 packed faster in 5 of 18 rounds and extracted faster in 11 of 18 rounds. All 54 archives matched their corresponding main-run SHA-256 digests. All 9,234 file comparisons passed. These medians and counts are separate from the main results.

| Mode | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Hybrid 1.8.14 | 210.44 | 171.64 |
| Hybrid 1.8.15 | 217.17 | 173.52 |
| Fast 1.8.15 | 129.17 | 138.42 |

### Test conditions and integrity checks

We ran local builds on an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. The native macOS launcher and optional codecs can change the timings and archive sizes compared with the Python CLI. This table shows the one-minute system load average at the start and end of each series.

| Series | Start | End |
|---|---:|---:|
| Full set | 38.85 | 13.04 |
| Additional folder rounds | 12.24 | 10.39 |
| Additional real inputs | 10.41 | 13.82 |

- We used `nop c INPUT -o ARCHIVE -m hybrid --no-progress`, substituting `fast` or `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. We timed each command from launch to exit. The test column measures archive verification separately from extraction.
- We rotated all five configurations across three complete rounds, followed by 48 additional folder rounds and six additional real-input rounds with Fast, Hybrid and TAR + Zstandard -3. The workload tables show medians of round totals. The 27-input series reuses the first three complete rounds with case 21, the generated CSV directory, excluded.
- Across **1,065 archives**, all **632,832 restored-file comparisons** matched by path, size and SHA-256. Hybrid 1.8.15 accounted for 130,260 comparisons. We included repeated trials and counted each extraction once. All directory lists matched. The 261 Fast, Maximum and previous Hybrid archives in the three complete rounds also matched the archive SHA-256 digests from the earlier run.
- Outside the timed series, the previous 1.8.14 CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed series, the public source CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed series, the development CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed runs, a separate decoder read all six JPEGs, the ICU data and the paired Mach-O packets. The portable Python reader restored the TrueType font. All nine SHA-256 digests matched the source files.
- For the nine files we also tested indexed extraction, reading previous Hybrid archives and restoring new archives from the public CLI with the native macOS build. All three checks matched the original SHA-256 values.
- The 1.8.14 development CLI restored a separate JPEG test fixture packed with `--compatible`.
- Of 3,587 altered or truncated inputs, the JPEG reader rejected 3,579 during decoding. Archive tests and extraction rejected the other 8 after a checksum mismatch.
- The trial and round CSV files label the earlier build `prior-hybrid`. The development build uses `candidate-fast`, `candidate-hybrid` and `candidate-max`. The reference is `tar-zstd3`. Trial and round times are in nanoseconds. The in-memory ICU table uses milliseconds.

## Hybrid timing comparison

On December 29, 2026 UTC, NOPECUBE LLC compared the **1.8.14 development build** with [Hybrid 1.8.13](#hybrid-jpeg-and-icu-comparison). The new Hybrid build compressed the 171-file folder to **57,000,165 bytes**. This saved **41,726 bytes** and closed 1.15% of the previous gap to Maximum. Hybrid used **3,577,737 more bytes** than Maximum. Compared with Fast, Hybrid used 50.79% more time to pack and 18.30% more time to extract.

[All 1,065 trials](docs/performance-trials.csv) · [Round totals](docs/performance-rounds.csv) · [Archive format](FORMAT.md)

Across the main series, the 12 additional file-type rounds and the 18 additional folder rounds, **1,407 archives** yielded **642,354 successful file comparisons**. This includes repeated extractions. The first three rounds of the 27-input series reuse the real files from the 28-input runs. The separate in-memory codec checks are excluded.

### Size and speed together

**Hybrid missed the combined target.** Fast had shorter median pack and extraction times on all three workloads. Hybrid saved 41,726 bytes over its predecessor on the folder. TrueType contributed 30,340 bytes, ICU contributed 10,374 and the six JPEGs contributed 1,012.

We checked whether Hybrid used at most as many bytes as Maximum and finished both packing and extraction at least as quickly as Fast in the same round. Maximum produced a constant archive size for each workload in its three rounds. The folder threshold was 53,422,428 bytes. The counts below include ties.

| Workload | Rounds | At most Maximum bytes | Pack and extract within Fast times | All three |
|---|---:|---:|---:|---:|
| 171 files in one folder | 51 | 0 | 0 | 0 |
| 27 real inputs | 9 | 0 | 0 | 0 |
| 28 inputs | 3 | 0 | 0 | 0 |

The six JPEG files and the ICU resource together account for 2,432,305 bytes of the gap on separate inputs. The other 20 inputs account for 1,143,384 bytes. Even matching Maximum on every JPEG and the ICU file would leave work on other inputs.

In the 28-input workload, Hybrid beat Fast in 0 of three packing rounds and 0 of three extraction rounds. This workload includes 40,000 generated files, so it does not establish a speed advantage for the 27 real inputs or the single folder.

### How Hybrid handles these files

The previous Hybrid build, Fast and Maximum reproduced the corresponding archive SHA-256 values from the previous benchmark for all 87 cases per mode, including repeat runs. We kept the original Fast settings.

For baseline JPEGs, six workers share one set of probability tables. The native macOS launcher now writes the record header and the JPEG payload in the same allocation, avoiding a second copy of the compressed bytes. For progressive JPEGs, it recodes eligible first-pass AC scans separately and preserves the remaining bytes. The decoder reconstructs the original Huffman codes, padding and stuffed zero bytes. It never converts coefficients to pixels.

The JPEG entropy encoder checks space once per block and fits sparse probability tables into fewer bytes. The reader detects an unused table during the symbol lookup. These changes preserve the existing JPEG frame layout.

For ICU resource tables, Hybrid groups larger string pools together and counts four sections independently while preserving the original order within each group of low bytes. The decoder schedules large compressed streams earlier. For TrueType fonts, Hybrid chooses the number of instruction tables in smaller steps and spends more compression effort on selected short streams.

The `NJD4` and `NJP1` JPEG frames and ICU `NSI2` layout 3 require version 1.8.13 or later with the relevant native codecs. Earlier frame types remain readable. Use `--compatible` to share unencrypted archives with older installations.

### JPEG frame choices and measured changes

The six JPEG archives used `NJD4` (5), `NJP1` (1), with counts in parentheses. Each input produced identical archive bytes across its nine Hybrid runs. Case numbers match the trial CSV. The table compares the three rounds that included both Hybrid builds. A positive time change means 1.8.14 took longer. The last row compares the medians of the six-file totals from those rounds.

| Case | Hybrid method | 1.8.13 bytes | 1.8.14 bytes | Bytes saved | Pack change (ms) | Extract change (ms) |
|---|---|---:|---:|---:|---:|---:|
| JPEG 5 | NJP1 | 2,345,075 | 2,344,972 | 103 | -8.79 | -4.43 |
| JPEG 6 | NJD4 | 4,328,319 | 4,328,086 | 233 | +0.08 | +0.97 |
| JPEG 7 | NJD4 | 2,380,697 | 2,380,476 | 221 | -8.13 | +4.58 |
| JPEG 12 | NJD4 | 1,240,733 | 1,240,586 | 147 | +0.25 | -0.85 |
| JPEG 13 | NJD4 | 1,062,478 | 1,062,324 | 154 | -0.76 | +0.73 |
| JPEG 19 | NJD4 | 2,024,232 | 2,024,078 | 154 | -9.80 | -0.45 |
| All six | — | 13,381,534 | 13,380,522 | 1,012 | -8.07 | +0.13 |

### JPEG, ICU and TrueType sizes

These rows compare six JPEGs, one ICU data file and one TrueType font as separate inputs. A positive number in the saved column means the new build produced a smaller archive.

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 13,381,534 | 13,380,522 | 1,012 | 12,300,343 |
| ICU | 9,692,809 | 9,682,435 | 10,374 | 8,330,309 |
| TrueType | 12,062,292 | 12,031,952 | 30,340 | 11,480,737 |

The ICU archive used `NSI2` layout 3 for 1,494 regions. The TrueType encoder used six independent streams for each of channels 9 and 11. Both files produced identical archives across the nine Hybrid runs for that input.

Across the 27 real inputs, the difference between Hybrid and Maximum was 3,575,689 bytes. These eight files accounted for 2,983,520 bytes of the difference. The other 19 inputs accounted for 592,169 bytes.

Even if Hybrid matched Maximum on all eight inputs, it would still need to save 592,169 bytes elsewhere to match the total. Cases 27 and 4 account for 445,645 of those bytes.

### Where time changed since 1.8.13

These timings use the three rounds with both Hybrid builds. We added the individual command times for each file type within each round, then took the median of the three totals.

| Input | 1.8.13 pack | 1.8.14 pack | 1.8.13 extract | 1.8.14 extract |
|---|---:|---:|---:|---:|
| JPEG | 160.79 ms | 152.72 ms | 125.45 ms | 125.58 ms |
| ICU | 73.23 ms | 77.82 ms | 60.32 ms | 70.09 ms |
| TrueType | 70.94 ms | 57.58 ms | 61.27 ms | 57.18 ms |

### Additional timing check on eight inputs

To check whether the timing changes held up, we repeated the eight inputs in a separate [12-round comparison](docs/performance-focus.csv), rotating the order of the three configurations. Each entry is the median of the round totals for that file type. The two rightmost columns count rounds in which Hybrid 1.8.14 took less time than each comparison build. These 288 additional archives matched the corresponding archive digests from the main comparison. All 288 restored files matched the originals by SHA-256. We kept these timings and counts separate from the main tables.

| Input | Operation | Hybrid 1.8.13 | Hybrid 1.8.14 | Fast 1.8.14 | Faster than 1.8.13 | Faster than Fast |
|---|---|---:|---:|---:|---:|---:|
| JPEG | Pack | 104.07 ms | 93.32 ms | 50.95 ms | 12/12 | 0/12 |
| JPEG | Extract | 79.17 ms | 79.07 ms | 42.04 ms | 7/12 | 0/12 |
| ICU | Pack | 55.55 ms | 53.82 ms | 49.49 ms | 11/12 | 0/12 |
| ICU | Extract | 57.03 ms | 56.91 ms | 58.59 ms | 6/12 | 10/12 |
| TrueType | Pack | 47.01 ms | 47.18 ms | 42.38 ms | 5/12 | 0/12 |
| TrueType | Extract | 47.39 ms | 47.39 ms | 55.37 ms | 5/12 | 12/12 |

The new build packed JPEGs faster than 1.8.13 in all 12 rounds and ICU faster in 11. Both remained slower to pack than Fast in every round. The median extraction gains over the previous build were only 0.10 ms for JPEGs and 0.12 ms for ICU. The codec-only extraction medians moved in the opposite direction, so these measurements do not establish an extraction speedup.

### Six JPEGs in memory

In [24 paired rounds](docs/performance-jpeg.csv), we alternated which version ran first. Each time is the median of the six codec calls summed within a round. These timings exclude CLI startup, file access, archive framing and SHA-256 checks. All 288 restored buffers matched the original digests and every encoded payload matched its CLI counterpart.

| Hybrid | Payload bytes | Pack (ms) | Extract (ms) |
|---|---:|---:|---:|
| 1.8.13 | 13,381,109 | 53.33 | 46.54 |
| 1.8.14 | 13,380,097 | 44.77 | 46.78 |

### ICU compression and decoding in memory

We measured the native codecs in memory over [48 rounds](docs/performance-icu.csv), using each of the 24 possible execution orders twice. The table reports medians. Pack CPU time sums all threads. The timed intervals exclude command startup, file I/O and independent SHA-256 verification. Every restored buffer matched the source. Every encoded payload matched the corresponding command-line archive. This check is separate from the full extraction times above.

| Codec | Pack workers | Payload (bytes) | Pack (ms) | Extract (ms) | Pack CPU (ms) |
|---|---:|---:|---:|---:|---:|
| Fast 1.8.13 | 6 | 11,819,321 | 24.00 | 13.09 | 117.43 |
| Fast 1.8.14 | 6 | 11,819,321 | 24.01 | 13.61 | 118.49 |
| Hybrid 1.8.13 | 10 | 9,692,743 | 31.28 | 14.01 | 234.70 |
| Hybrid 1.8.14 | 10 | 9,682,369 | 30.32 | 14.35 | 231.09 |

### Compression and extraction by file type

Each time below sums the individual median times for the group, including a separate CLI launch for each input. For Fast and Hybrid this uses nine rounds, and for Maximum it uses three. The folder test uses a single launch per operation.

| Input | Fast pack | Hybrid pack | Fast extract | Hybrid extract |
|---|---:|---:|---:|---:|
| JPEG | 51.41 ms | 94.85 ms | 43.90 ms | 82.33 ms |
| ICU | 49.84 ms | 53.82 ms | 57.94 ms | 60.56 ms |
| TrueType | 44.00 ms | 47.61 ms | 56.71 ms | 48.52 ms |

| Input | Hybrid pack | Maximum pack | Hybrid extract | Maximum extract | Extra bytes saved by Maximum |
|---|---:|---:|---:|---:|---:|
| JPEG | 94.85 ms | 1,198.77 ms | 82.33 ms | 414.92 ms | 1,080,179 |
| ICU | 53.82 ms | 1,789.53 ms | 60.56 ms | 567.24 ms | 1,352,126 |
| TrueType | 47.61 ms | 1,260.38 ms | 48.52 ms | 189.64 ms | 551,215 |

### 171 files in one folder

The folder contained 105,234,120 bytes in 28 directories. Hybrid beat Fast on packing time in 0 of 51 rounds and on extraction time in 0 of 51. Against TAR + Zstandard -3 the counts were 2 and 41, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 57,000,165 | 0.1370 | 0.1386 | 0.1411 |
| Previous Hybrid | 3 | 57,041,891 | 0.1744 | 0.1524 | 0.1677 |
| NOP Fast | 51 | 64,599,958 | **0.0909** | **0.1171** | **0.1217** |
| NOP Maximum | 3 | **53,422,428** | 4.2256 | 1.0738 | 0.9659 |
| TAR + Zstandard -3 | 51 | 67,205,015 | 0.1056 | 0.1431 | 0.1308 |

### Folder timing ranges and memory

For individual inputs of 512 KiB or more on the native path, the macOS launcher hashes the data on a separate queue. This lets the codec schedule its own parallel work. It waits for the digest before completing the archive.

The macOS launcher can reserve up to 88 MiB of decoded data for lookahead during extraction. This limit covers only the lookahead buffer. The last two columns report the median of each round's sampled peak resident memory across the process tree. We sampled every 8 ms, so brief spikes may be missed. Time ranges show the minimum and maximum across the same rounds as the folder table.

| Configuration | Pack range (ms) | Extract range (ms) | Pack peak (MiB) | Extract peak (MiB) |
|---|---:|---:|---:|---:|
| Hybrid 1.8.14 | 129.7–198.4 | 129.3–168.1 | 330.9 | 204.6 |
| Hybrid 1.8.13 | 173.3–197.9 | 148.1–179.5 | 333.8 | 204.3 |
| Fast | 84.1–131.3 | 107.6–162.5 | 298.9 | 194.0 |
| Maximum | 3,439.2–5,049.6 | 1,049.3–1,132.4 | 775.2 | 487.4 |
| TAR + Zstandard -3 | 96.9–179.9 | 135.2–383.7 | 146.0 | 9.1 |

### 27 real inputs

We packed the same files as 27 separate inputs. Compared with Fast, Hybrid used 15.57% more time to pack and 9.62% more time to extract. Hybrid beat Fast on packing time in 0 of 9 rounds and on extraction time in 2 of 9. Against TAR + Zstandard -3 the counts were 7 and 9, respectively. Across individual inputs, Hybrid beat TAR + Zstandard -3 on archive size for 23 of 27, median packing time for 18 and median extraction time for 21.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 56,998,564 | 0.3874 | 0.3557 | 1.4302 |
| Previous Hybrid | 3 | 57,040,290 | 0.5823 | 0.4999 | 2.0291 |
| NOP Fast | 9 | 64,598,357 | **0.3352** | **0.3245** | 1.3446 |
| NOP Maximum | 3 | **53,422,875** | 7.8232 | 1.9891 | 3.3399 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.4027 | 0.4104 | **0.5899** |

### 28 inputs including 40,000 generated CSV files

This set contained 40,171 files and 105,699,720 bytes. Compared with Fast, Hybrid used 0.69% more time to pack and 8.65% more time to extract. Hybrid beat Fast on packing time in 0 of 3 rounds and on extraction time in 0 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively. With only three rounds, small timing differences may reflect system load.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 57,008,093 | 1.6078 | 2.6895 | 2.3316 |
| Previous Hybrid | 3 | 57,049,819 | 1.6818 | **2.4077** | 2.1889 |
| NOP Fast | 3 | 64,622,797 | **1.5967** | 2.4754 | 1.9639 |
| NOP Maximum | 3 | **53,432,404** | 9.4266 | 4.5126 | 3.5368 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 3.0369 | 5.7610 | **0.9893** |

For case 21 alone, Hybrid used 9,529 bytes and Fast used 24,440. The table below shows the time variation for this generated folder. These runs are already included in the 28-input totals.

| Round | Hybrid pack | Fast pack | Hybrid extract | Fast extract |
|---|---:|---:|---:|---:|
| 1 | 0.9854 s | 1.0705 s | 2.2056 s | 1.9751 s |
| 2 | 1.1980 s | 1.1439 s | 2.3817 s | 2.1474 s |
| 3 | 0.8685 s | 0.7031 s | 1.9131 s | 1.7496 s |

### Both Hybrid builds in the same rounds

Three of the original folder rounds included 1.8.13. This table uses folder medians from those same three rounds for all configurations shown.

| Build | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Previous Hybrid | 174.43 | 152.39 |
| Hybrid | 181.92 | 154.99 |
| Fast | 130.95 | 133.83 |

### Additional folder comparison

We ran another [18 folder rounds](docs/performance-folder.csv) to check the comparison with the previous development build. Each mode ran first, second and third six times. Compared with Hybrid 1.8.13, Hybrid 1.8.14 packed faster in 13 of 18 rounds and extracted faster in 11 of 18 rounds. All 54 archives matched their corresponding main-run SHA-256 digests. All 9,234 file comparisons passed. These medians and counts are separate from the main results.

| Mode | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Hybrid 1.8.13 | 145.89 | 144.61 |
| Hybrid 1.8.14 | 139.80 | 148.68 |
| Fast 1.8.14 | 94.15 | 132.26 |

### Test conditions and integrity checks

We ran local builds on an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. The native macOS launcher and optional codecs can change the timings and archive sizes compared with the Python CLI. This table shows the one-minute system load average at the start and end of each series.

| Series | Start | End |
|---|---:|---:|
| Full set | 20.27 | 13.92 |
| Additional folder rounds | 13.92 | 10.57 |
| Additional real inputs | 10.57 | 7.06 |

- We used `nop c INPUT -o ARCHIVE -m hybrid --no-progress`, substituting `fast` or `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. We timed each command from launch to exit. The test column measures archive verification separately from extraction.
- We rotated all five configurations across three complete rounds, followed by 48 additional folder rounds and six additional real-input rounds with Fast, Hybrid and TAR + Zstandard -3. The workload tables show medians of round totals. The 27-input series reuses the first three complete rounds with case 21, the generated CSV directory, excluded.
- Across **1,065 archives**, all **632,832 restored-file comparisons** matched by path, size and SHA-256. Hybrid 1.8.14 accounted for 130,260 comparisons. We included repeated trials and counted each extraction once. All directory lists matched. The 261 Fast, Maximum and previous Hybrid archives in the three complete rounds also matched the archive SHA-256 digests from the earlier run.
- Outside the timed series, the previous 1.8.13 CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed series, the public source CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed series, the development CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed runs, a separate decoder read all six JPEGs, the ICU data and the paired Mach-O packets. The portable Python reader restored the TrueType font. All nine SHA-256 digests matched the source files.
- For the nine files we also tested indexed extraction, reading previous Hybrid archives and restoring new archives from the public CLI with the native macOS build. All three checks matched the original SHA-256 values.
- The 1.8.13 development CLI restored a separate JPEG test fixture packed with `--compatible`.
- Of 3,587 altered or truncated inputs, the JPEG reader rejected 3,579 during decoding. Archive tests and extraction rejected the other 8 after a checksum mismatch.
- The trial and round CSV files label the earlier build `prior-hybrid`. The development build uses `candidate-fast`, `candidate-hybrid` and `candidate-max`. The reference is `tar-zstd3`. Trial and round times are in nanoseconds. The in-memory ICU table uses milliseconds.

## Hybrid JPEG and ICU comparison

On December 29, 2026 UTC, NOPECUBE LLC compared the **1.8.13 development build** with [Hybrid 1.8.12](#hybrid-pipeline-comparison). The new Hybrid build compressed the 171-file folder to **57,041,891 bytes**. This saved **496,537 bytes** and closed 12.06% of the previous gap to Maximum. Hybrid used **3,619,463 more bytes** than Maximum. Compared with Fast, Hybrid used 67.02% more time to pack and 20.83% more time to extract.

[All 1,065 trials](docs/spectrum-trials.csv) · [Round totals](docs/spectrum-rounds.csv) · [Archive format](FORMAT.md)

Across the main series, the 12 additional file-type rounds and the 18 additional folder rounds, **1,407 archives** yielded **642,354 successful file comparisons**. This includes repeated extractions. The first three rounds of the 27-input series reuse the real files from the 28-input runs. The separate in-memory codec checks are excluded.

### Size and speed together

We checked whether Hybrid used at most as many bytes as Maximum and finished both packing and extraction at least as quickly as Fast in the same round. Maximum produced a constant archive size for each workload in its three rounds. The folder threshold was 53,422,428 bytes. The counts below include ties.

| Workload | Rounds | At most Maximum bytes | Pack and extract within Fast times | All three |
|---|---:|---:|---:|---:|
| 171 files in one folder | 51 | 0 | 0 | 0 |
| 27 real inputs | 9 | 0 | 0 | 0 |
| 28 inputs | 3 | 0 | 1 | 0 |

The six JPEG files and the ICU resource together account for 2,443,691 bytes of the gap on separate inputs. The other 20 inputs account for 1,173,724 bytes. Even matching Maximum on every JPEG and the ICU file would leave work on other inputs.

On the 28-input workload, Hybrid had a lower median time than Fast for both operations. It won just one of the three packing rounds. This workload includes 40,000 generated files, so it does not establish a speed advantage for the 27 real inputs or the single folder.

### How Hybrid handles these files

For baseline JPEGs, six workers can share one set of probability tables. Hybrid chooses a table using the position in the block, the number of remaining coefficients and the width of the previous value. For progressive JPEGs, it recodes eligible first-pass AC scans separately and preserves the remaining bytes. The decoder reconstructs the original Huffman codes, padding and stuffed zero bytes. It never converts coefficients to pixels.

For ICU resource tables, Hybrid groups low bytes by their matching high byte. Selected regions store differences between successive low bytes. The reader reverses the differences in parallel with other decompression work. The stored layout identifies when the extra step is required.

The new `NJD4` and `NJP1` JPEG frames and ICU `NSI2` layout 3 require the 1.8.13 reader with the relevant native codecs. Earlier frame types remain readable. Use `--compatible` to share unencrypted archives with older installations.

### JPEG frame choices and measured changes

The six JPEG archives used `NJD4` (5), `NJP1` (1), with counts in parentheses. Each input produced identical archive bytes across its nine Hybrid runs. Case numbers match the trial CSV. The table compares the three rounds that included both Hybrid builds. A positive time change means 1.8.13 took longer. The last row compares the medians of the six-file totals from those rounds.

| Case | Hybrid method | 1.8.12 bytes | 1.8.13 bytes | Bytes saved | Pack change (ms) | Extract change (ms) |
|---|---|---:|---:|---:|---:|---:|
| JPEG 5 | NJP1 | 2,466,639 | 2,345,075 | 121,564 | +6.32 | +3.14 |
| JPEG 6 | NJD4 | 4,387,730 | 4,328,319 | 59,411 | +0.81 | -1.66 |
| JPEG 7 | NJD4 | 2,439,584 | 2,380,697 | 58,887 | +1.12 | +1.05 |
| JPEG 12 | NJD4 | 1,290,531 | 1,240,733 | 49,798 | +0.36 | -1.53 |
| JPEG 13 | NJD4 | 1,096,755 | 1,062,478 | 34,277 | +1.07 | +0.49 |
| JPEG 19 | NJD4 | 2,091,533 | 2,024,232 | 67,301 | +7.60 | +1.29 |
| All six | — | 13,772,772 | 13,381,534 | 391,238 | +19.20 | +5.45 |

### JPEG, ICU and TrueType sizes

These rows compare six JPEGs, one ICU data file and one TrueType font as separate inputs. A positive number in the saved column means the new build produced a smaller archive.

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 13,772,772 | 13,381,534 | 391,238 | 12,300,343 |
| ICU | 9,798,108 | 9,692,809 | 105,299 | 8,330,309 |
| TrueType | 12,062,292 | 12,062,292 | 0 | 11,480,737 |

The ICU archive used `NSI2` layout 3 for 1,494 regions. The TrueType archive used three-byte rANS contexts for opcodes and the high bytes of PUSH words. It used Brotli for the other operand bytes. It used six independent streams for each of channels 9 and 11. Both files produced identical archives across the nine Hybrid runs for that input.

Across the 27 real inputs, the difference between Hybrid and Maximum was 3,617,415 bytes. These eight files accounted for 3,025,246 bytes of the difference. The other 19 inputs accounted for 592,169 bytes.

Even if Hybrid matched Maximum on all eight inputs, it would still need to save 592,169 bytes elsewhere to match the total. Cases 27 and 4 account for 445,645 of those bytes.

### Where time changed since 1.8.12

These timings use the three rounds with both Hybrid builds. We added the individual command times for each file type within each round, then took the median of the three totals.

| Input | 1.8.12 pack | 1.8.13 pack | 1.8.12 extract | 1.8.13 extract |
|---|---:|---:|---:|---:|
| JPEG | 101.15 ms | 120.36 ms | 80.99 ms | 86.44 ms |
| ICU | 67.17 ms | 58.21 ms | 58.70 ms | 59.54 ms |
| TrueType | 49.93 ms | 55.67 ms | 48.89 ms | 49.73 ms |

### Additional timing check on eight inputs

To check whether the timing changes held up, we repeated the eight inputs in a separate [12-round comparison](docs/spectrum-focus.csv), rotating the order of the three configurations. Each entry is the median of the round totals for that file type. The two rightmost columns count rounds in which Hybrid 1.8.13 took less time than each comparison build. These 288 additional archives matched the corresponding archive digests from the main comparison. All 288 restored files matched the originals by SHA-256. We kept these timings and counts separate from the main tables.

| Input | Operation | Hybrid 1.8.12 | Hybrid 1.8.13 | Fast 1.8.13 | Faster than 1.8.12 | Faster than Fast |
|---|---|---:|---:|---:|---:|---:|
| JPEG | Pack | 96.64 ms | 113.85 ms | 55.87 ms | 0/12 | 0/12 |
| JPEG | Extract | 78.36 ms | 84.17 ms | 49.14 ms | 0/12 | 0/12 |
| ICU | Pack | 57.76 ms | 59.59 ms | 51.32 ms | 4/12 | 0/12 |
| ICU | Extract | 59.02 ms | 58.70 ms | 58.53 ms | 8/12 | 7/12 |
| TrueType | Pack | 50.11 ms | 51.25 ms | 44.17 ms | 4/12 | 0/12 |
| TrueType | Extract | 48.68 ms | 49.57 ms | 57.77 ms | 5/12 | 10/12 |

Compared with Hybrid 1.8.12, the six JPEGs saved 391,238 bytes. The cost was higher median processing time across the six commands, from 96.64 to 113.85 ms for compression and from 78.36 to 84.17 ms for extraction. The ICU file saved 105,299 bytes. End-to-end extraction took 58.70 ms versus 59.02 ms previously and 58.53 ms for Fast. The in-memory test below shows that the additional transform cost remains measurable.

### ICU compression and decoding in memory

We measured the native codecs in memory over [48 rounds](docs/spectrum-icu.csv), using each of the 24 possible execution orders twice. The table reports medians. Pack CPU time sums all threads. The timed intervals exclude command startup, file I/O and independent SHA-256 verification. Every restored buffer matched the source. Every encoded payload matched the corresponding command-line archive. This check is separate from the full extraction times above.

| Codec | Pack workers | Payload (bytes) | Pack (ms) | Extract (ms) | Pack CPU (ms) |
|---|---:|---:|---:|---:|---:|
| Fast 1.8.12 | 6 | 11,819,321 | 25.70 | 14.27 | 126.32 |
| Fast 1.8.13 | 6 | 11,819,321 | 26.72 | 14.69 | 130.02 |
| Hybrid 1.8.12 | 10 | 9,798,042 | 33.59 | 14.77 | 234.51 |
| Hybrid 1.8.13 | 10 | 9,692,743 | 34.94 | 15.80 | 241.36 |

Hybrid took 34.94 ms to encode ICU data in memory, up from 33.59 ms. Decoding took 15.80 ms, up from 14.77 ms. These figures describe the native codec alone.

### Compression and extraction by file type

Each time below sums the individual median times for the group, including a separate CLI launch for each input. For Fast and Hybrid this uses nine rounds, and for Maximum it uses three. The folder test uses a single launch per operation.

| Input | Fast pack | Hybrid pack | Fast extract | Hybrid extract |
|---|---:|---:|---:|---:|
| JPEG | 55.81 ms | 111.17 ms | 50.89 ms | 84.77 ms |
| ICU | 55.12 ms | 63.48 ms | 57.79 ms | 58.13 ms |
| TrueType | 45.46 ms | 51.38 ms | 57.43 ms | 49.30 ms |

| Input | Hybrid pack | Maximum pack | Hybrid extract | Maximum extract | Extra bytes saved by Maximum |
|---|---:|---:|---:|---:|---:|
| JPEG | 111.17 ms | 875.90 ms | 84.77 ms | 320.70 ms | 1,081,191 |
| ICU | 63.48 ms | 1,214.94 ms | 58.13 ms | 429.03 ms | 1,362,500 |
| TrueType | 51.38 ms | 990.24 ms | 49.30 ms | 169.52 ms | 581,555 |

### 171 files in one folder

The folder contained 105,234,120 bytes in 28 directories. Hybrid beat Fast on packing time in 0 of 51 rounds and on extraction time in 7 of 51. Against TAR + Zstandard -3 the counts were 2 and 42, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 57,041,891 | 0.1665 | 0.1489 | 0.1571 |
| Previous Hybrid | 3 | 57,538,428 | 0.1637 | 0.1354 | 0.1454 |
| NOP Fast | 51 | 64,599,958 | **0.0997** | **0.1232** | **0.1359** |
| NOP Maximum | 3 | **53,422,428** | 2.8002 | 0.8915 | 0.7837 |
| TAR + Zstandard -3 | 51 | 67,205,036 | 0.1220 | 0.1610 | 0.1370 |

### Folder timing ranges and memory

For individual inputs of 512 KiB or more on the native path, the macOS launcher hashes the data on a separate queue. This lets the codec schedule its own parallel work. It waits for the digest before completing the archive.

The macOS launcher can reserve up to 88 MiB of decoded data for lookahead during extraction. This limit covers only the lookahead buffer. The last two columns report the median of each round's sampled peak resident memory across the process tree. We sampled every 8 ms, so brief spikes may be missed. Time ranges show the minimum and maximum across the same rounds as the folder table.

| Configuration | Pack range (ms) | Extract range (ms) | Pack peak (MiB) | Extract peak (MiB) |
|---|---:|---:|---:|---:|
| Hybrid 1.8.13 | 137.8–248.6 | 133.7–189.7 | 328.1 | 203.1 |
| Hybrid 1.8.12 | 141.1–204.7 | 125.4–138.9 | 331.5 | 179.8 |
| Fast | 87.4–133.0 | 110.5–177.1 | 298.4 | 195.3 |
| Maximum | 2,665.6–3,254.8 | 890.5–941.1 | 770.7 | 498.2 |
| TAR + Zstandard -3 | 98.0–257.5 | 136.7–274.5 | 150.2 | 9.1 |

### 27 real inputs

We packed the same files as 27 separate inputs. Compared with Fast, Hybrid used 18.49% more time to pack and 6.25% more time to extract. Hybrid beat Fast on packing time in 0 of 9 rounds and on extraction time in 1 of 9. Against TAR + Zstandard -3 the counts were 0 and 8, respectively. Across individual inputs, Hybrid beat TAR + Zstandard -3 on archive size for 23 of 27, median packing time for 16 and median extraction time for 19.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 57,040,290 | 0.4372 | 0.3763 | 1.5174 |
| Previous Hybrid | 3 | 57,536,827 | 0.4301 | 0.3703 | 1.6482 |
| NOP Fast | 9 | 64,598,357 | **0.3690** | **0.3542** | 1.4486 |
| NOP Maximum | 3 | **53,422,875** | 5.9643 | 1.5586 | 2.4717 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.3940 | 0.3942 | **0.6000** |

### 28 inputs including 40,000 generated CSV files

This set contained 40,171 files and 105,699,720 bytes. Compared with Fast, Hybrid used 1.96% less time to pack and 8.86% less time to extract. Hybrid beat Fast on packing time in 1 of 3 rounds and on extraction time in 3 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively. With only three rounds, small timing differences may reflect system load.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 57,049,819 | **1.1976** | **1.9762** | 1.6622 |
| Previous Hybrid | 3 | 57,546,356 | 1.4579 | 2.0966 | 1.7933 |
| NOP Fast | 3 | 64,622,797 | 1.2215 | 2.1683 | 1.6028 |
| NOP Maximum | 3 | **53,432,404** | 6.7859 | 3.1175 | 2.6074 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 1.9767 | 3.7290 | **0.7701** |

For case 21 alone, Hybrid used 9,529 bytes and Fast used 24,440. The table below shows the time variation for this generated folder. These runs are already included in the 28-input totals.

| Round | Hybrid pack | Fast pack | Hybrid extract | Fast extract |
|---|---:|---:|---:|---:|
| 1 | 0.8043 s | 0.9416 s | 1.6617 s | 1.9380 s |
| 2 | 0.7616 s | 0.7890 s | 1.5638 s | 1.7476 s |
| 3 | 0.7390 s | 0.8230 s | 1.5776 s | 1.8029 s |

### Both Hybrid builds in the same rounds

Three of the original folder rounds included 1.8.12. This table uses folder medians from those same three rounds for all configurations shown.

| Build | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Previous Hybrid | 163.67 | 135.45 |
| Hybrid | 179.84 | 143.98 |
| Fast | 113.90 | 124.68 |

### Additional folder comparison

We ran another [18 folder rounds](docs/spectrum-folder.csv) to check the comparison with the previous development build. Each mode ran first, second and third six times. Compared with Hybrid 1.8.12, Hybrid 1.8.13 packed faster in 7 of 18 rounds and extracted faster in 5 of 18 rounds. All 54 archives matched their corresponding main-run SHA-256 digests. All 9,234 file comparisons passed. These medians and counts are separate from the main results.

| Mode | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Hybrid 1.8.12 | 157.44 | 142.35 |
| Hybrid 1.8.13 | 170.93 | 155.60 |
| Fast 1.8.13 | 101.82 | 135.97 |

### Test conditions and integrity checks

We ran local builds on an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. The native macOS launcher and optional codecs can change the timings and archive sizes compared with the Python CLI. This table shows the one-minute system load average at the start and end of each series.

| Series | Start | End |
|---|---:|---:|
| Full set | 8.14 | 5.95 |
| Additional folder rounds | 6.20 | 7.96 |
| Additional real inputs | 7.96 | 6.60 |

- We used `nop c INPUT -o ARCHIVE -m hybrid --no-progress`, substituting `fast` or `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. We timed each command from launch to exit. The test column measures archive verification separately from extraction.
- We rotated all five configurations across three complete rounds, followed by 48 additional folder rounds and six additional real-input rounds with Fast, Hybrid and TAR + Zstandard -3. The workload tables show medians of round totals. The 27-input series reuses the first three complete rounds with case 21, the generated CSV directory, excluded.
- Across **1,065 archives**, all **632,832 restored-file comparisons** matched by path, size and SHA-256. Hybrid 1.8.13 accounted for 130,260 comparisons. We included repeated trials and counted each extraction once. All directory lists matched. The 261 Fast, Maximum and previous Hybrid archives in the three complete rounds also matched the archive SHA-256 digests from the earlier run.
- Outside the timed series, the public source CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed series, the development CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed runs, a separate decoder read all six JPEGs, the ICU data and the paired Mach-O packets. The portable Python reader restored the TrueType font. All nine SHA-256 digests matched the source files.
- For the nine files we also tested indexed extraction, reading previous Hybrid archives and restoring new archives from the public CLI with the native macOS build. All three checks matched the original SHA-256 values.
- The 1.8.12 development CLI restored a separate JPEG test fixture packed with `--compatible`.
- Of 3,587 altered or truncated inputs, the JPEG reader rejected 3,578 during decoding. Archive tests and extraction rejected the other 9 after a checksum mismatch.
- The trial and round CSV files label the earlier build `prior-hybrid`. The development build uses `candidate-fast`, `candidate-hybrid` and `candidate-max`. The reference is `tar-zstd3`. Raw times are in nanoseconds.

## Hybrid pipeline comparison

On December 29, 2026 UTC, NOPECUBE LLC compared the **1.8.12 development build** with [Hybrid 1.8.11](#hybrid-prediction-comparison). The new Hybrid build compressed the 171-file folder to **57,538,428 bytes**. This saved **154,171 bytes** and closed 3.61% of the previous gap to Maximum. Hybrid used **4,116,000 more bytes** than Maximum. Compared with Fast, Hybrid used 52.95% more time to pack and 5.65% more time to extract.

[All 1,065 trials](docs/pipeline-trials.csv) · [Round totals](docs/pipeline-rounds.csv) · [Archive format](FORMAT.md)

### Final build recheck

After the main series we found a font where the middle sample compressed well but the full PUSH high-byte channel exceeded the rANS buffer. The final encoder retries that channel with Brotli and keeps the rest of the font transform. Both readers restored this synthetic fixture.

We repeated the three workloads with the final build in [three fresh rounds](docs/pipeline-recheck.csv). All 174 NOP archives matched the earlier archive digests, and all 363,078 file comparisons passed across the 261 archives. The table gives median round totals. We kept this shorter series separate from the main measurements below.

| Workload | Mode | Bytes | Pack (ms) | Extract (ms) |
|---|---|---:|---:|---:|
| 171-file folder | Hybrid | 57,538,428 | 141.84 | 144.62 |
| 171-file folder | Fast | 64,599,958 | 108.47 | 135.90 |
| 171-file folder | TAR + Zstandard -3 | 67,205,013 | 153.52 | 165.67 |
| 27 real inputs | Hybrid | 57,536,827 | 425.42 | 379.05 |
| 27 real inputs | Fast | 64,598,357 | 373.18 | 361.83 |
| 27 real inputs | TAR + Zstandard -3 | 67,189,136 | 394.24 | 426.39 |
| 28 inputs | Hybrid | 57,546,356 | 1,187.90 | 1,923.60 |
| 28 inputs | Fast | 64,622,797 | 1,098.74 | 2,437.95 |
| 28 inputs | TAR + Zstandard -3 | 67,436,369 | 2,110.58 | 3,659.09 |

The 28-input extraction order reversed between the two three-round runs. Fast had the lower median in the main series and Hybrid in the recheck. That workload includes creating 40,000 small files. The shorter recheck also put Hybrid ahead of TAR + Zstandard on folder creation, while the longer 51-round comparison favored TAR + Zstandard. These results do not establish a consistent lead.

Across the main series, the 12 extra file-type rounds, the 18 extra folder rounds and this final recheck, **1,668 archives** yielded **1,005,432 successful file comparisons**. These counts include repeated extractions. The 27-input figures reuse the real files from the 28-input runs.

### Size and speed together

We checked whether Hybrid used at most as many bytes as Maximum and finished both packing and extraction at least as quickly as Fast in the same round. Maximum produced a constant archive size for each workload in its three rounds. The folder threshold was 53,422,428 bytes. The counts below include ties.

| Workload | Rounds | At most Maximum bytes | Pack and extract within Fast times | All three |
|---|---:|---:|---:|---:|
| 171 files in one folder | 51 | 0 | 0 | 0 |
| 27 real inputs | 9 | 0 | 0 | 0 |
| 28 inputs | 3 | 0 | 0 | 0 |

The largest packing cost for Hybrid in the separate 12-round check came from the six JPEGs. Hybrid spent 95.57 ms on them and Fast spent 53.84 ms. The JPEG files and the ICU data together still account for 2,940,228 bytes of the gap on separate inputs. Matching Fast on ICU alone would leave a substantial JPEG cost.

### How Hybrid handles these files

On macOS, the ICU reader starts reconstructing each range as soon as its low and high bytes are available. It can expand up to ten pieces at once. This helps both Fast and Hybrid. Hybrid limits the search window for low dictionary bytes and searches smaller mixed tables more deeply. After checking for sparse regions, the native launcher writes contiguous file data in a single request and retries short writes.

For TrueType, Hybrid uses the preceding three bytes to select a probability model for instruction opcodes and eligible high bytes of PUSH words. The JPEG encoder rounds symbol frequencies individually and adjusts the largest frequency so that every observed symbol retains a slot. For eligible Mach-O files, Hybrid groups corresponding portions of related slices into eight independently decodable packets.

Three-byte TrueType contexts and paired Mach-O packets require the 1.8.12 reader with the corresponding codecs. The ICU and JPEG layouts are unchanged from 1.8.11. Use `--compatible` when sharing unencrypted archives with older installations.

### JPEG frame choices and measured changes

The six JPEG archives used `NJD3` (5), `NJE1` (1), with counts in parentheses. Each input produced identical archive bytes across its nine Hybrid runs. Case numbers match the trial CSV. The table compares the three rounds that included both Hybrid builds. A positive time change means 1.8.12 took longer. The last row compares the medians of the six-file totals from those rounds.

| Case | Hybrid method | 1.8.11 bytes | 1.8.12 bytes | Bytes saved | Pack change (ms) | Extract change (ms) |
|---|---|---:|---:|---:|---:|---:|
| JPEG 5 | NJE1 | 2,466,639 | 2,466,639 | 0 | -0.11 | +0.31 |
| JPEG 6 | NJD3 | 4,391,379 | 4,387,730 | 3,649 | +0.18 | +1.07 |
| JPEG 7 | NJD3 | 2,440,930 | 2,439,584 | 1,346 | -0.66 | -0.26 |
| JPEG 12 | NJD3 | 1,291,173 | 1,290,531 | 642 | +0.41 | -0.00 |
| JPEG 13 | NJD3 | 1,097,157 | 1,096,755 | 402 | -0.35 | -0.05 |
| JPEG 19 | NJD3 | 2,093,092 | 2,091,533 | 1,559 | +0.30 | -0.63 |
| All six | — | 13,780,370 | 13,772,772 | 7,598 | +6.76 | +0.94 |

### JPEG, ICU and TrueType sizes

These rows compare six JPEGs, one ICU data file and one TrueType font as separate inputs. A positive number in the saved column means the new build produced a smaller archive.

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 13,780,370 | 13,772,772 | 7,598 | 12,300,343 |
| ICU | 9,811,784 | 9,798,108 | 13,676 | 8,330,309 |
| TrueType | 12,149,711 | 12,062,292 | 87,419 | 11,480,737 |

The ICU archive used `NSI2`. The TrueType archive used three-byte rANS contexts for opcodes and the high bytes of PUSH words. It used Brotli for the other operand bytes. It used six independent streams for each of channels 9 and 11. Both files produced identical archives across the nine Hybrid runs for that input.

Across the 27 real inputs, the difference between Hybrid and Maximum was 4,113,952 bytes. These eight files accounted for 3,521,783 bytes of the difference. The other 19 inputs accounted for 592,169 bytes.

Even if Hybrid matched Maximum on all eight inputs, it would still need to save 592,169 bytes elsewhere to match the total. Cases 27 and 4 account for 445,645 of those bytes.

### Where time changed since 1.8.11

These timings use the three rounds with both Hybrid builds. We added the individual command times for each file type within each round, then took the median of the three totals.

| Input | 1.8.11 pack | 1.8.12 pack | 1.8.11 extract | 1.8.12 extract |
|---|---:|---:|---:|---:|
| JPEG | 93.45 ms | 100.22 ms | 74.94 ms | 75.87 ms |
| ICU | 66.82 ms | 60.33 ms | 64.77 ms | 59.47 ms |
| TrueType | 52.16 ms | 50.57 ms | 53.07 ms | 49.19 ms |

### Additional timing check on eight inputs

To check whether the timing changes held up, we repeated the eight inputs in a separate [12-round comparison](docs/pipeline-focus.csv), rotating the order of the three configurations. Each entry is the median of the round totals for that file type. The two rightmost columns count rounds in which Hybrid 1.8.12 took less time than each comparison build. These 288 additional archives matched the corresponding archive digests from the main comparison. All 288 restored files matched the originals by SHA-256. We kept these timings and counts separate from the main tables.

| Input | Operation | Hybrid 1.8.11 | Hybrid 1.8.12 | Fast 1.8.12 | Faster than 1.8.11 | Faster than Fast |
|---|---|---:|---:|---:|---:|---:|
| JPEG | Pack | 93.25 ms | 95.57 ms | 53.84 ms | 6/12 | 0/12 |
| JPEG | Extract | 78.43 ms | 77.68 ms | 48.78 ms | 5/12 | 0/12 |
| ICU | Pack | 59.82 ms | 60.09 ms | 51.01 ms | 6/12 | 2/12 |
| ICU | Extract | 61.03 ms | 58.32 ms | 58.11 ms | 10/12 | 6/12 |
| TrueType | Pack | 51.60 ms | 49.60 ms | 43.46 ms | 6/12 | 1/12 |
| TrueType | Extract | 49.59 ms | 49.89 ms | 56.10 ms | 5/12 | 10/12 |

For the ICU file, median extraction time fell from 61.03 to 58.32 ms. Fast took 58.11 ms. Hybrid beat Fast in 6 of the 12 rounds. This result provides no clear speed advantage over Fast.

### ICU compression and decoding in memory

We measured the native codecs in memory over [48 rounds](docs/pipeline-icu.csv), using each of the 24 possible execution orders twice. The table reports medians. Pack CPU time sums all threads. The timed intervals exclude command startup, file I/O and independent SHA-256 verification. The new decoder helped both modes. Hybrid decoded the file in 13.36 ms, down from 17.41 ms. Its compression time increased from 28.92 to 29.56 ms. Every restored buffer matched the source. Every encoded payload matched the corresponding command-line archive. This check is separate from the full extraction times above.

| Codec | Pack workers | Payload (bytes) | Pack (ms) | Extract (ms) | Pack CPU (ms) |
|---|---:|---:|---:|---:|---:|
| Fast 1.8.11 | 6 | 11,819,321 | 23.41 | 15.61 | 116.38 |
| Fast 1.8.12 | 6 | 11,819,321 | 23.36 | 12.73 | 116.72 |
| Hybrid 1.8.11 | 10 | 9,811,718 | 28.92 | 17.41 | 229.32 |
| Hybrid 1.8.12 | 10 | 9,798,042 | 29.56 | 13.36 | 229.81 |

### Compression and extraction by file type

Each time below sums the individual median times for the group, including a separate CLI launch for each input. For Fast and Hybrid this uses nine rounds, and for Maximum it uses three. The folder test uses a single launch per operation.

| Input | Fast pack | Hybrid pack | Fast extract | Hybrid extract |
|---|---:|---:|---:|---:|
| JPEG | 54.57 ms | 93.68 ms | 48.60 ms | 77.67 ms |
| ICU | 52.04 ms | 60.33 ms | 58.30 ms | 59.07 ms |
| TrueType | 44.55 ms | 50.57 ms | 57.53 ms | 50.09 ms |

| Input | Hybrid pack | Maximum pack | Hybrid extract | Maximum extract | Extra bytes saved by Maximum |
|---|---:|---:|---:|---:|---:|
| JPEG | 93.68 ms | 848.63 ms | 77.67 ms | 311.84 ms | 1,472,429 |
| ICU | 60.33 ms | 1,233.46 ms | 59.07 ms | 416.47 ms | 1,467,799 |
| TrueType | 50.57 ms | 965.55 ms | 50.09 ms | 168.50 ms | 581,555 |

### 171 files in one folder

The folder contained 105,234,120 bytes in 28 directories. Hybrid beat Fast on packing time in 0 of 51 rounds and on extraction time in 10 of 51. Against TAR + Zstandard -3 the counts were 0 and 46, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 57,538,428 | 0.1432 | 0.1319 | 0.1446 |
| Previous Hybrid | 3 | 57,692,599 | 0.1508 | 0.1321 | 0.1491 |
| NOP Fast | 51 | 64,599,958 | **0.0936** | **0.1249** | **0.1294** |
| NOP Maximum | 3 | **53,422,428** | 2.8973 | 0.8544 | 0.7494 |
| TAR + Zstandard -3 | 51 | 67,205,023 | 0.1125 | 0.1504 | 0.1337 |

### Folder timing ranges and memory

For individual inputs of 512 KiB or more on the native path, the macOS launcher hashes the data on a separate queue. This lets the codec schedule its own parallel work. It waits for the digest before completing the archive.

The macOS launcher can reserve up to 88 MiB of decoded data for lookahead during extraction. This limit covers only the lookahead buffer. The last two columns report the median of each round's sampled peak resident memory across the process tree. We sampled every 8 ms, so brief spikes may be missed. Time ranges show the minimum and maximum across the same rounds as the folder table.

| Configuration | Pack range (ms) | Extract range (ms) | Pack peak (MiB) | Extract peak (MiB) |
|---|---:|---:|---:|---:|
| Hybrid 1.8.12 | 128.7–225.2 | 121.2–174.6 | 321.5 | 179.2 |
| Hybrid 1.8.11 | 135.4–152.4 | 125.9–151.0 | 311.6 | 177.8 |
| Fast | 85.8–129.3 | 112.1–157.9 | 297.8 | 195.9 |
| Maximum | 2,546.8–3,116.0 | 850.5–857.1 | 773.7 | 515.3 |
| TAR + Zstandard -3 | 98.9–145.5 | 140.7–223.2 | 146.2 | 9.1 |

### 27 real inputs

We packed the same files as 27 separate inputs. Compared with Fast, Hybrid used 13.19% more time to pack and 2.06% more time to extract. Hybrid beat Fast on packing time in 3 of 9 rounds and on extraction time in 2 of 9. Against TAR + Zstandard -3 the counts were 0 and 8, respectively. Across individual inputs, Hybrid beat TAR + Zstandard -3 on archive size for 23 of 27, median packing time for 16 and median extraction time for 22.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 57,536,827 | 0.4149 | 0.3620 | 1.4920 |
| Previous Hybrid | 3 | 57,690,998 | 0.4135 | 0.3776 | 1.5781 |
| NOP Fast | 9 | 64,598,357 | **0.3665** | **0.3547** | 1.4151 |
| NOP Maximum | 3 | **53,422,875** | 5.7411 | 1.5002 | 2.3586 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.3939 | 0.4082 | **0.6091** |

### 28 inputs including 40,000 generated CSV files

This set contained 40,171 files and 105,699,720 bytes. Compared with Fast, Hybrid used 5.98% more time to pack and 2.92% more time to extract. Hybrid beat Fast on packing time in 0 of 3 rounds and on extraction time in 0 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively. With only three rounds, small timing differences may reflect system load.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 57,546,356 | 1.1818 | 1.9151 | 1.6031 |
| Previous Hybrid | 3 | 57,700,527 | 1.2474 | 2.0482 | 1.7176 |
| NOP Fast | 3 | 64,622,797 | **1.1151** | **1.8607** | 1.5260 |
| NOP Maximum | 3 | **53,432,404** | 6.4828 | 3.1283 | 2.4980 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 1.9933 | 3.6638 | **0.7894** |

For case 21 alone, Hybrid used 9,529 bytes and Fast used 24,440. The table below shows the time variation for this generated folder. These runs are already included in the 28-input totals.

| Round | Hybrid pack | Fast pack | Hybrid extract | Fast extract |
|---|---:|---:|---:|---:|
| 1 | 0.7762 s | 0.7019 s | 1.5116 s | 1.4861 s |
| 2 | 0.7319 s | 0.7304 s | 1.5595 s | 1.5189 s |
| 3 | 1.2429 s | 0.7383 s | 2.1678 s | 1.5853 s |

### Both Hybrid builds in the same rounds

Three of the original folder rounds included 1.8.11. This table uses folder medians from those same three rounds for all configurations shown.

| Build | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Previous Hybrid | 150.82 | 132.09 |
| Hybrid | 174.18 | 138.00 |
| Fast | 109.19 | 131.50 |

### Additional folder comparison

We ran another [18 folder rounds](docs/pipeline-folder.csv) to check the comparison with the previous development build. Each mode ran first, second and third six times. Compared with Hybrid 1.8.11, Hybrid 1.8.12 packed faster in 8 of 18 rounds and extracted faster in 10 of 18 rounds. All 54 archives matched their corresponding main-run SHA-256 digests. All 9,234 file comparisons passed. These medians and counts are separate from the main results.

| Mode | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Hybrid 1.8.11 | 135.30 | 132.93 |
| Hybrid 1.8.12 | 138.62 | 134.10 |
| Fast 1.8.12 | 90.38 | 128.12 |

### Test conditions and integrity checks

We ran local builds on an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. The native macOS launcher and optional codecs can change the timings and archive sizes compared with the Python CLI. This table shows the one-minute system load average at the start and end of each series.

| Series | Start | End |
|---|---:|---:|
| Full set | 3.34 | 7.61 |
| Additional folder rounds | 7.61 | 8.76 |
| Additional real inputs | 8.46 | 6.73 |

- We used `nop c INPUT -o ARCHIVE -m hybrid --no-progress`, substituting `fast` or `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. We timed each command from launch to exit. The test column measures archive verification separately from extraction.
- We rotated all five configurations across three complete rounds, followed by 48 additional folder rounds and six additional real-input rounds with Fast, Hybrid and TAR + Zstandard -3. The workload tables show medians of round totals. The 27-input series reuses the first three complete rounds with case 21, the generated CSV directory, excluded.
- Across **1,065 archives**, all **632,832 restored-file comparisons** matched by path, size and SHA-256. Hybrid 1.8.12 accounted for 130,260 comparisons. We included repeated trials and counted each extraction once. All directory lists matched. The 261 Fast, Maximum and previous Hybrid archives in the three complete rounds also matched the archive SHA-256 digests from the earlier run.
- Outside the timed series, the public source CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed series, the development CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed runs, a separate decoder read all six JPEGs, the ICU data and the paired Mach-O packets. The portable Python reader restored the TrueType font. All nine SHA-256 digests matched the source files.
- For the nine files we also tested indexed extraction, reading previous Hybrid archives and restoring new archives from the public CLI with the native macOS build. All three checks matched the original SHA-256 values.
- The 1.8.11 development CLI restored a separate JPEG test fixture packed with `--compatible`.
- Of 3,025 altered or truncated inputs, the JPEG reader rejected 3,017 during decoding. Archive tests and extraction rejected the other 8 after a checksum mismatch.
- The trial and round CSV files label the earlier build `prior-hybrid`. The development build uses `candidate-fast`, `candidate-hybrid` and `candidate-max`. The reference is `tar-zstd3`. Raw times are in nanoseconds.

## Hybrid prediction comparison

On December 29, 2026 UTC, NOPECUBE LLC compared the **1.8.11 development build** with [Hybrid 1.8.10](#hybrid-entropy-comparison). The new Hybrid build compressed the 171-file folder to **57,692,599 bytes**. This saved **896,963 bytes** and closed 17.36% of the previous gap to Maximum. Hybrid used **4,270,171 more bytes** than Maximum. Compared with Fast, Hybrid used 49.42% more time to pack and 7.65% more time to extract.

[All 1,065 trials](docs/prediction-trials.csv) · [Round totals](docs/prediction-rounds.csv) · [Archive format](FORMAT.md)

### Size and speed together

We checked whether Hybrid used at most as many bytes as Maximum and finished both packing and extraction at least as quickly as Fast in the same round. Maximum produced a constant archive size for each workload in its three rounds. The folder threshold was 53,422,428 bytes. The counts below include ties.

| Workload | Rounds | At most Maximum bytes | Pack and extract within Fast times | All three |
|---|---:|---:|---:|---:|
| 171 files in one folder | 51 | 0 | 0 | 0 |
| 27 real inputs | 9 | 0 | 0 | 0 |
| 28 inputs | 3 | 0 | 0 | 0 |

### How Hybrid handles these files

For eligible baseline JPEGs, Hybrid uses the first horizontal AC coefficient of the current and preceding blocks to predict the DC difference. It estimates how many AC tokens to expect from nearby blocks and related color components. Six independent packets each use four interleaved entropy states. The reader reconstructs the original Huffman stream and preserves the quantized coefficients, metadata and scan bytes.

For ICU data, Hybrid groups short dictionary tables by byte value, schedules expensive converter jobs earlier and tunes the search window for mixed high bytes. The macOS launcher can use up to ten workers for ICU and eight for TrueType in Hybrid mode. For fonts with long instruction sequences the encoder compares a sample of opcodes against Brotli. It can code six independent packets using four rANS states each and select the probability table from the preceding one or two instructions. PUSH operands remain separate.

The `NJD3` JPEG format and context-coded TrueType opcodes require the 1.8.11 reader with the relevant codecs. The reader also accepts `NJD1` and `NJD2`. Use `--compatible` when sharing unencrypted archives with older installations.

### JPEG frame choices and measured changes

The six JPEG archives used `NJD3` (5), `NJE1` (1), with counts in parentheses. Each input produced identical archive bytes across its nine Hybrid runs. Case numbers match the trial CSV. The table compares the three rounds that included both Hybrid builds. A positive time change means 1.8.11 took longer. The last row compares the medians of the six-file totals from those rounds.

| Case | Hybrid method | 1.8.10 bytes | 1.8.11 bytes | Bytes saved | Pack change (ms) | Extract change (ms) |
|---|---|---:|---:|---:|---:|---:|
| JPEG 5 | NJE1 | 2,466,639 | 2,466,639 | 0 | 0.00 | -0.45 |
| JPEG 6 | NJD3 | 4,520,824 | 4,391,379 | 129,445 | +0.61 | -0.65 |
| JPEG 7 | NJD3 | 2,496,262 | 2,440,930 | 55,332 | -0.75 | -1.64 |
| JPEG 12 | NJD3 | 1,375,382 | 1,291,173 | 84,209 | -0.32 | -1.74 |
| JPEG 13 | NJD3 | 1,196,272 | 1,097,157 | 99,115 | -0.04 | -1.84 |
| JPEG 19 | NJD3 | 2,117,576 | 2,093,092 | 24,484 | -0.57 | -1.79 |
| All six | — | 14,172,955 | 13,780,370 | 392,585 | -2.43 | -7.60 |

### JPEG, ICU and TrueType sizes

These rows compare six JPEGs, one ICU data file and one TrueType font as separate inputs. A positive number in the saved column means the new build produced a smaller archive.

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 14,172,955 | 13,780,370 | 392,585 | 12,300,343 |
| ICU | 9,864,740 | 9,811,784 | 52,956 | 8,330,309 |
| TrueType | 12,601,133 | 12,149,711 | 451,422 | 11,480,737 |

The ICU archive used `NSI2`. The TrueType archive used rANS for opcodes and Brotli for operands. It used six independent streams for each of the opcode and operand channels. Both files produced identical archives across the nine Hybrid runs for that input.

Across the 27 real inputs, the difference between Hybrid and Maximum was 4,268,123 bytes. These eight files accounted for 3,630,476 bytes of the difference. The other 19 inputs accounted for 637,647 bytes.

Even if Hybrid matched Maximum on all eight inputs, it would still need to save 637,647 bytes elsewhere to match the total. Cases 27 and 4 account for 474,994 of those bytes.

### Where time changed since 1.8.10

These timings use the three rounds with both Hybrid builds. We added the individual command times for each file type within each round, then took the median of the three totals.

| Input | 1.8.10 pack | 1.8.11 pack | 1.8.10 extract | 1.8.11 extract |
|---|---:|---:|---:|---:|
| JPEG | 95.46 ms | 93.03 ms | 83.96 ms | 76.36 ms |
| ICU | 62.08 ms | 57.76 ms | 60.51 ms | 60.98 ms |
| TrueType | 52.92 ms | 46.93 ms | 49.02 ms | 48.72 ms |

### Additional timing check on eight inputs

To check whether the timing changes held up, we repeated the eight inputs in a separate [12-round comparison](docs/prediction-focus.csv), rotating the order of the three configurations. Each entry is the median of the round totals for that file type. The two rightmost columns count rounds in which Hybrid 1.8.11 took less time than each comparison build. These 288 additional archives matched the corresponding archive digests from the main comparison. All 288 restored files matched the originals by SHA-256. We kept these timings and counts separate from the main tables.

| Input | Operation | Hybrid 1.8.10 | Hybrid 1.8.11 | Fast 1.8.11 | Faster than 1.8.10 | Faster than Fast |
|---|---|---:|---:|---:|---:|---:|
| JPEG | Pack | 97.08 ms | 91.97 ms | 52.98 ms | 9/12 | 0/12 |
| JPEG | Extract | 84.84 ms | 76.78 ms | 46.82 ms | 12/12 | 0/12 |
| ICU | Pack | 58.36 ms | 57.45 ms | 49.93 ms | 9/12 | 0/12 |
| ICU | Extract | 62.19 ms | 64.06 ms | 61.16 ms | 2/12 | 3/12 |
| TrueType | Pack | 55.40 ms | 49.41 ms | 45.40 ms | 11/12 | 1/12 |
| TrueType | Extract | 49.87 ms | 49.14 ms | 53.38 ms | 6/12 | 11/12 |

### Isolating ICU compression time

We ran the ICU resource codec separately on the same input for [48 rounds](docs/prediction-icu.csv), twice in every order of the four configurations. The alternate used a different Brotli search setting. We selected the smaller payload. Both Hybrid candidates used ten workers. Each median excludes launcher startup, file operations and the external checksum comparison. CPU time sums the work of all threads. The new encoder reduced elapsed packing time by using more CPU time. It had a slightly higher median decoding time in this test. We verified every restored output against the input SHA-256. The three named NOP configurations produced exactly the payloads measured by the corresponding command-line runs.

| Codec | Workers | Payload (bytes) | Pack (ms) | Extract (ms) | Pack CPU (ms) |
|---|---:|---:|---:|---:|---:|
| Fast | 6 | 11,819,321 | 23.72 | 15.52 | 117.98 |
| Hybrid 1.8.10 | 8 | 9,864,674 | 30.73 | 17.01 | 212.67 |
| Hybrid 1.8.11 | 10 | 9,811,718 | 29.48 | 17.36 | 237.17 |
| Alternate | 10 | 9,863,481 | 28.89 | 17.37 | 226.27 |

### Compression and extraction by file type

Each time below sums the individual median times for the group, including a separate CLI launch for each input. For Fast and Hybrid this uses nine rounds, and for Maximum it uses three. The folder test uses a single launch per operation.

| Input | Fast pack | Hybrid pack | Fast extract | Hybrid extract |
|---|---:|---:|---:|---:|
| JPEG | 52.53 ms | 91.31 ms | 47.46 ms | 75.25 ms |
| ICU | 49.78 ms | 57.64 ms | 61.23 ms | 61.57 ms |
| TrueType | 44.68 ms | 47.88 ms | 54.74 ms | 48.07 ms |

| Input | Hybrid pack | Maximum pack | Hybrid extract | Maximum extract | Extra bytes saved by Maximum |
|---|---:|---:|---:|---:|---:|
| JPEG | 91.31 ms | 830.59 ms | 75.25 ms | 303.58 ms | 1,480,027 |
| ICU | 57.64 ms | 1,134.17 ms | 61.57 ms | 402.97 ms | 1,481,475 |
| TrueType | 47.88 ms | 898.76 ms | 48.07 ms | 165.81 ms | 668,974 |

### 171 files in one folder

The folder contained 105,234,120 bytes in 28 directories. Hybrid beat Fast on packing time in 0 of 51 rounds and on extraction time in 10 of 51. Against TAR + Zstandard -3 the counts were 1 and 48, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 57,692,599 | 0.1380 | 0.1309 | 0.1432 |
| Previous Hybrid | 3 | 58,589,562 | 0.1364 | 0.1382 | 0.1463 |
| NOP Fast | 51 | 64,599,958 | **0.0924** | **0.1216** | **0.1269** |
| NOP Maximum | 3 | **53,422,428** | 2.5417 | 0.8678 | 0.7448 |
| TAR + Zstandard -3 | 51 | 67,205,027 | 0.1077 | 0.1472 | 0.1357 |

### Folder timing ranges and memory

For individual inputs of 512 KiB or more on the native path, the macOS launcher hashes the data on a separate queue. This lets the codec schedule its own parallel work. It waits for the digest before completing the archive.

The macOS launcher can reserve up to 88 MiB of decoded data for lookahead during extraction. This limit covers only the lookahead buffer. The last two columns report the median of each round's sampled peak resident memory across the process tree. We sampled every 8 ms, so brief spikes may be missed. Time ranges show the minimum and maximum across the same rounds as the folder table.

| Configuration | Pack range (ms) | Extract range (ms) | Pack peak (MiB) | Extract peak (MiB) |
|---|---:|---:|---:|---:|
| Hybrid 1.8.11 | 130.4–193.0 | 116.6–180.9 | 316.0 | 178.1 |
| Hybrid 1.8.10 | 132.7–166.2 | 130.3–144.2 | 310.4 | 177.3 |
| Fast | 86.0–119.2 | 111.2–246.2 | 298.4 | 194.0 |
| Maximum | 2,508.2–3,905.3 | 846.6–998.1 | 778.0 | 512.6 |
| TAR + Zstandard -3 | 97.6–208.8 | 139.4–193.9 | 146.2 | 9.1 |

### 27 real inputs

We packed the same files as 27 separate inputs. Compared with Fast, Hybrid used 11.97% more time to pack and 7.16% more time to extract. Hybrid beat Fast on packing time in 0 of 9 rounds and on extraction time in 0 of 9. Against TAR + Zstandard -3 the counts were 8 and 9, respectively. Across individual inputs, Hybrid beat TAR + Zstandard -3 on archive size for 23 of 27, median packing time for 18 and median extraction time for 22.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 57,690,998 | 0.3875 | 0.3676 | 1.4213 |
| Previous Hybrid | 3 | 58,587,961 | 0.4099 | 0.3725 | 1.4664 |
| NOP Fast | 9 | 64,598,357 | **0.3461** | **0.3431** | 1.3513 |
| NOP Maximum | 3 | **53,422,875** | 5.5336 | 1.4840 | 2.3258 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.4071 | 0.4165 | **0.6167** |

### 28 inputs including 40,000 generated CSV files

This set contained 40,171 files and 105,699,720 bytes. Compared with Fast, Hybrid used 9.62% more time to pack and 0.33% less time to extract. Hybrid beat Fast on packing time in 0 of 3 rounds and on extraction time in 1 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively. With only three rounds, small timing differences may reflect system load.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 57,700,527 | 1.1529 | **1.8433** | 1.5629 |
| Previous Hybrid | 3 | 58,597,490 | 1.2441 | 1.9260 | 1.6174 |
| NOP Fast | 3 | 64,622,797 | **1.0518** | 1.8493 | 1.4854 |
| NOP Maximum | 3 | **53,432,404** | 6.2666 | 2.9800 | 2.4676 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 1.9121 | 3.6514 | **0.8260** |

For case 21 alone, Hybrid used 9,529 bytes and Fast used 24,440. The table below shows the time variation for this generated folder. These runs are already included in the 28-input totals.

| Round | Hybrid pack | Fast pack | Hybrid extract | Fast extract |
|---|---:|---:|---:|---:|
| 1 | 0.7961 s | 0.7580 s | 1.5923 s | 1.5925 s |
| 2 | 0.7485 s | 0.7028 s | 1.4746 s | 1.5063 s |
| 3 | 0.7642 s | 0.6832 s | 1.4762 s | 1.4702 s |

### Both Hybrid builds in the same rounds

Three of the original folder rounds included 1.8.10. This table uses folder medians from those same three rounds for all configurations shown.

| Build | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Previous Hybrid | 136.36 | 138.16 |
| Hybrid | 144.54 | 133.65 |
| Fast | 111.08 | 118.71 |

### Additional folder comparison

We ran another [18 folder rounds](docs/prediction-folder.csv) to check the comparison with the previous development build. Each mode ran first, second and third six times. Compared with Hybrid 1.8.10, Hybrid 1.8.11 packed faster in 9 of 18 rounds and extracted faster in 14 of 18 rounds. All 54 archives matched their corresponding main-run SHA-256 digests. All 9,234 file comparisons passed. These medians and counts are separate from the main results.

| Mode | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Hybrid 1.8.10 | 135.48 | 142.25 |
| Hybrid 1.8.11 | 134.49 | 135.34 |
| Fast 1.8.11 | 91.34 | 120.13 |

### Test conditions and integrity checks

We ran local builds on an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. The native macOS launcher and optional codecs can change the timings and archive sizes compared with the Python CLI. This table shows the one-minute system load average at the start and end of each series.

| Series | Start | End |
|---|---:|---:|
| Full set | 5.53 | 6.69 |
| Additional folder rounds | 6.69 | 6.47 |
| Additional real inputs | 6.47 | 6.34 |

- We used `nop c INPUT -o ARCHIVE -m hybrid --no-progress`, substituting `fast` or `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. We timed each command from launch to exit. The test column measures archive verification separately from extraction.
- We rotated all five configurations across three complete rounds, followed by 48 additional folder rounds and six additional real-input rounds with Fast, Hybrid and TAR + Zstandard -3. The workload tables show medians of round totals. The 27-input series reuses the first three complete rounds with case 21, the generated CSV directory, excluded.
- Across **1,065 archives**, all **632,832 restored-file comparisons** matched by path, size and SHA-256. Hybrid 1.8.11 accounted for 130,260 comparisons. We included repeated trials and counted each extraction once. All directory lists matched. The 261 Fast, Maximum and previous Hybrid archives in the three complete rounds also matched the archive SHA-256 digests from the earlier run.
- Outside the timed series, the public source CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed series, the development CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed runs, a separate decoder read all six JPEGs and the ICU data. The portable Python reader restored the TrueType font. All eight SHA-256 digests matched the source files.
- For the eight files we also tested indexed extraction, reading previous Hybrid archives and restoring new archives from the public CLI with the native macOS build. All three checks matched the original SHA-256 values.
- The 1.8.10 development CLI restored a separate JPEG test fixture packed with `--compatible`.
- Of 3,025 altered or truncated inputs, the JPEG reader rejected 3,019 during decoding. Archive tests and extraction rejected the other 6 after a checksum mismatch.
- The trial and round CSV files label the earlier build `prior-hybrid`. The development build uses `candidate-fast`, `candidate-hybrid` and `candidate-max`. The reference is `tar-zstd3`. Raw times are in nanoseconds.

## Hybrid entropy comparison

On December 29, 2026 UTC, NOPECUBE LLC compared the **1.8.10 development build** with [Hybrid 1.8.9](#hybrid-dct-comparison). The new Hybrid build compressed the 171-file folder to **58,589,562 bytes**. This saved **336,583 bytes** and closed 6.12% of the previous gap to Maximum. Hybrid used **5,167,134 more bytes** than Maximum. Compared with Fast, Hybrid used 47.71% more time to pack and 12.69% more time to extract.

[All 1,065 trials](docs/entropy-trials.csv) · [Round totals](docs/entropy-rounds.csv) · [Archive format](FORMAT.md)

### Size and speed together

We checked whether Hybrid used at most as many bytes as Maximum and finished both packing and extraction at least as quickly as Fast in the same round. Maximum produced a constant archive size for each workload in its three rounds. The folder threshold was 53,422,428 bytes. The counts below include ties.

| Workload | Rounds | At most Maximum bytes | Pack and extract within Fast times | All three |
|---|---:|---:|---:|---:|
| 171 files in one folder | 51 | 0 | 0 | 0 |
| 27 real inputs | 9 | 0 | 0 | 0 |
| 28 inputs | 3 | 0 | 1 | 0 |

### How Hybrid handles these files

For eligible baseline JPEGs, Hybrid divides the scan into six packets. Packet boundaries can fall within a row, between complete minimum coded units (MCUs). For scans without restart markers, the writer probes near each cut and validates every packet and the total MCU count. If a cut fails, it can retry with a full row scan. Hybrid records the number of AC symbols in each 8×8 block of quantized discrete cosine transform (DCT) coefficients. The reader uses this count to infer when the block ends. `NJD2` uses compact frequency tables and two alternating 56-bit rANS states. Each symbol needs at most one 32-bit refill. The reader reconstructs the original Huffman codes and exact scan bytes without quantizing the image again.

For ICU data, Hybrid rearranges converter resources within the existing `NSI2` layout. For eligible TrueType fonts, it can split long instruction and operand channels into six independent Brotli streams each. If the encoder uses XOR differences for the operands, the predictor restarts at each boundary.

The `NJD2` JPEG format and the new six-part TrueType layout require the 1.8.10 reader with the relevant codecs. The reader also accepts `NJD1`. Use `--compatible` when sharing unencrypted archives with older installations.

### JPEG frame choices and measured changes

The six JPEG archives used `NJD2` (5), `NJE1` (1), with counts in parentheses. Each input produced identical archive bytes across its nine Hybrid runs. Case numbers match the trial CSV. The table compares the three rounds that included both Hybrid builds. A positive time change means 1.8.10 took longer. The last row compares the medians of the six-file totals from those rounds.

| Case | Hybrid method | 1.8.9 bytes | 1.8.10 bytes | Bytes saved | Pack change (ms) | Extract change (ms) |
|---|---|---:|---:|---:|---:|---:|
| JPEG 5 | NJE1 | 2,466,639 | 2,466,639 | 0 | -0.70 | +0.02 |
| JPEG 6 | NJD2 | 4,642,499 | 4,520,824 | 121,675 | -26.88 | -9.25 |
| JPEG 7 | NJD2 | 2,539,362 | 2,496,262 | 43,100 | -14.74 | -4.18 |
| JPEG 12 | NJD2 | 1,386,981 | 1,375,382 | 11,599 | -1.46 | -2.44 |
| JPEG 13 | NJD2 | 1,206,538 | 1,196,272 | 10,266 | -1.71 | -1.74 |
| JPEG 19 | NJD2 | 2,148,272 | 2,117,576 | 30,696 | -10.58 | -9.58 |
| All six | — | 14,390,291 | 14,172,955 | 217,336 | -60.68 | -30.20 |

### JPEG, ICU and TrueType sizes

These rows compare six JPEGs, one ICU data file and one TrueType font as separate inputs. A positive number in the saved column means the new build produced a smaller archive.

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 14,390,291 | 14,172,955 | 217,336 | 12,300,343 |
| ICU | 9,911,366 | 9,864,740 | 46,626 | 8,330,309 |
| TrueType | 12,673,754 | 12,601,133 | 72,621 | 11,480,737 |

The ICU archive used `NSI2`. The TrueType archive used six independent streams for each of the opcode and operand channels. Both files produced identical archives across the nine Hybrid runs for that input.

Across the 27 real inputs, the difference between Hybrid and Maximum was 5,165,086 bytes. These eight files accounted for 4,527,439 bytes of the difference. The other 19 inputs accounted for 637,647 bytes.

Even if Hybrid matched Maximum on all eight inputs, it would still need to save 637,647 bytes elsewhere to match the total. Cases 27 and 4 account for 474,994 of those bytes.

### Where time changed since 1.8.9

These timings use the three rounds with both Hybrid builds. We added the individual command times for each file type within each round, then took the median of the three totals.

| Input | 1.8.9 pack | 1.8.10 pack | 1.8.9 extract | 1.8.10 extract |
|---|---:|---:|---:|---:|
| JPEG | 154.32 ms | 93.63 ms | 111.48 ms | 81.28 ms |
| ICU | 66.85 ms | 61.07 ms | 65.66 ms | 60.47 ms |
| TrueType | 57.58 ms | 54.04 ms | 56.05 ms | 55.22 ms |

### Additional timing check on eight inputs

To check whether the timing changes held up, we repeated the eight inputs in a separate [12-round comparison](docs/entropy-focus.csv), rotating the order of the three configurations. Each entry is the median of the round totals for that file type. The two rightmost columns count rounds in which Hybrid 1.8.10 took less time than each comparison build. These 288 additional archives matched the corresponding archive digests from the main comparison. All 288 restored files matched the originals by SHA-256. We kept these timings and counts separate from the main tables.

| Input | Operation | Hybrid 1.8.9 | Hybrid 1.8.10 | Fast 1.8.10 | Faster than 1.8.9 | Faster than Fast |
|---|---|---:|---:|---:|---:|---:|
| JPEG | Pack | 149.15 ms | 95.86 ms | 52.61 ms | 12/12 | 0/12 |
| JPEG | Extract | 117.88 ms | 83.11 ms | 46.20 ms | 12/12 | 0/12 |
| ICU | Pack | 60.96 ms | 63.17 ms | 54.53 ms | 5/12 | 0/12 |
| ICU | Extract | 59.53 ms | 58.93 ms | 60.68 ms | 9/12 | 8/12 |
| TrueType | Pack | 58.71 ms | 54.98 ms | 45.14 ms | 10/12 | 0/12 |
| TrueType | Extract | 56.01 ms | 49.24 ms | 55.78 ms | 12/12 | 11/12 |

### Compression and extraction by file type

Each time below sums the individual median times for the group, including a separate CLI launch for each input. For Fast and Hybrid this uses nine rounds, and for Maximum it uses three. The folder test uses a single launch per operation.

| Input | Fast pack | Hybrid pack | Fast extract | Hybrid extract |
|---|---:|---:|---:|---:|
| JPEG | 53.03 ms | 94.73 ms | 45.77 ms | 82.33 ms |
| ICU | 52.64 ms | 61.12 ms | 60.00 ms | 59.75 ms |
| TrueType | 45.35 ms | 56.08 ms | 55.39 ms | 53.41 ms |

| Input | Hybrid pack | Maximum pack | Hybrid extract | Maximum extract | Extra bytes saved by Maximum |
|---|---:|---:|---:|---:|---:|
| JPEG | 94.73 ms | 830.15 ms | 82.33 ms | 300.62 ms | 1,872,612 |
| ICU | 61.12 ms | 1,232.08 ms | 59.75 ms | 423.66 ms | 1,534,431 |
| TrueType | 56.08 ms | 984.82 ms | 53.41 ms | 171.54 ms | 1,120,396 |

### 171 files in one folder

The folder contained 105,234,120 bytes in 28 directories. Hybrid beat Fast on packing time in 1 of 51 rounds and on extraction time in 6 of 51. Against TAR + Zstandard -3 the counts were 0 and 47, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 58,589,562 | 0.1398 | 0.1381 | 0.1512 |
| Previous Hybrid | 3 | 58,926,145 | 0.1563 | 0.1589 | 0.1739 |
| NOP Fast | 51 | 64,599,958 | **0.0947** | **0.1226** | **0.1317** |
| NOP Maximum | 3 | **53,422,428** | 2.5129 | 0.8716 | 0.7711 |
| TAR + Zstandard -3 | 51 | 67,205,019 | 0.1121 | 0.1490 | 0.1409 |

### Folder timing ranges and memory

For individual inputs of 512 KiB or more on the native path, the macOS launcher now hashes the data on a separate queue. This lets the codec schedule its own parallel work. It waits for the digest before completing the archive.

The macOS launcher can now reserve up to 88 MiB of decoded data for lookahead during extraction, up from 80 MiB. This limit covers only the lookahead buffer. The last two columns report the median of each round's sampled peak resident memory across the process tree. We sampled every 8 ms, so brief spikes may be missed. Time ranges show the minimum and maximum across the same rounds as the folder table.

| Configuration | Pack range (ms) | Extract range (ms) | Pack peak (MiB) | Extract peak (MiB) |
|---|---:|---:|---:|---:|
| Hybrid 1.8.10 | 130.5–200.7 | 125.7–164.8 | 313.6 | 175.8 |
| Hybrid 1.8.9 | 152.8–160.8 | 157.7–160.9 | 327.0 | 174.3 |
| Fast | 86.1–138.3 | 109.3–241.6 | 298.5 | 194.1 |
| Maximum | 2,492.5–2,738.7 | 849.9–893.5 | 752.8 | 540.1 |
| TAR + Zstandard -3 | 101.8–161.3 | 141.4–166.3 | 147.8 | 9.1 |

### 27 real inputs

We packed the same files as 27 separate inputs. Compared with Fast, Hybrid used 15.33% more time to pack and 8.40% more time to extract. Hybrid beat Fast on packing time in 0 of 9 rounds and on extraction time in 0 of 9. Against TAR + Zstandard -3 the counts were 3 and 9, respectively. Across individual inputs, Hybrid beat TAR + Zstandard -3 on archive size for 23 of 27, median packing time for 17 and median extraction time for 22.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 58,587,961 | 0.4145 | 0.3747 | 1.4518 |
| Previous Hybrid | 3 | 58,924,544 | 0.4767 | 0.4075 | 1.6310 |
| NOP Fast | 9 | 64,598,357 | **0.3594** | **0.3457** | 1.3997 |
| NOP Maximum | 3 | **53,422,875** | 5.6808 | 1.5130 | 2.3398 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.4032 | 0.4188 | **0.6086** |

### 28 inputs including 40,000 generated CSV files

This set contained 40,171 files and 105,699,720 bytes. Compared with Fast, Hybrid used 6.15% more time to pack and 7.17% more time to extract. Hybrid beat Fast on packing time in 1 of 3 rounds and on extraction time in 1 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively. With only three rounds, small timing differences may reflect system load.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 58,597,490 | 1.1351 | 1.9819 | 1.5817 |
| Previous Hybrid | 3 | 58,934,073 | 1.3584 | 1.8727 | 1.7670 |
| NOP Fast | 3 | 64,622,797 | **1.0693** | **1.8493** | 1.4949 |
| NOP Maximum | 3 | **53,432,404** | 6.4100 | 3.0513 | 2.4786 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 2.2344 | 3.6601 | **0.7713** |

For case 21 alone, Hybrid used 9,529 bytes and Fast used 24,440. The table below shows the time variation for this generated folder. These runs are already included in the 28-input totals.

| Round | Hybrid pack | Fast pack | Hybrid extract | Fast extract |
|---|---:|---:|---:|---:|
| 1 | 0.7214 s | 0.6735 s | 2.0142 s | 1.4545 s |
| 2 | 0.7295 s | 0.7121 s | 1.6118 s | 1.5036 s |
| 3 | 0.7271 s | 0.8279 s | 1.4925 s | 1.5844 s |

### Both Hybrid builds in the same rounds

Only three folder rounds included 1.8.9. This table uses folder medians from those same three rounds for all configurations shown.

| Build | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Previous Hybrid | 156.30 | 158.94 |
| Hybrid | 136.53 | 147.22 |
| Fast | 93.16 | 125.83 |

### Test conditions and integrity checks

We ran local builds on an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. The native macOS launcher and optional codecs can change the timings and archive sizes compared with the Python CLI. This table shows the one-minute system load average at the start and end of each series.

| Series | Start | End |
|---|---:|---:|
| Full set | 3.04 | 5.42 |
| Additional folder rounds | 5.42 | 6.19 |
| Additional real inputs | 6.19 | 5.39 |

- We used `nop c INPUT -o ARCHIVE -m hybrid --no-progress`, substituting `fast` or `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. We timed each command from launch to exit. The test column measures archive verification separately from extraction.
- We rotated all five configurations across three complete rounds, followed by 48 additional folder rounds and six additional real-input rounds with Fast, Hybrid and TAR + Zstandard -3. The workload tables show medians of round totals. The 27-input series reuses the first three complete rounds with case 21, the generated CSV directory, excluded.
- Across **1,065 archives**, all **632,832 restored-file comparisons** matched by path, size and SHA-256. Hybrid 1.8.10 accounted for 130,260 comparisons. We included repeated trials and counted each extraction once. All directory lists matched. The 261 Fast, Maximum and previous Hybrid archives in the three complete rounds also matched the archive SHA-256 digests from the earlier run.
- Outside the timed series, the public source CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed series, the development CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- We also decoded the six JPEGs, ICU data and TrueType font separately from the timed runs. All eight SHA-256 digests matched the source files.
- For the eight files we also tested indexed extraction, reading previous Hybrid archives and restoring new archives from the public CLI with the native macOS build. All three checks matched the original SHA-256 values.
- The 1.8.9 development CLI restored a separate JPEG test fixture packed with `--compatible`.
- Of 3,020 altered or truncated inputs, the JPEG reader rejected 3,019 during decoding. Archive tests and extraction rejected the other 1 after a checksum mismatch.
- The CSV files label the earlier build `prior-hybrid`. The development build uses `candidate-fast`, `candidate-hybrid` and `candidate-max`. The reference is `tar-zstd3`. Raw times are in nanoseconds.

## Hybrid DCT comparison

On December 29, 2026 UTC, NOPECUBE LLC compared the **1.8.9 development build** with [Hybrid 1.8.8](#hybrid-lossless-transforms). The new Hybrid build compressed the 171-file folder to **58,926,145 bytes**. This saved **1,161,085 bytes** and closed 17.42% of the previous gap to Maximum. Hybrid used **5,503,717 more bytes** than Maximum. Compared with Fast, Hybrid used 59.33% more time to pack and 31.22% more time to extract.

[All 1,065 trials](docs/dct-trials.csv) · [Round totals](docs/dct-rounds.csv) · [Archive format](FORMAT.md)

### JPEG entropy coding

Hybrid can now recode the entropy stream of eligible single-scan baseline JPEGs in parallel. It divides the scan into six independent packets. Two interleaved rANS states encode symbols from the quantized discrete cosine transform (DCT) coefficients. The model uses the frequency band, the previous coefficient category and the number of active coefficients in nearby blocks. The decoder reconstructs the original JPEG bytes, including the original Huffman coding. This preserves metadata and avoids a second round of image quantization.

A short repetition probe allows Hybrid to compare a periodic scan with the block encoder. It also keeps potential duplicates in the block dictionary within a directory batch. Hybrid can still use ordinary blocks, including the `NJE1` byte-stuffing transform introduced in 1.8.8. The input format and encoder selection determine which representation is stored.

The new `NJD1` JPEG frames require the 1.8.9 reader and its native codec. Use `--compatible` to avoid these frames when sharing unencrypted archives with older versions.

### Where the encoder was used

The archived headers show that **5 of 6 JPEG inputs** used `NJD1`. Each input produced identical archive bytes across its nine Hybrid runs. Case numbers match the trial CSV. The table compares the three rounds that included both Hybrid builds. A positive time change means 1.8.9 took longer. The last row compares the medians of the six-file totals from those rounds.

| Case | Hybrid method | 1.8.8 bytes | 1.8.9 bytes | Bytes saved | Pack change (ms) | Extract change (ms) |
|---|---|---:|---:|---:|---:|---:|
| JPEG 5 | NJE1 | 2,466,639 | 2,466,639 | 0 | -0.33 | -0.54 |
| JPEG 6 | NJD1 | 4,978,650 | 4,642,499 | 336,151 | +40.25 | +23.85 |
| JPEG 7 | NJD1 | 2,720,737 | 2,539,362 | 181,375 | +20.61 | +14.38 |
| JPEG 12 | NJD1 | 1,595,621 | 1,386,981 | 208,640 | +5.31 | +8.81 |
| JPEG 13 | NJD1 | 1,369,137 | 1,206,538 | 162,599 | +5.17 | +7.49 |
| JPEG 19 | NJD1 | 2,290,181 | 2,148,272 | 141,909 | +17.54 | +14.90 |
| All six | — | 15,420,965 | 14,390,291 | 1,030,674 | +88.78 | +68.26 |

### JPEG, ICU and TrueType sizes

These rows compare six JPEGs, one ICU data file and one TrueType font as separate inputs. A positive number in the saved column means the new build produced a smaller archive.

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 15,420,965 | 14,390,291 | 1,030,674 | 12,300,343 |
| ICU | 10,032,470 | 9,911,366 | 121,104 | 8,330,309 |
| TrueType | 12,683,061 | 12,673,754 | 9,307 | 11,480,737 |

### Compression and extraction by file type

Each time below sums the individual median times for the group, including a separate CLI launch for each input. For Fast and Hybrid this uses nine rounds, and for Maximum it uses three. The folder test uses a single launch per operation.

| Input | Fast pack | Hybrid pack | Fast extract | Hybrid extract |
|---|---:|---:|---:|---:|
| JPEG | 50.82 ms | 144.29 ms | 37.10 ms | 107.76 ms |
| ICU | 51.30 ms | 56.71 ms | 61.99 ms | 60.96 ms |
| TrueType | 48.01 ms | 54.28 ms | 53.13 ms | 53.71 ms |

| Input | Hybrid pack | Maximum pack | Hybrid extract | Maximum extract | Extra bytes saved by Maximum |
|---|---:|---:|---:|---:|---:|
| JPEG | 144.29 ms | 840.46 ms | 107.76 ms | 302.99 ms | 2,089,948 |
| ICU | 56.71 ms | 1,162.84 ms | 60.96 ms | 406.56 ms | 1,581,057 |
| TrueType | 54.28 ms | 917.65 ms | 53.71 ms | 165.25 ms | 1,193,017 |

### 171 files in one folder

The folder contained 105,234,120 bytes in 28 directories. Hybrid beat Fast on packing time in 0 of 51 rounds and on extraction time in 0 of 51. Against TAR + Zstandard -3 the counts were 0 and 3, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 58,926,145 | 0.1520 | 0.1593 | 0.1591 |
| Previous Hybrid | 3 | 60,087,230 | 0.1116 | **0.1210** | 0.1377 |
| NOP Fast | 51 | 64,599,958 | **0.0954** | 0.1214 | **0.1266** |
| NOP Maximum | 3 | **53,422,428** | 2.5516 | 0.8543 | 0.7528 |
| TAR + Zstandard -3 | 51 | 67,205,015 | 0.1056 | 0.1428 | 0.1321 |

### 27 real inputs

We packed the same files as 27 separate inputs. Compared with Fast, Hybrid used 31.12% more time to pack and 22.01% more time to extract. Hybrid beat Fast on packing time in 0 of 9 rounds and on extraction time in 0 of 9. Against TAR + Zstandard -3 the counts were 0 and 0, respectively. Across individual inputs, Hybrid beat TAR + Zstandard -3 on archive size for 23 of 27, median packing time for 14 and median extraction time for 17.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 58,924,544 | 0.4356 | 0.3753 | 1.4838 |
| Previous Hybrid | 3 | 60,085,629 | 0.3820 | 0.3214 | 1.5348 |
| NOP Fast | 9 | 64,598,357 | **0.3322** | **0.3076** | 1.3840 |
| NOP Maximum | 3 | **53,422,875** | 5.5616 | 1.4861 | 2.3304 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.3515 | 0.3519 | **0.5080** |

### 28 inputs including 40,000 generated CSV files

This set contained 40,171 files and 105,699,720 bytes. Compared with Fast, Hybrid used 14.55% more time to pack and 5.29% more time to extract. Hybrid beat Fast on packing time in 0 of 3 rounds and on extraction time in 0 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively. With only three rounds, small timing differences may reflect system load.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 58,934,073 | 1.1747 | 1.8763 | 1.6224 |
| Previous Hybrid | 3 | 60,095,158 | 1.1965 | 1.8089 | 1.6770 |
| NOP Fast | 3 | 64,622,797 | **1.0255** | **1.7820** | 1.5013 |
| NOP Maximum | 3 | **53,432,404** | 6.2825 | 2.9279 | 2.4659 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 1.9112 | 3.5445 | **0.6893** |

### Both Hybrid builds in the same rounds

Only three rounds included 1.8.8. This table uses folder medians from those same three rounds for all configurations shown.

| Build | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Previous Hybrid | 111.59 | 120.99 |
| Hybrid | 156.25 | 166.76 |
| Fast | 96.57 | 126.04 |

### Test conditions and integrity checks

We ran local builds on an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. The native macOS launcher and optional codecs can change the timings and archive sizes compared with the Python CLI. This table shows the one-minute system load average at the start and end of each series.

| Series | Start | End |
|---|---:|---:|
| Full set | 6.22 | 7.85 |
| Additional folder rounds | 7.46 | 8.02 |
| Additional real inputs | 7.70 | 5.56 |

- We used `nop c INPUT -o ARCHIVE -m hybrid --no-progress`, substituting `fast` or `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. We timed each command from launch to exit. The test column measures archive verification separately from extraction.
- We rotated all five configurations across three complete rounds, followed by 48 additional folder rounds and six additional real-input rounds with Fast, Hybrid and TAR + Zstandard -3. The workload tables show medians of round totals. The 27-input series reuses the first three complete rounds with case 21, the generated CSV directory, excluded.
- Across **1,065 archives**, all **632,832 restored-file comparisons** matched by path, size and SHA-256. Hybrid 1.8.9 accounted for 130,260 comparisons. We included repeated trials and counted each extraction once. All directory lists matched. The 261 Fast, Maximum and previous Hybrid archives in the three complete rounds also matched the archive SHA-256 digests from the earlier run.
- Outside the timed series, the public source CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed series, the development CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- We also decoded the six JPEGs, ICU data and TrueType font separately from the timed runs. All eight SHA-256 digests matched the source files.
- For the eight files we also tested indexed extraction, reading previous Hybrid archives and restoring new archives from the public CLI with the native macOS build. All three checks matched the original SHA-256 values.
- The 1.8.8 development CLI restored a separate JPEG test fixture packed with `--compatible`.
- In a separate AddressSanitizer and UndefinedBehaviorSanitizer run, the JPEG reader rejected 2,985 of 2,988 altered or truncated inputs. The three structurally valid changes failed the archive SHA-256 check in both test and extract operations. No output files were published.
- The CSV files label the earlier build `prior-hybrid`. The development build uses `candidate-fast`, `candidate-hybrid` and `candidate-max`. The reference is `tar-zstd3`. Raw times are in nanoseconds.

## Hybrid lossless transforms

On December 29, 2026, NOPECUBE LLC tested the **1.8.8 development build** against the [previous Hybrid build](#hybrid-resource-comparison). Hybrid compressed the 171-file folder to **60,087,230 bytes**, saving **1,438,753 bytes** compared with the previous build. Hybrid closed 17.75% of the previous gap to Maximum. It still used **6,664,802 more bytes** than Maximum. Compared with Fast, Hybrid used 25.36% more time to pack and 0.88% more time to extract.

[All 1,065 trials](docs/transform-trials.csv) · [Round totals](docs/transform-rounds.csv) · [Archive format](FORMAT.md)

### What changed in 1.8.8

- For **JPEG** blocks, `NJE1` removes each zero byte immediately after `FF` and records the positions of `FF` bytes that had no following zero. A block can also use zlib compression. The decoder restores the original bytes without re-encoding the image.
- For **ICU** data, Hybrid can group low bytes by the corresponding high byte. Keeping the high bytes in order lets the decoder reverse the grouping. For certain byte tables, Hybrid splits each region in half and stores the halves in separate streams.
- For **TrueType** fonts, Hybrid records differences within selected columns and groups coordinate bytes using the glyph flags. The reader reconstructs the original font tables.

Archives that use these encodings require a NOP 1.8.8 reader with the necessary codecs. Add `--compatible` when packing to avoid the new encodings.

### How much each transform saved

The table compares the combined sizes of six JPEG archives, one ICU archive and one TrueType archive. Together these inputs account for 6,025,107 of the 6,662,754 bytes separating Hybrid from Maximum on the 27 real inputs.

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 15,475,796 | 15,420,965 | 54,831 | 12,300,343 |
| ICU | 10,984,365 | 10,032,470 | 951,895 | 8,330,309 |
| TrueType | 13,115,088 | 12,683,061 | 432,027 | 11,480,737 |

### Time spent on JPEG, ICU and TrueType

Each row sums the individual median times for its group, including a separate CLI launch for each input. The folder test below uses a single launch per operation.

| Input | Fast pack | Hybrid pack | Fast extract | Hybrid extract |
|---|---:|---:|---:|---:|
| JPEG | 55.41 ms | 59.44 ms | 46.15 ms | 48.37 ms |
| ICU | 55.43 ms | 64.68 ms | 60.74 ms | 58.92 ms |
| TrueType | 49.81 ms | 58.82 ms | 57.45 ms | 64.82 ms |

| Input | Hybrid pack | Maximum pack | Hybrid extract | Maximum extract | Extra bytes saved by Maximum |
|---|---:|---:|---:|---:|---:|
| JPEG | 59.44 ms | 1,051.89 ms | 48.37 ms | 376.00 ms | 3,120,622 |
| ICU | 64.68 ms | 1,465.60 ms | 58.92 ms | 413.16 ms | 1,702,161 |
| TrueType | 58.82 ms | 1,162.14 ms | 64.82 ms | 184.04 ms | 1,202,324 |

### 171 files in one folder

The folder contained 105,234,120 bytes in 28 directories. Hybrid beat Fast on packing time in 3 of 51 rounds and on extraction time in 22 of 51. Against TAR + Zstandard -3 the counts were 14 and 49, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 60,087,230 | 0.1395 | 0.1289 | 0.1514 |
| Previous Hybrid | 3 | 61,525,983 | 0.2323 | 0.1528 | 0.2714 |
| NOP Fast | 51 | 64,599,958 | **0.1113** | **0.1278** | 0.1380 |
| NOP Maximum | 3 | **53,422,428** | 4.1670 | 1.4909 | 1.2636 |
| TAR + Zstandard -3 | 51 | 67,205,019 | 0.1253 | 0.1582 | **0.1379** |

### 27 inputs from the same folder

We packed the same files as 27 separate inputs. Compared with Fast, Hybrid used 6.42% more time to pack and 1.27% more time to extract. Hybrid beat Fast on packing time in 3 of 9 rounds and on extraction time in 4 of 9. Against TAR + Zstandard -3 the counts were 9 and 9, respectively. Across individual inputs, Hybrid beat TAR + Zstandard -3 on archive size for 21 of 27, median packing time for 22 and median extraction time for 24.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 60,085,629 | 0.4012 | 0.3569 | 1.5109 |
| Previous Hybrid | 3 | 61,524,382 | 0.4197 | 0.3914 | 1.7511 |
| NOP Fast | 9 | 64,598,357 | **0.3770** | **0.3524** | 1.6445 |
| NOP Maximum | 3 | **53,422,875** | 6.5129 | 1.6370 | 2.7850 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.4314 | 0.4303 | **0.6294** |

### 28 inputs including 40,000 generated CSV files

This set contained 40,171 files and 105,699,720 bytes. Compared with Fast, Hybrid used 4.34% less time to pack and 7.65% less time to extract. Hybrid beat Fast on packing time in 1 of 3 rounds and on extraction time in 2 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively. With only three rounds, small timing differences may reflect system load.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 60,095,158 | **1.3589** | **2.1913** | 1.9496 |
| Previous Hybrid | 3 | 61,533,911 | 1.3798 | 2.4949 | 1.9190 |
| NOP Fast | 3 | 64,622,797 | 1.4205 | 2.3727 | 1.8228 |
| NOP Maximum | 3 | **53,432,404** | 7.5536 | 3.9743 | 2.9455 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 3.0671 | 4.5158 | **0.8235** |

### Previous and current Hybrid in the same rounds

Only three rounds included the earlier build. The table uses folder medians from those same three rounds for all configurations shown.

| Build | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Previous Hybrid | 232.29 | 152.75 |
| Hybrid | 180.56 | 157.24 |
| Fast | 121.79 | 189.19 |

### Test conditions and integrity checks

An Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2 ran the local builds. The native macOS launcher and optional codecs have optimizations that can change the timings and archive sizes compared with the Python CLI. The table shows the one-minute system load average at the start and end of each series. System load was especially high in the first full round. The 28-input median is based on only three rounds. Treat small differences as inconclusive.

| Series | Start | End |
|---|---:|---:|
| Full set | 27.94 | 9.24 |
| Additional folder rounds | 8.82 | 9.90 |
| Additional real inputs | 10.07 | 7.69 |

- We used `nop c INPUT -o ARCHIVE -m hybrid --no-progress`, substituting `fast` or `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. Each measurement includes process startup through exit. The test column times archive verification separately from extraction.
- We rotated all five configurations across three complete rounds, followed by 48 additional folder rounds and six additional real-input rounds with Fast, Hybrid and TAR + Zstandard -3. Each time is the median of round totals. The 27-input series reuses the first three complete rounds with case 21, the generated CSV directory, excluded.
- Across **1,065 archives**, all **632,832 restored-file comparisons** matched by path, size and SHA-256. Hybrid accounted for 130,260 of these comparisons. We included repeated trials and counted each extraction once. All directory lists matched. The 261 Fast, Maximum and previous Hybrid archives in the three complete rounds also matched the archive SHA-256 digests from the earlier run.
- Outside the timed series, the public source CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- Outside the timed series, the development CLI restored the full folder. All 171 SHA-256 digests and 28 directories matched the pinned inventory.
- We also decoded the six JPEGs, ICU data and TrueType font separately from the timed runs. All eight SHA-256 digests matched the source files.
- For those same eight files we checked selective extraction with an index, opened archives created by the previous Hybrid build, and restored new archives from the public CLI with the native macOS build. All three checks matched the original SHA-256 values. The 1.8.7 development CLI also restored a separate JPEG test fixture packed with `--compatible`.
- The CSV files label the earlier build `prior-hybrid`. The development build uses `candidate-fast`, `candidate-hybrid` and `candidate-max`. The reference is `tar-zstd3`. Raw times are in nanoseconds.

## Hybrid resource comparison

On December 29, 2026, NOPECUBE LLC tested Hybrid on the same 171 files as the [previous build](#hybrid-codec-comparison). The folder archive shrank by **50,884 bytes** to **61,525,983 bytes**. That closed 0.62% of the gap to Maximum. The remaining difference was **8,103,555 bytes**. Compared with Fast, Hybrid used 28.29% more time to pack and 0.11% less time to extract.

[1,065 trials](docs/velocity-trials.csv) · [Round totals](docs/velocity-rounds.csv)

### Changes in Hybrid

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 15,475,796 | 15,475,796 | 0 | 12,300,343 |
| ICU | 11,031,626 | 10,984,365 | 47,261 | 8,330,309 |
| TrueType | 13,118,711 | 13,115,088 | 3,623 | 11,480,737 |

- ICU compression avoids sorting a strictly increasing offset table and stores less metadata per region in memory. Hybrid samples high bytes in text and adjusts its search for mixed runs.
- TrueType encoding separates operands while compacting the instructions in place. Hybrid uses Brotli’s font mode for compact font tables. The JPEG path is unchanged.

### Compression costs by type

The six JPEGs, ICU data and TrueType font account for 7,463,860 bytes of the difference on the 27 real inputs. The next two tables sum the individual median times for each group when packed separately. The times include CLI startup. The folder comparison below uses a single invocation per operation.

| Input | Fast pack | Hybrid pack | Fast extract | Hybrid extract |
|---|---:|---:|---:|---:|
| JPEG | 64.63 ms | 63.88 ms | 56.72 ms | 57.20 ms |
| ICU | 58.28 ms | 69.12 ms | 62.00 ms | 66.74 ms |
| TrueType | 53.54 ms | 62.68 ms | 57.32 ms | 56.23 ms |

| Input | Hybrid pack | Maximum pack | Hybrid extract | Maximum extract | Extra bytes saved by Maximum |
|---|---:|---:|---:|---:|---:|
| JPEG | 63.88 ms | 923.92 ms | 57.20 ms | 336.17 ms | 3,175,453 |
| ICU | 69.12 ms | 1,392.05 ms | 66.74 ms | 438.12 ms | 2,654,056 |
| TrueType | 62.68 ms | 1,034.94 ms | 56.23 ms | 184.08 ms | 1,634,351 |

### One archive containing 171 files

The folder contained 171 files in 28 directories, totaling 105,234,120 bytes. Hybrid beat Fast on packing time in 4 of 51 rounds and on extraction time in 26 of 51. Against TAR + Zstandard -3 the counts were 11 and 50, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 61,525,983 | 0.1494 | **0.1286** | **0.1377** |
| Previous Hybrid | 3 | 61,576,867 | 0.1291 | 0.1350 | 0.1520 |
| NOP Fast | 51 | 64,599,958 | **0.1165** | 0.1288 | 0.1401 |
| NOP Maximum | 3 | **53,422,428** | 2.7741 | 0.8947 | 0.7986 |
| TAR + Zstandard -3 | 51 | 67,205,022 | 0.1357 | 0.1744 | 0.1557 |

### 27 real inputs archived separately

We archived the same files as 27 inputs. Compared with Fast, Hybrid used 6.53% more time to pack and 2.79% less time to extract. Hybrid beat Fast on packing time in 0 of 9 rounds and on extraction time in 5 of 9. Against TAR + Zstandard -3 the counts were 5 and 8, respectively. By individual median, Hybrid beat TAR + Zstandard -3 on size for 19 inputs, packing time for 20 and extraction time for 24.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 61,524,382 | 0.4393 | 0.3974 | 1.5931 |
| Previous Hybrid | 3 | 61,575,266 | 0.4483 | **0.3904** | 1.5993 |
| NOP Fast | 9 | 64,598,357 | **0.4124** | 0.4089 | 1.5569 |
| NOP Maximum | 3 | **53,422,875** | 6.3641 | 1.5951 | 2.5238 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.4499 | 0.4442 | **0.6652** |

### All 28 inputs including the CSV stress test

Adding a generated CSV directory brought the set to 28 inputs, 40,171 files and 105,699,720 bytes. Compared with Fast, Hybrid used 0.07% less time to pack and 2.64% less time to extract. Hybrid beat Fast on packing time in 1 of 3 rounds and on extraction time in 2 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 61,533,911 | **1.2935** | **2.1384** | 1.7296 |
| Previous Hybrid | 3 | 61,584,795 | 1.4666 | 2.1729 | 1.7532 |
| NOP Fast | 3 | 64,622,797 | 1.2944 | 2.1964 | 1.6802 |
| NOP Maximum | 3 | **53,432,404** | 7.2186 | 3.2541 | 2.6681 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 2.0371 | 3.8536 | **0.8497** |

### Comparing the two builds

Only three complete rounds included the previous build. These are the medians for the folder in those same rounds.

| Build | Pack (ms) | Extract (ms) |
|---|---:|---:|
| Previous Hybrid | 129.06 | 135.04 |
| Hybrid | 140.46 | 135.97 |
| Fast | 129.04 | 141.29 |

### Folder scheduling experiment

We also measured 20 rounds of five configurations on the same 171 files. One prototype read files ahead of the encoders. Another combined prefetch with earlier scheduling of a large job. Both made the same archive as the final Hybrid build, byte for byte, but took longer to pack. The final build keeps the original scheduling.

| Build | Pack (ms) | Extract (ms) | Pack CPU (ms) | Extract CPU (ms) |
|---|---:|---:|---:|---:|
| Fast | 98.74 | 122.85 | 408.66 | 343.35 |
| Final Hybrid | 118.35 | 122.59 | 661.56 | 326.19 |
| Previous Hybrid | 114.11 | 130.16 | 660.47 | 330.26 |
| Prefetch only | 127.40 | 125.42 | 670.94 | 327.32 |
| Prefetch with reordered jobs | 131.52 | 128.13 | 660.33 | 327.11 |

The final Hybrid build packed more quickly than the previous build in 7 of 20 rounds and extracted more quickly in 12. It did not match Fast's median packing time. CPU time sums user and system time across threads. Each configuration occupied each position four times. All 17,100 file comparisons across the 100 extractions matched by SHA-256. This experiment is separate from the main series. [Scheduling trials](docs/velocity-scheduling.csv)

### Timing conditions and verification

We repeated the main measurements after an initial run under heavy load and a scheduling experiment. The table shows the one-minute system load average at the beginning and end of each series. The values are not percentages. Use the timings as observations from this run. Changes in load and the small number of complete rounds limit comparisons across builds.

| Series | Start | End |
|---|---:|---:|
| Full set | 11.62 | 10.78 |
| Additional folder rounds | 10.72 | 10.18 |
| Additional real inputs | 10.18 | 7.23 |

- The test machine was an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. We ran local CLI builds with optional native codecs, the macOS launcher and embedded CPython 3.12. The public source includes the core and CLI. The native desktop launcher has additional optimizations. Its times and sizes may differ from the Python CLI.
- We ran `nop c INPUT -o ARCHIVE -m hybrid --no-progress` and substituted `fast` and `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. Each time includes process startup through exit. Testing measures archive verification separately from extraction. Hardware load and storage activity can affect these results.
- We rotated all five configurations across three complete rounds, then ran another 48 folder rounds and six rounds of real inputs with Fast, Hybrid and TAR + Zstandard -3. Each column shows the median of round totals. The 27-input series excludes case 21, the generated CSV directory. Its first three rounds reuse the corresponding trials from the full set.
- We checked the source inventories, binaries, archive hashes, directory sets, paths, file sizes and SHA-256 digests. All **632,832 restored-file comparisons** matched across 1,065 archives. This count includes repeated checks. It counts each extraction only once. We also matched the SHA-256 digests of all 261 Fast, Maximum and previous Hybrid archives from the three complete rounds against our earlier run.
- As extra checks outside these counts, we restored all 171 files with both the previous native reader and the public CLI with native codecs. We also decoded the six JPEG files using standard zlib for the compressed blocks, rebuilt the ICU data from its byte planes, and restored the font with the Python font reader. The ICU and font checks used the standalone Brotli CLI for the compressed streams. All eight SHA-256 digests matched the originals.
- The CSV files use `prior-hybrid` for the earlier build, `candidate-fast`, `candidate-hybrid` and `candidate-max` for the new build, and `tar-zstd3` for the reference. Raw times are in nanoseconds.

## Hybrid codec comparison

On December 29, 2026, NOPECUBE LLC tested Hybrid on the same 171 files as the [previous build](#hybrid-on-mixed-data). The folder archive shrank by **321,882 bytes** to **61,576,867 bytes**. That closed 3.80% of the gap to Maximum. The remaining difference was **8,154,439 bytes**. Compared with Fast, Hybrid used 26.55% more time to pack and 0.72% less time to extract.

[1,065 trials](docs/residual-trials.csv) · [Round totals](docs/residual-rounds.csv)

### Where the savings came from

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 15,486,042 | 15,475,796 | 10,246 | 12,300,343 |
| ICU | 11,173,266 | 11,031,626 | 141,640 | 8,330,309 |
| TrueType | 13,288,707 | 13,118,711 | 169,996 | 11,480,737 |

- **TrueType.** Hybrid separates the instructions from their operands. For at least 256 KiB of opcodes, it now looks for repeated sequences within a 128 KiB window. It can encode up to three parts in parallel. The result remains a single Brotli stream for this field.
- **ICU.** Hybrid samples up to 512 adjacent byte pairs in each large converter plane. If at least one in eight pairs matches, it searches for longer matches with a 2 MiB window for low bytes and a 1 MiB window for high bytes.
- **JPEG.** On macOS, Hybrid samples up to two 32 KiB regions at the start of each block. It tries DEFLATE on a prefix with uneven bit frequencies and keeps the result only if it saves at least 512 bytes there. The rest of the block can still use short repeats or literal bytes. This preserves the original JPEG stream, including metadata. One of the six JPEG archives shrank. The other five kept the same size.

### Why the size gap remains

The six JPEGs, ICU data and TrueType font account for 7,514,744 bytes of the difference on the 27 real inputs. The next two tables sum the individual median times for each group when packed separately. The times include CLI startup. The folder comparison below uses a single invocation per operation.

| Input | Fast pack | Hybrid pack | Fast extract | Hybrid extract |
|---|---:|---:|---:|---:|
| JPEG | 53.25 ms | 54.80 ms | 44.23 ms | 45.19 ms |
| ICU | 55.08 ms | 67.23 ms | 61.86 ms | 61.23 ms |
| TrueType | 45.51 ms | 55.75 ms | 57.75 ms | 58.25 ms |

| Input | Hybrid pack | Maximum pack | Hybrid extract | Maximum extract | Extra bytes saved by Maximum |
|---|---:|---:|---:|---:|---:|
| JPEG | 54.80 ms | 887.64 ms | 45.19 ms | 320.86 ms | 3,175,453 |
| ICU | 67.23 ms | 1,372.78 ms | 61.23 ms | 436.38 ms | 2,701,317 |
| TrueType | 55.75 ms | 1,008.46 ms | 58.25 ms | 165.15 ms | 1,637,974 |

### 171 files in one archive

The folder contained 171 files in 28 directories, totaling 105,234,120 bytes. Hybrid beat Fast on packing time in 4 of 51 rounds and on extraction time in 26 of 51. Against TAR + Zstandard -3 the counts were 17 and 51, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 61,576,867 | 0.1269 | **0.1234** | **0.1285** |
| Previous Hybrid | 3 | 61,898,749 | 0.1194 | 0.1339 | 0.1317 |
| NOP Fast | 51 | 64,599,958 | **0.1003** | 0.1243 | 0.1330 |
| NOP Maximum | 3 | **53,422,428** | 2.7733 | 0.8815 | 0.7852 |
| TAR + Zstandard -3 | 51 | 67,205,038 | 0.1190 | 0.1644 | 0.1452 |

### 27 individual archives

We archived the same files as 27 inputs. Compared with Fast, Hybrid used 5.83% more time to pack and 2.68% more time to extract. Hybrid beat Fast on packing time in 2 of 9 rounds and on extraction time in 3 of 9. Against TAR + Zstandard -3 the counts were 9 and 9, respectively. By individual median, Hybrid beat TAR + Zstandard -3 on size for 19 inputs, packing time for 24 and extraction time for 23.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 61,575,266 | 0.3901 | 0.3614 | 1.4623 |
| Previous Hybrid | 3 | 61,897,148 | 0.3963 | 0.3712 | 1.5684 |
| NOP Fast | 9 | 64,598,357 | **0.3686** | **0.3520** | 1.4714 |
| NOP Maximum | 3 | **53,422,875** | 6.3614 | 1.5803 | 2.4899 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.4429 | 0.4288 | **0.5993** |

### 28 inputs with the generated CSV directory

Adding a generated CSV directory brought the set to 28 inputs, 40,171 files and 105,699,720 bytes. Compared with Fast, Hybrid used 1.41% less time to pack and 0.63% less time to extract. Hybrid beat Fast on packing time in 2 of 3 rounds and on extraction time in 2 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 61,584,795 | **1.1648** | **1.8443** | 1.5985 |
| Previous Hybrid | 3 | 61,906,677 | 1.2547 | 2.0356 | 1.7092 |
| NOP Fast | 3 | 64,622,797 | 1.1814 | 1.8560 | 1.5978 |
| NOP Maximum | 3 | **53,432,404** | 7.2023 | 3.4220 | 2.6430 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 2.0309 | 3.7697 | **0.8024** |

### Test setup and verification

- The test machine was an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. We ran local CLI builds with optional native codecs, the macOS launcher and embedded CPython 3.12. The public source includes the core and CLI. The native desktop launcher has additional optimizations. Its times and sizes may differ from the Python CLI.
- We ran `nop c INPUT -o ARCHIVE -m hybrid --no-progress` and substituted `fast` and `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. Each time includes process startup through exit. Sub-millisecond differences in the folder extraction medians are too small to establish a consistent speed advantage. Testing measures archive verification separately from extraction. Hardware load and storage activity can affect these results.
- We rotated all five configurations across three complete rounds, then ran another 48 folder rounds and six rounds of real inputs with Fast, Hybrid and TAR + Zstandard -3. Each column shows the median of round totals. The 27-input series excludes case 21, the generated CSV directory. Its first three rounds reuse the corresponding trials from the full set.
- We checked the source inventories, binaries, archive hashes, directory sets, paths, file sizes and SHA-256 digests. All **632,832 restored-file comparisons** matched across 1,065 archives. This count includes repeated checks. It counts each extraction only once. We also matched the SHA-256 digests of all 261 Fast, Maximum and previous Hybrid archives from the three complete rounds against our earlier run.
- As extra checks outside these counts, we restored all 171 files with both the previous native reader and the public CLI with native codecs. We also decoded the six JPEG files using standard zlib for the compressed blocks, rebuilt the ICU data from its byte planes, and restored the font with the Python font reader. The ICU and font checks used the standalone Brotli CLI for the compressed streams. All eight SHA-256 digests matched the originals.
- The CSV files use `prior-hybrid` for the earlier build, `candidate-fast`, `candidate-hybrid` and `candidate-max` for the new build, and `tar-zstd3` for the reference. Raw times are in nanoseconds.

## Hybrid on mixed data

On December 29, 2026, NOPECUBE LLC tested Hybrid on the same 171 files as the [previous build](#hybrid-stream-comparison). The folder archive shrank by **143,201 bytes** to **61,898,749 bytes**. That closed 1.66% of the gap to Maximum. The remaining difference was **8,476,321 bytes**. Compared with Fast, Hybrid used 15.13% more time to pack and 0.04% more time to extract.

[1,065 trials](docs/stream-trials.csv) · [Round totals](docs/stream-rounds.csv)

### Savings by input type

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 15,486,042 | 15,486,042 | 0 | 12,300,343 |
| ICU | 11,242,829 | 11,173,266 | 69,563 | 8,330,309 |
| TrueType | 13,291,807 | 13,288,707 | 3,100 | 11,480,737 |
| Mach-O | 2,086,876 | 2,068,364 | 18,512 | 1,720,255 |
| TAR | 463,628 | 428,760 | 34,868 | 386,335 |
| Binary records | 1,035,160 | 1,025,281 | 9,879 | 974,982 |
| Sorted text | 569,095 | 561,816 | 7,279 | 526,790 |

- Hybrid samples the high bytes of ICU resources for repeated values. It also adjusts search windows for TrueType coordinates, hint operands and Mach-O instruction streams.
- On macOS, Hybrid can split at least 1 MiB of transformed text, fixed-width records or TAR data into four parallel jobs. The parts form one standard Brotli stream. We checked that the previous native reader could extract the folder.
- On compatible Arm processors, JPEG blocks use vector instructions for the zlib checksum. This preserves the compressed bytes. JPEG remains the largest source of the size gap.

As a separate compatibility check, we compared native Hybrid payloads on eight more macOS executables. Seven shrank. One (`kmutil`) grew by 9,348 bytes. The combined size fell by 49,342 bytes. The previous and current native decoders restored both versions of each payload with matching SHA-256 digests. These checks are outside the timed results and file counts below.

### Cost of the stronger compression settings

The six JPEGs, ICU data and TrueType font account for 7,836,626 bytes of the difference on the 27 real inputs. The table shows the sum of individual median times for each group when packed separately. The times include CLI startup. The folder comparison below uses a single invocation per operation.

| Input | Hybrid pack | Maximum pack | Hybrid extract | Maximum extract | Extra bytes saved by Maximum |
|---|---:|---:|---:|---:|---:|
| JPEG | 52.11 ms | 867.83 ms | 43.09 ms | 318.00 ms | 3,185,699 |
| ICU | 59.79 ms | 1,265.31 ms | 58.55 ms | 410.13 ms | 2,842,957 |
| TrueType | 50.21 ms | 939.94 ms | 56.35 ms | 167.37 ms | 1,807,970 |
| Mach-O | 26.84 ms | 396.88 ms | 23.12 ms | 63.15 ms | 348,109 |
| TAR | 11.65 ms | 125.61 ms | 7.07 ms | 16.75 ms | 42,425 |
| Binary records | 11.57 ms | 114.51 ms | 9.36 ms | 35.73 ms | 50,299 |
| Sorted text | 12.89 ms | 181.53 ms | 11.87 ms | 11.40 ms | 35,026 |

### Mixed folder with 171 files

The folder contained 171 files in 28 directories, totaling 105,234,120 bytes. Hybrid beat Fast on packing time in 6 of 51 rounds and on extraction time in 25 of 51. Against TAR + Zstandard -3 the counts were 24 and 50, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 61,898,749 | 0.1178 | 0.1223 | 0.1311 |
| Previous Hybrid | 3 | 62,041,950 | 0.1240 | 0.1290 | 0.1311 |
| NOP Fast | 51 | 64,599,958 | **0.1024** | **0.1222** | **0.1299** |
| NOP Maximum | 3 | **53,422,428** | 2.6639 | 0.8695 | 0.7750 |
| TAR + Zstandard -3 | 51 | 67,205,007 | 0.1101 | 0.1517 | 0.1390 |

### The same data in 27 archives

We archived the same files as 27 inputs. Compared with Fast, Hybrid used 2.47% more time to pack and 1.48% more time to extract. Hybrid beat Fast on packing time in 3 of 9 rounds and on extraction time in 4 of 9. Against TAR + Zstandard -3 the counts were 9 and 9, respectively. By individual median, Hybrid beat TAR + Zstandard -3 on size for 19 inputs, packing time for 21 and extraction time for 23.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 61,897,148 | 0.3544 | 0.3409 | 1.4162 |
| Previous Hybrid | 3 | 62,040,349 | 0.3868 | 0.3381 | 1.5466 |
| NOP Fast | 9 | 64,598,357 | **0.3458** | **0.3359** | 1.3961 |
| NOP Maximum | 3 | **53,422,875** | 6.0006 | 1.5227 | 2.4283 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.4163 | 0.4106 | **0.5949** |

### All 28 inputs including generated files

Adding a generated CSV directory brought the set to 28 inputs, 40,171 files and 105,699,720 bytes. Compared with Fast, Hybrid used 2.47% less time to pack and 8.79% more time to extract. Hybrid beat Fast on packing time in 2 of 3 rounds and on extraction time in 0 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 61,906,677 | **1.1309** | 1.9497 | 1.5934 |
| Previous Hybrid | 3 | 62,049,878 | 1.3117 | 1.8259 | 1.6863 |
| NOP Fast | 3 | 64,622,797 | 1.1595 | **1.7921** | 1.5500 |
| NOP Maximum | 3 | **53,432,404** | 6.9921 | 3.3437 | 2.5820 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 2.0115 | 3.6738 | **0.7670** |

### How we measured the mixed data

- The test machine was an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. We ran local CLI builds with optional native codecs, the macOS launcher and embedded CPython 3.12. The public source includes the core and CLI. The native desktop launcher has additional optimizations. Its times and sizes may differ from the Python CLI.
- We ran `nop c INPUT -o ARCHIVE -m hybrid --no-progress` and substituted `fast` and `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. Each time includes process startup through exit. Testing measures archive verification separately from extraction. Hardware load and storage activity can affect these results.
- We rotated all five configurations across three complete rounds, then ran another 48 folder rounds and six rounds of real inputs with the new Fast, Hybrid and TAR + Zstandard -3. Each column shows the median of round totals. The 27-input series excludes case 21, the generated CSV directory. Its first three rounds reuse the corresponding trials from the full set.
- We checked the source inventories, binaries, archive hashes, directory sets, paths, file sizes and SHA-256 digests. All **632,832 restored-file comparisons** matched across 1,065 archives. This count includes repeated checks. It counts each extraction only once. We also matched the SHA-256 digests of all 261 Fast, Maximum and previous Hybrid archives from the three complete rounds against our earlier run.
- The CSV files use `prior-hybrid` for the earlier build, `candidate-fast`, `candidate-hybrid` and `candidate-max` for the new build, and `tar-zstd3` for the reference. Raw times are in nanoseconds.

## Hybrid stream comparison

On December 29, 2026, NOPECUBE LLC tested Hybrid on the same 171 files as the [previous build](#jpeg-icu-and-truetype-on-macos). The folder archive shrank by **459,462 bytes** to **62,041,950 bytes**. That closed 5.06% of the gap to Maximum. The remaining difference was **8,619,522 bytes**. Compared with Fast, Hybrid used 7.3% more time to pack and 0.4% more time to extract.

[1,065 trials](docs/compact-trials.csv) · [Round totals](docs/compact-rounds.csv)

### Changes in archive size

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 15,489,422 | 15,486,042 | 3,380 | 12,300,343 |
| ICU | 11,308,925 | 11,242,829 | 66,096 | 8,330,309 |
| TrueType | 13,485,847 | 13,291,807 | 194,040 | 11,480,737 |
| Mach-O | 2,282,822 | 2,086,876 | 195,946 | 1,720,255 |

- The macOS encoder splits long TrueType flag sequences and large groups of related Mach-O subtypes into parallel jobs. Each channel or CPU family still produces a single Brotli stream. No new frame type is required.
- Hybrid searches the final odd-byte chunk of an ICU resource group more thoroughly when the group ends in a 32-bit table. It probes JPEG data more often for 64 KiB after a match and less often elsewhere. Two of the six JPEG files benefited.

### Where Maximum still saves space

The six JPEGs, ICU data and TrueType font account for 7,909,289 bytes of the difference on the 27 real inputs. The table shows the sum of individual median times for each group when packed separately. The times include CLI startup. The folder comparison below uses a single invocation per operation.

| Input | Hybrid pack | Maximum pack | Hybrid extract | Maximum extract | Extra bytes saved by Maximum |
|---|---:|---:|---:|---:|---:|
| JPEG | 52.20 ms | 891.33 ms | 43.69 ms | 320.58 ms | 3,185,699 |
| ICU | 57.70 ms | 1,212.63 ms | 61.61 ms | 435.76 ms | 2,912,520 |
| TrueType | 54.51 ms | 1,013.94 ms | 57.50 ms | 183.23 ms | 1,811,070 |
| Mach-O | 26.90 ms | 431.43 ms | 22.58 ms | 67.51 ms | 366,621 |

### One archive for 171 files

The folder contained 171 files in 28 directories, totaling 105,234,120 bytes. Hybrid beat Fast on packing time in 11 of 51 rounds and on extraction time in 23 of 51. Against TAR + Zstandard -3 the counts were 24 and 51, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 62,041,950 | 0.1131 | 0.1224 | **0.1299** |
| Previous Hybrid | 3 | 62,501,412 | **0.1052** | 0.1296 | 0.1490 |
| NOP Fast | 51 | 64,599,958 | 0.1054 | **0.1218** | 0.1326 |
| NOP Maximum | 3 | **53,422,428** | 3.3240 | 0.9494 | 0.8350 |
| TAR + Zstandard -3 | 51 | 67,205,018 | 0.1075 | 0.1431 | 0.1372 |

### Separate archives for 27 real inputs

We archived the same files as 27 inputs. Compared with Fast, Hybrid used 1.9% more time to pack and 0.3% less time to extract. Hybrid beat Fast on packing time in 2 of 9 rounds and on extraction time in 6 of 9. Against TAR + Zstandard -3 the counts were 8 and 9, respectively. By individual median, Hybrid beat TAR + Zstandard -3 on size for 18 inputs, packing time for 18 and extraction time for 23.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 62,040,349 | 0.3707 | 0.3370 | 1.4481 |
| Previous Hybrid | 3 | 62,499,811 | 0.3922 | **0.3306** | 1.5636 |
| NOP Fast | 9 | 64,598,357 | **0.3639** | 0.3380 | 1.4556 |
| NOP Maximum | 3 | **53,422,875** | 6.0661 | 1.5695 | 2.4826 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.4057 | 0.3896 | **0.5809** |

### Separate archives for all 28 inputs

Adding a generated CSV directory brought the set to 28 inputs, 40,171 files and 105,699,720 bytes. Compared with Fast, Hybrid used 7.3% less time to pack and 4.5% more time to extract. Hybrid beat Fast on packing time in 3 of 3 rounds and on extraction time in 1 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 62,049,878 | **1.1394** | 1.9034 | 1.6244 |
| Previous Hybrid | 3 | 62,509,340 | 1.2654 | 2.2122 | 1.7178 |
| NOP Fast | 3 | 64,622,797 | 1.2294 | **1.8209** | 1.5787 |
| NOP Maximum | 3 | **53,432,404** | 7.1184 | 3.1578 | 2.6209 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 2.0070 | 3.7007 | **0.7457** |

### Test method for parallel streams

- The test machine was an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. We ran local CLI builds with optional native codecs, the macOS launcher and embedded CPython 3.12. The public source includes the core and CLI. The native desktop launcher has additional optimizations. Its times and sizes may differ from the Python CLI.
- We ran `nop c INPUT -o ARCHIVE -m hybrid --no-progress` and substituted `fast` and `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. Each time includes process startup through exit. Testing measures archive verification separately from extraction. Hardware load and storage activity can affect these results.
- We rotated all five configurations across three complete rounds, then ran another 48 folder rounds and six rounds of real inputs with the new Fast, Hybrid and TAR + Zstandard -3. Each column shows the median of round totals. The 27-input series excludes case 21, the generated CSV directory. Its first three rounds reuse the corresponding trials from the full set.
- We checked the source inventories, binaries, archive hashes, directory sets, paths, file sizes and SHA-256 digests. All **632,832 restored-file comparisons** matched across 1,065 archives. This count includes repeated checks. It counts each extraction only once. We also matched the SHA-256 digests of all 261 Fast, Maximum and previous Hybrid archives from the three complete rounds against our earlier run.
- The CSV files use `prior-hybrid` for the earlier build, `candidate-fast`, `candidate-hybrid` and `candidate-max` for the new build, and `tar-zstd3` for the reference. Raw times are in nanoseconds.

## JPEG, ICU and TrueType on macOS

On December 29, 2026, NOPECUBE LLC tested a new Hybrid encoder on the same 171 files. It saved **925,597 bytes** compared with the previous Hybrid build. Its folder archive was **62,501,412 bytes**. Maximum still saved another **9,078,984 bytes**. Hybrid took 3.1% longer than Fast to pack the folder. On the 27 real inputs it took 7.6% longer to pack and 1.5% longer to extract. Hybrid led Fast in both directions on the full set including the generated files.

[1,065 trials](docs/density-trials.csv) · [Round totals](docs/density-rounds.csv) · [First Hybrid measurements](#hybrid-mode-on-macos)

### Where Hybrid saved space

| Input | Previous Hybrid (bytes) | Hybrid (bytes) | Saved (bytes) | Maximum (bytes) |
|---|---:|---:|---:|---:|
| JPEG | 15,574,397 | 15,489,422 | 84,975 | 12,300,343 |
| ICU | 12,016,168 | 11,308,925 | 707,243 | 8,330,309 |
| TrueType | 13,619,226 | 13,485,847 | 133,379 | 11,480,737 |

- JPEG blocks use a short search for repeated byte patterns. Two of six images benefited. The other four stayed literal. The new path emits ordinary zlib records without decoding pixels.
- ICU resources with similar UTF-16 text share a compression window. Hybrid spends more time on low bytes of strings. Fast uses a shorter search.
- TrueType separates instructions from operands, adjusts the compression window by field and reconstructs independent instruction ranges in parallel. Fast and Hybrid share this change.

### Single folder

The folder contained 171 files in 28 directories, totaling 105,234,120 bytes. Hybrid beat Fast on packing time in 14 of 51 rounds and on extraction time in 26 of 51. Against TAR + Zstandard -3 the counts were 24 and 49, respectively. Hybrid had a lower median packing time despite winning fewer than half the paired rounds. The order can change with system load.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 62,501,412 | 0.1228 | **0.1244** | **0.1359** |
| Previous Hybrid | 3 | 63,427,009 | 0.1274 | 0.1285 | 0.1592 |
| NOP Fast | 51 | 64,599,958 | **0.1191** | 0.1249 | 0.1371 |
| NOP Maximum | 3 | **53,422,428** | 3.1371 | 0.9781 | 0.8496 |
| TAR + Zstandard -3 | 51 | 67,205,024 | 0.1275 | 0.1527 | 0.1423 |

### Real inputs packed individually

We archived the same files as 27 inputs. Hybrid beat Fast on packing time in 2 of 9 rounds and on extraction time in 3 of 9. Against TAR + Zstandard -3 the counts were 9 and 9, respectively. By individual median, Hybrid beat TAR + Zstandard -3 on size for 18 inputs, packing time for 22 and extraction time for 24.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 62,499,811 | 0.4117 | 0.3660 | 1.5023 |
| Previous Hybrid | 3 | 63,425,408 | 0.3916 | 0.3814 | 1.6261 |
| NOP Fast | 9 | 64,598,357 | **0.3826** | **0.3604** | 1.5176 |
| NOP Maximum | 3 | **53,422,875** | 6.6938 | 1.6417 | 2.6950 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.4400 | 0.4363 | **0.6143** |

### Complete set including 40,000 small files

Adding a generated CSV directory brought the set to 28 inputs, 40,171 files and 105,699,720 bytes. Hybrid beat Fast on packing time in 2 of 3 rounds and on extraction time in 3 of 3. Against TAR + Zstandard -3 the counts were 3 and 3, respectively.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 62,509,340 | **1.1766** | **2.0123** | 1.7738 |
| Previous Hybrid | 3 | 63,434,937 | 1.3043 | 2.1880 | 1.7787 |
| NOP Fast | 3 | 64,622,797 | 1.1894 | 2.2683 | 1.6509 |
| NOP Maximum | 3 | **53,432,404** | 7.7551 | 3.6403 | 2.8497 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 2.0455 | 4.1905 | **0.8226** |

### How we tested the encoder changes

- The test machine was an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. We ran local CLI builds with optional native codecs, the macOS launcher and embedded CPython 3.12. The public source includes the core and CLI. The native desktop launcher has additional optimizations. Its times and sizes may differ from the Python CLI.
- We ran `nop c INPUT -o ARCHIVE -m hybrid --no-progress` and substituted `fast` and `max` for the other modes. The reference piped USTAR into `zstd -3 -T0`. Each time includes process startup through exit. Testing measures archive verification separately from extraction. Hardware load and storage activity can affect these results.
- We rotated all five configurations across three complete rounds, then ran another 48 folder rounds and six rounds of real inputs with the new Fast, Hybrid and TAR + Zstandard -3. Each column shows the median of round totals. The 27-input series excludes case 21, the generated CSV directory. Its first three rounds reuse the corresponding trials from the full set.
- We checked the source inventories, binaries, archive hashes, directory sets, paths, file sizes and SHA-256 digests. All **632,832 restored-file comparisons** matched across 1,065 archives. This count includes repeated checks. It counts each extraction only once.
- The CSV files use `prior-hybrid` for the earlier build, `candidate-fast`, `candidate-hybrid` and `candidate-max` for the new build, and `tar-zstd3` for the reference. Raw times are in nanoseconds.

## Hybrid mode on macOS

On December 29, 2026, NOPECUBE LLC compared three modes in the same local NOP build with TAR + Zstandard -3. **Hybrid** samples ordinary blocks and groups of small files, tries a deeper search where it can help and keeps fast paths for media, fonts and streams. **Maximum** still produced the smallest totals. Hybrid matched Maximum on the 40,000 small CSV files at 9,529 bytes. Its 171-file folder archive used 10,004,581 more bytes than Maximum.

[All 768 trials](docs/hybrid-trials.csv) · [Totals for each round](docs/hybrid-rounds.csv)

### 27 real inputs

We packed the 171 files as 27 separate inputs totaling 105,234,120 bytes. Hybrid finished packing first in 8/9 rounds and extracting first in 9/9 rounds against TAR + Zstandard -3. Looking at individual inputs, Hybrid produced fewer bytes on 17/27, packed faster on 21/27 and extracted faster on 23/27 by median time or size.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 9 | 63,425,408 | 0.3809 | 0.3490 | 1.4196 |
| NOP Fast | 3 | 64,928,517 | **0.3728** | **0.3477** | 1.4259 |
| NOP Maximum | 3 | **53,422,875** | 6.1101 | 1.5261 | 2.4286 |
| TAR + Zstandard -3 | 9 | 67,189,136 | 0.4160 | 0.4114 | **0.6054** |

Six JPEG images, an ICU data file and a TrueType font accounted for 9,098,402 of the 10,002,533 extra bytes compared with Maximum. Hybrid skips the slower JPEG repacking step and limits the search on the other two files.

### 171 files in one folder

The same input bytes went into a single archive with 28 directories. Hybrid finished packing first in 36/51 rounds and extracting first in 49/51 rounds against TAR + Zstandard -3. The first 15 rounds gave a packing median of 0.1165 s for Hybrid and 0.1096 s for TAR + Zstandard -3. Hybrid was faster in six of those rounds. Small time differences on this workload are sensitive to storage activity.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 51 | 63,427,009 | 0.1058 | 0.1238 | **0.1334** |
| NOP Fast | 3 | 64,930,118 | **0.1009** | **0.1231** | 0.1357 |
| NOP Maximum | 3 | **53,422,428** | 2.6072 | 0.8721 | 0.7696 |
| TAR + Zstandard -3 | 51 | 67,205,035 | 0.1094 | 0.1439 | 0.1362 |

### 28 inputs including the generated CSV directory

The complete set contained 40,171 files and 105,699,720 bytes. Hybrid finished packing first in 3/3 rounds and extracting first in 3/3 rounds against TAR + Zstandard -3.

| Configuration | Rounds | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|---:|
| NOP Hybrid | 3 | 63,434,937 | 1.1555 | 1.9820 | 1.5684 |
| NOP Fast | 3 | 64,952,957 | **1.0805** | **1.8560** | 1.5489 |
| NOP Maximum | 3 | **53,432,404** | 7.1580 | 3.2502 | 2.5889 |
| TAR + Zstandard -3 | 3 | 67,436,369 | 1.9743 | 3.6866 | **0.8068** |

### Measurement and verification

- We used a 10-core Apple M4 with 16 GiB of memory and macOS 27.2, the native macOS launcher, embedded CPython 3.12 and optional native codecs. The public CLI includes Hybrid. The timed desktop launcher has additional optimizations. Source-only runs may differ in speed and size.
- The command was `nop c INPUT -o ARCHIVE -m hybrid --no-progress`, with `fast` and `max` for the other NOP modes. The reference streamed USTAR through `zstd -3 -T0`. Timings include command startup through exit. Test time measures archive verification separately.
- Three rounds rotated all four configurations. The 27-input totals exclude the generated directory, case 21. For Hybrid and TAR + Zstandard -3, we added six paired real-input runs and 12 paired folder runs. Because folder times varied widely, we added 36 more paired folder rounds with the same binaries and alternating order. All 51 folder rounds contribute to the medians. Each column shows the median of round totals. Raw times are in nanoseconds. The CSV labels use `candidate-hybrid`, `candidate-fast`, `candidate-max` and `tar-zstd3`.
- After every extraction, we compared the directory set, relative paths, sizes and file SHA-256 hashes. All **502,572 file comparisons** matched. The 27-input subset of the original three rounds counts only once. We also rechecked the source manifests, CLI binaries and hashes of all 768 archives.

## macOS CLI speed comparison

On December 29, 2026, NOPECUBE LLC tested local macOS CLI builds on an Apple M4 with 10 CPU cores, 16 GiB of memory and macOS 27.2. **Fast** beat TAR + Zstandard -3 on size, packing time and extraction time for the full set of 28 inputs. Fast used fewer bytes and had lower median times in both directions across 15 paired folder runs. **Maximum** kept the smallest total in each comparison. The fastest and smallest results came from different modes.

[Download all 459 trials](docs/speed-trials.csv) · [Download the round totals](docs/speed-rounds.csv)

### Head-to-head comparison on 171 files

In the first three rounds Fast won two of three packing runs, while TAR + Zstandard -3 had the lower median packing time. We kept those rounds and ran 12 more with alternating order and the same binaries. Over all 15 rounds, NOP won **10 of 15** on packing time and **15 of 15** on extraction time. The differences are sensitive to disk activity.

| Configuration | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|
| NOP Fast | **65,922,764** | **0.1057** | **0.1218** | 0.1388 |
| TAR + Zstandard -3 | 67,205,006 | 0.1080 | 0.1406 | **0.1380** |

### All five configurations on the same folder

The input contained 105,234,120 bytes. This table covers the three original rounds with every configuration. Balanced saved time packing at a cost of 242,204 extra bytes compared with Prior Balanced.

| Configuration | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|
| NOP Fast | 65,922,764 | 0.1138 | **0.1293** | 0.1372 |
| NOP Balanced | 57,151,873 | 0.5297 | 0.2681 | 0.2509 |
| Prior Balanced | 56,909,669 | 0.5588 | 0.2862 | 0.2380 |
| NOP Maximum | **53,422,428** | 2.7639 | 0.9517 | 0.8229 |
| TAR + Zstandard -3 | 67,205,038 | **0.1068** | 0.1434 | **0.1350** |

### All 28 inputs packed separately

This set adds a generated directory containing 40,000 small CSV files. The complete set held 40,171 files and 105,699,720 bytes. Fast beat TAR + Zstandard -3 in 3 of 3 packing rounds and 3 of 3 extraction rounds.

| Configuration | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|
| NOP Fast | 65,900,742 | **1.2454** | 2.1379 | 1.5866 |
| NOP Balanced | 57,163,867 | 1.9127 | **1.9928** | 1.7980 |
| Prior Balanced | 56,921,663 | 2.0838 | 2.1600 | 1.8566 |
| NOP Maximum | **53,432,404** | 6.8083 | 3.0270 | 2.5563 |
| TAR + Zstandard -3 | 67,436,369 | 2.0948 | 3.9556 | **0.7699** |

### The 27 real inputs alone

These are the same 171 files as the folder test, split into 27 archives. The table excludes the generated CSV directory. Command startup has more impact here.

| Configuration | Bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|
| NOP Fast | 65,876,302 | 0.4902 | **0.3570** | 1.4754 |
| NOP Balanced | 57,154,338 | 1.0540 | 0.5094 | 1.6621 |
| Prior Balanced | 56,912,134 | 1.2482 | 0.5102 | 1.7069 |
| NOP Maximum | **53,422,875** | 5.9488 | 1.5487 | 2.4196 |
| TAR + Zstandard -3 | 67,189,136 | **0.4107** | 0.4152 | **0.6051** |

### How to interpret the results

- Both NOP builds used the macOS launcher with embedded CPython 3.12 and native codecs. Prior Balanced used the encoder before this speed update. The public source includes the core codec changes. The desktop package's native launcher adds a separate path for eligible folders. Running the Python CLI alone can give different timings and sizes.
- We used `nop c INPUT -o ARCHIVE -m fast --no-progress` for Fast and changed the mode for Balanced and Maximum. The reference streamed USTAR through `zstd -3 -T0`. We rotated the order of the five configurations and timed each command from launch to exit. Except for the 15-round comparison, each column is the median of three rounds. We summed the individual inputs within a round before computing the median.
- Test time measures archive verification separately from extraction. After extraction we compared every path, file size, SHA-256 hash and directory with the source. All **609,234 file comparisons** matched across the 459 round trips. The 27-input table reuses a subset of those trials.
- The CSV files label the three new modes `candidate-fast`, `candidate-balanced` and `candidate-max`. The other labels are `prior-balanced` and `tar-zstd3`. In the separate trials, case 21 is the generated directory. Execution times are in nanoseconds. This comparison covers one machine and one data set.

## NOP 1.8.7 release measurements

NOP Balanced produced the smallest total archive size in all three comparisons on a Mac mini M4. **TAR + Zstandard packed and extracted the single folder fastest.** For separate archives, the fastest choice depended on the files.

[Explore the charts and user guide](https://nopecube.com/projects/nop-compress/) · [Download the measurements (CSV)](https://nopecube.com/assets/nop/measurements.csv)

The tables show medians of three rounds. Lower is better in every column. Bold marks the best result among the six configurations.

### One folder containing 171 files

The original folder held 105,234,120 bytes. NOP saved 444,791 bytes over 7z, the next smallest archive. Choosing TAR + Zstandard for speed added 10,155,891 bytes compared with NOP.

| Method | Archive bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|
| NOP 1.8.7 Balanced | **57,049,159** | 0.631 | 0.267 | 0.231 |
| 7z LZMA2 -5 | 57,493,950 | 9.410 | 1.029 | 0.905 |
| TAR + XZ -6 | 58,068,944 | 6.652 | 0.590 | 0.988 |
| RAR m3 | 61,040,878 | 1.822 | 0.295 | 0.224 |
| ZIP Deflate -5 | 67,160,433 | 2.069 | 0.387 | 0.308 |
| TAR + Zstandard -3 | 67,205,050 | **0.111** | **0.163** | **0.167** |

### The same files in 27 separate archives

NOP was fastest to pack 17 of the 27 inputs and produced the smallest archive for 10. It extracted 16 inputs faster than TAR + Zstandard, but Zstandard finished the full set about 96 ms sooner.

| Method | Archive bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|
| NOP 1.8.7 Balanced | **57,051,624** | **1.143** | 0.504 | 1.793 |
| 7z LZMA2 -9 | 57,401,066 | 9.840 | 1.152 | 1.079 |
| TAR + XZ -9 | 57,422,664 | 17.332 | 1.617 | 3.061 |
| TAR + Zstandard -19 | 60,108,068 | 15.127 | **0.408** | 0.614 |
| RAR m5 solid | 60,788,371 | 3.201 | 0.497 | **0.407** |
| ZIP Deflate -9 | 66,370,069 | 34.027 | 0.574 | 0.495 |

The six JPEGs illustrate why the file mix matters. Together, their NOP archives were 17.35% smaller than the TAR + Zstandard archives. Across the other 21 inputs, 7z took 42,123,602 bytes and NOP took 44,457,460. Eight NOP archives were slightly larger than their original inputs.

### 28 separate archives including generated data

The extra input contained 40,000 generated CSV files totaling 465,600 bytes. NOP stored this set in 9,529 bytes and extracted it in 1.835 seconds. Adding this one workload moved NOP from third to first in total extraction time.

| Method | Archive bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|
| NOP 1.8.7 Balanced | **57,061,153** | **2.403** | **2.348** | 1.944 |
| TAR + XZ -9 | 57,532,988 | 19.308 | 5.531 | 3.278 |
| 7z LZMA2 -9 | 57,593,937 | 11.023 | 4.289 | 1.100 |
| TAR + Zstandard -19 | 60,362,389 | 18.175 | 3.898 | 0.782 |
| RAR m5 solid | 62,543,218 | 4.187 | 3.467 | **0.506** |
| ZIP Deflate -9 | 71,070,171 | 36.226 | 4.297 | 0.601 |

### How we measured

We tested a macOS build of NOP 1.8.7 on a 10-core Apple M4 with 16 GiB of memory and macOS 27.2. These timings apply to this machine and workload. Linux and Windows performance can differ.

NOP used Balanced throughout. The separate-archive tests used higher compression settings for the other methods, as shown above. 7-Zip 26.06 created both ZIP and 7z archives. We used RAR 7.23, bsdtar 3.5.3, XZ 5.8.5 and Zstandard 1.6.0.

We rotated the running order and timed each command from launch to exit. For separate archives, we summed times within each round before taking the median. The test column measures each tool’s own integrity check. For TAR, this included checking the compressed stream and listing its members.

After timing, we compared restored paths, byte counts and SHA-256 hashes with the originals. All 522 archives across the six configurations passed. These checks cover names and file contents. Keep your originals if you need permissions or extended attributes.

## Source build comparison

On December 28, 2026, NOPECUBE LLC repeated the tests on a 10-core Apple M4 with 16 GiB of memory and macOS 27.2. **Source** is the encoder tested on December 28, before the macOS speed update. **Previous** is the encoder before these changes. Both ran with CPython 3.12, compiled codec modules and optional native acceleration.

### One folder

Maximum saved **49.23%** of the original 105,234,120 bytes. Its archive was **7.08% smaller** than the closest competing archive, 7z LZMA2 -5. Balanced saved 139,490 bytes over the previous Balanced encoder. TAR + Zstandard -3 was fastest for packing and extraction.

| Configuration | Archive bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|
| Source Maximum | 53,422,428 | 2.835 | 0.810 | 0.782 |
| Previous Maximum | 54,691,911 | 2.682 | 0.739 | 0.694 |
| Source Balanced | 56,909,669 | 0.594 | 0.297 | 0.229 |
| Previous Balanced | 57,049,159 | 0.521 | 0.322 | 0.230 |
| 7z LZMA2 -5 | 57,493,950 | 10.022 | 1.039 | 0.945 |
| TAR + XZ -6 | 58,070,628 | 7.085 | 0.602 | 1.080 |
| RAR m3 | 61,040,878 | 2.302 | 0.368 | 0.281 |
| ZIP Deflate | 67,160,433 | 2.229 | 0.383 | 0.313 |
| TAR + Zstandard -3 | 67,205,022 | 0.156 | 0.230 | 0.173 |

Each column shows the median of three runs. Timings include command startup and varied with background activity. Both NOP modes took longer to pack than their previous versions in these runs. Maximum also took longer to extract.

### Separate archives

The first column of sizes covers 27 real inputs containing the same 171 files. The second adds a generated directory with 40,000 small CSV files, bringing the total to 105,699,720 bytes. Each configuration ran once per input. The settings differ from the folder test.

| Configuration | 27 archives (bytes) | 28 archives (bytes) |
|---|---:|---:|
| Source Maximum | 53,422,875 | 53,432,404 |
| Previous Maximum | 54,692,358 | 54,701,887 |
| Source Balanced | 56,910,116 | 56,919,645 |
| Previous Balanced | 57,049,606 | 57,059,135 |
| 7z LZMA2 -9 | 57,401,066 | 57,593,937 |
| TAR + XZ -9 | 57,422,664 | 57,532,988 |
| TAR + Zstandard -19 | 60,108,068 | 60,362,389 |
| RAR m5 solid | 60,788,371 | 62,543,218 |
| ZIP Deflate -9 | 66,370,069 | 71,070,171 |

Maximum beat all five competing configurations on **15 of 27** real inputs. It reduced the size of three archives compared with the previous Maximum encoder and left the other 24 unchanged. Individual results vary. For example, ZIP Deflate -9 produced a smaller archive for several PNG images.

### What changed

- For sorted text, Maximum compares a stream that stores shared line prefixes with a plain LZMA2 stream and keeps the smaller candidate.
- For supported ICU data packages, Maximum groups related resources and retains match history across blocks. Its decoder still uses a dictionary of at most 16 MiB.
- For TrueType fonts, Balanced searches for longer matches in hint data. Maximum uses Fast-LZMA2 when available and limits concurrent encoders across fonts.

All configurations passed their archive tests. We verified every restored file by path, size and SHA-256. The previous reader also restored all 171 files and 28 directories from both revised folder archives.

[Download the 45 measurement rows](docs/source-results.csv) for the 27 individual folder runs and 18 separate-archive totals. Times in the CSV are in nanoseconds. The 27-input totals are a subset of the 28-input totals.
