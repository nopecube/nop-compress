# NOP Compress benchmarks

[Source build comparison](#source-build-comparison) · [Source measurements (CSV)](docs/source-results.csv)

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

On December 28, 2026, NOPECUBE LLC repeated the tests on a 10-core Apple M4 with 16 GiB of memory and macOS 27.2. **Source** is the revised encoder in this repository. **Previous** is the encoder before these changes. Both ran with CPython 3.12, compiled codec modules and optional native acceleration. The Store app and downloadable 1.8.7 packages have not been replaced.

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
