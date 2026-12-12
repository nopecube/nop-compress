# NOP Compress 1.8.7 benchmarks

NOP Balanced produced the smallest total archive size in all three comparisons on a Mac mini M4. **TAR + Zstandard packed and extracted the single folder fastest.** For separate archives, the fastest choice depended on the files.

[Explore the charts and user guide](https://nopecube.com/projects/nop-compress/) · [Download the measurements (CSV)](https://nopecube.com/assets/nop/measurements.csv)

The tables show medians of three rounds. Lower is better in every column. Bold marks the best result among the six configurations.

## One folder containing 171 files

The original folder held 105,234,120 bytes. NOP saved 444,791 bytes over 7z, the next smallest archive. Choosing TAR + Zstandard for speed added 10,155,891 bytes compared with NOP.

| Method | Archive bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|
| NOP 1.8.7 Balanced | **57,049,159** | 0.631 | 0.267 | 0.231 |
| 7z LZMA2 -5 | 57,493,950 | 9.410 | 1.029 | 0.905 |
| TAR + XZ -6 | 58,068,944 | 6.652 | 0.590 | 0.988 |
| RAR m3 | 61,040,878 | 1.822 | 0.295 | 0.224 |
| ZIP Deflate -5 | 67,160,433 | 2.069 | 0.387 | 0.308 |
| TAR + Zstandard -3 | 67,205,050 | **0.111** | **0.163** | **0.167** |

## The same files in 27 separate archives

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

## 28 separate archives including generated data

The extra input contained 40,000 generated CSV files totaling 465,600 bytes. NOP stored this set in 9,529 bytes and extracted it in 1.835 seconds. Adding this one workload moved NOP from third to first in total extraction time.

| Method | Archive bytes | Pack (s) | Extract (s) | Test (s) |
|---|---:|---:|---:|---:|
| NOP 1.8.7 Balanced | **57,061,153** | **2.403** | **2.348** | 1.944 |
| TAR + XZ -9 | 57,532,988 | 19.308 | 5.531 | 3.278 |
| 7z LZMA2 -9 | 57,593,937 | 11.023 | 4.289 | 1.100 |
| TAR + Zstandard -19 | 60,362,389 | 18.175 | 3.898 | 0.782 |
| RAR m5 solid | 62,543,218 | 4.187 | 3.467 | **0.506** |
| ZIP Deflate -9 | 71,070,171 | 36.226 | 4.297 | 0.601 |

## How we measured

We tested a macOS build of NOP 1.8.7 on a 10-core Apple M4 with 16 GiB of memory and macOS 27.2. These timings apply to this machine and workload. Linux and Windows performance can differ.

NOP used Balanced throughout. The separate-archive tests used higher compression settings for the other methods, as shown above. 7-Zip 26.06 created both ZIP and 7z archives. We used RAR 7.23, bsdtar 3.5.3, XZ 5.8.5 and Zstandard 1.6.0.

We rotated the running order and timed each command from launch to exit. For separate archives, we summed times within each round before taking the median. The test column measures each tool’s own integrity check. For TAR, this included checking the compressed stream and listing its members.

After timing, we compared restored paths, byte counts and SHA-256 hashes with the originals. All 522 archives across the six configurations passed. These checks cover names and file contents. Keep your originals if you need permissions or extended attributes.
