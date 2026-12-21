# Third-party components

NOP Compress's own source is distributed under GPL-3.0-only. Third-party components retain their respective licenses. The source archives below are included for optional native builds. Their original notices remain in the archives.

| Component | Use and license | Notices |
| --- | --- | --- |
| [Brunsli](https://github.com/google/brunsli/tree/c18b9625ef045b0b89ebb4439ae2339e2160df71) | Optional JPEG repacking; MIT and BSD terms as supplied upstream. The included patch adds a decoder allocation bound. | [Brunsli](LICENSES/Brunsli.txt) |
| [Brotli](https://github.com/google/brotli/tree/4508218e7fef90fa4273286f7a415065946f2c43) | Optional native compression; MIT. | [Brotli](LICENSES/Brotli.txt) |
| [Fast-LZMA2](https://github.com/conor42/fast-lzma2/tree/9d13017df02e3a0c6cdd1dfd87e141a6a5e2ba30) | Optional native LZMA2 encoding; BSD 3-Clause. Some files retain additional upstream notices, including BSD or public domain notices. The BSD option is used for files offering a choice of licenses. | [Fast-LZMA2](LICENSES/Fast-LZMA2.txt), [Zstandard](LICENSES/Zstandard.txt), [xxHash](LICENSES/xxHash.txt) |

The native source archives, patches and pinned build information are in `installer/third_party/` and `installer/*.lock.json`. Preserve the individual source notices when modifying or redistributing these components.

The following dependencies are supplied separately.

- Python and its standard library: [Python license and notices](https://docs.python.org/3/license.html).
- [PyCryptodomex](https://www.pycryptodome.org/src/license) supplies AES for optional password protection. Its components have their own license terms. Install it separately.
- [Cython](https://github.com/cython/cython/blob/master/LICENSE.txt) is a build tool for optional native extensions.
- [libarchive](https://github.com/libarchive/libarchive/blob/master/COPYING) is an optional system library for additional archive formats. Availability and supported formats depend on the system.

Writing RAR archives calls a separately installed RAR executable. The source distribution does not include these separately installed packages or system libraries. Review their notices and any additional dependencies when distributing binaries.

The encrypted stream's final-record convention was informed by the [age specification](https://age-encryption.org/v1). NOP uses its own framing. The format also references [RFC 7914](https://www.rfc-editor.org/rfc/rfc7914) for scrypt.
