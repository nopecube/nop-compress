# NOP Compress

Lossless desktop archiving from [Nopecube](https://nopecube.com/). This repository is for distribution and documentation. NOP Compress is proprietary. Its implementation is kept private.

## Downloads

[Official releases and SHA-256 checksums](https://github.com/nopecube/nop-compress/releases) · [Performance charts and user guide](https://nopecube.com/projects/nop-compress/)

Choose the asset for your operating system and CPU. If no matching package is listed, that build is still pending. The automatically generated GitHub archives contain documentation only. Keep your originals and a separate backup while testing the beta.

## What we measured

We packed 171 files (105,234,120 bytes) into one archive using each tool. NOP 1.8.7 produced the smallest archive in this test. TAR + Zstandard was fastest. We verified every restored file against its original SHA-256 hash.

| Tool | Archive bytes | Pack (s) | Extract (s) |
|---|---:|---:|---:|
| NOP 1.8.7 Balanced | 57,049,159 | 0.631 | 0.267 |
| 7z LZMA2 -5 | 57,493,950 | 9.410 | 1.029 |
| TAR + XZ -6 | 58,068,944 | 6.652 | 0.590 |
| RAR m3 | 61,040,878 | 1.822 | 0.295 |
| ZIP Deflate -5 | 67,160,433 | 2.069 | 0.387 |
| TAR + Zstandard -3 | 67,205,050 | 0.111 | 0.163 |

Apple M4, 16 GB, macOS 27.2. Median of three command-line runs, including process startup. Other inputs and machines will give different results.

## Quick start

1. Pick a folder and a destination outside it. Choose **Balanced** for everyday archiving. Enable verification.
2. Run an integrity test before sharing. A recipient needs NOP to extract a .nop file. Choose ZIP for wider compatibility.
3. Extract to a new folder and compare its contents with the originals.

From a terminal in the unpacked NOP directory on Linux, replace Project with your input path. For the Windows portable CLI use `.\nop-cli.exe` in place of `./nop`.

    ./nop c Project -o Project.nop -m balanced --verify
    ./nop t Project.nop
    ./nop x Project.nop -o Restored

© Nopecube LLC. Third-party components retain their respective licenses.
