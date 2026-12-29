# NOP archive format

[Turkish translation](docs/translations/tr/FORMAT.md)

Version 1.8.13 adds [shared baseline JPEG models](#shared-jpeg-probability-tables-in-njd4), [progressive AC scan coding](#progressive-jpeg-ac-scans-in-njp1) and layout 3 of the ICU `NSI2` transform. These representations need a 1.8.13 reader with the relevant native codecs. Use `--compatible` to create unencrypted archives for older readers.

Version 1.8.12 introduced [three-byte TrueType contexts](#three-byte-truetype-contexts) and paired Mach-O packets (`NSB1` code 130). The latter requires the 1.8.12 native byte-lane decoder. Use `--compatible` to share unencrypted archives with older readers. The JPEG and ICU frame layouts are unchanged.

Version 1.8.11 introduced [JPEG DC prediction](#predicted-jpeg-differences-in-njd3) and [context-coded TrueType opcodes](#context-coded-truetype-opcodes). Both encodings require a 1.8.11 reader with the appropriate codecs. The ICU encoder still writes the existing `NSI2` layout.

Version 1.8.10 introduced [counted AC symbols](#counted-ac-symbols-in-njd2) for JPEG and [independent TrueType instruction packets](#independent-truetype-instruction-packets). These frames require a 1.8.10 reader with the corresponding codecs. Use `--compatible` when sharing unencrypted archives with earlier readers.

The 1.8.9 reader added [parallel JPEG entropy coding](#parallel-jpeg-entropy-coding) for Hybrid. Its `NJD1` frames require the native codec.

Version 1.8.8 introduced [JPEG byte stuffing](#jpeg-byte-stuffing), two ICU byte layouts in method 14 and a grouped TrueType layout in method 16. Use `--compatible` to disable these extensions and `NJD1` when sharing with older installations. The signature and the digest coverage stay the same.

NOP 1.8 introduced methods 14–16 for large compressible files, JPEG and TrueType in Balanced and Maximum modes. With the optional native codecs, Fast and Hybrid can also write existing stream (14) and TrueType (16) frames. Fast skips JPEG repacking. Hybrid may use method 15 for baseline JPEGs, method 17 for byte stuffing or ordinary zlib blocks (1) for repeated sequences. Fast and Hybrid can reorder ICU resources within the existing NSI2 permutation and adjust individual TrueType field settings. These earlier choices remain available. The initial representations can be read by 1.8.0. Version requirements for later representations are listed below. `NSB1`, `NJS2`, and XOR-transformed TrueType channels require NOP 1.8.5. The `NSI2` representation with parallel resource tables requires NOP 1.8.6. `NPQ1` in method 13 and `NSB1` code 129 require NOP 1.8.7.

NOP 1.7 adds method 13, which covers an entire file. It is available in all compression modes. `--compatible` disables this method.

NOP 1.6 adds the `S` record, which compresses the names and contents of consecutive small files in v1 directories together. Archives containing this record require at least 1.6. For earlier versions, `--compatible` disables the `S` record and method 11. This option cannot be used with password protection.

NOP 1.5 adds method 11 to the v1 frame and a separate v2 outer frame for password protection. Both require a reader of at least 1.5. Use `--compatible` when sharing with 1.4. The RGB and RGBA difference filter uses a standard XZ Delta header within method 3.

NOP 1.3 can use method 10 when `--embedded` is selected and a version 2 media manifest when `media backup --photos` is used. At least NOP 1.3 is needed to interpret these records. The optional `.nopd` and `.nopr` files are independent files. Creating them does not modify the `.nop` file.

NOP 1.2 adds methods 252 and 253 to the same frame. Archives using them require a reader of at least 1.2. The x86 filter in method 3 is described in the XZ stream's own header.

NOP 1.1 adds method 9 to the same frame. The 1.1 reader opens 1.0 archives. The 1.0 reader reports an unknown block method when it encounters an archive containing method 9. Files written using only the older methods can be shared between the two versions.

Multibyte integers are written in little-endian order. The letters below each correspond to one ASCII byte. Compression mode affects only the encoder's candidate selection. Decoding requires no mode, external dictionary, or model file.

## Frame

| Field | Bytes |
|---|---|
| Signature and version | `4e 4f 50 1a 01` |
| Root type | `F` file, `D` directory |
| Root data | File or directory body below |
| Integrity | 32 raw SHA-256 bytes, followed by end of stream |

A file body starts with a `uint64` original length. For methods 13–16, a single frame covers this length. For other methods, consecutive data blocks aligned from the start of the file, each at most 1,048,576 bytes, cover this length. All blocks except the last are full-sized. An empty file has no block header. The file name is not written at the root.

In a directory body, an individual child is written as `F` or `D`, a `uint8` UTF-8 name length, the name, and the corresponding body. `S` represents several files in the same directory. `E` closes that directory. A name is a single component. Siblings are in strictly increasing order by the key `NFC(name.casefold())`. Equal keys are rejected. The reference implementation's naming policy and extraction limits are in the [User guide](README.md).

The digest input is the concatenation, in stream order, of the signature/version, root type, all directory commands and name records, the eight-byte file lengths, and the original file bytes. Decoded file bytes enter the digest in place of compressed block headers and payloads. Different compression modes thus produce the same digest for the same logical tree.

## File-wide XOR rules

Method 13 appears once in the first block header and represents the entire file. The `uint32` length in the header is the number of bytes in the rule payload. It is in the range 1–1,048,576 and cannot exceed the original file length. The decoder counts the file's `uint64` length against the output quota. Other files' block history does not read or write this frame.

If the first four payload bytes are `NPQ1`, the numeric representation below applies. Otherwise, the rule payload starts with a `uint32` rule count. Rules are numbered in order. Each record starts with an ASCII tag. The masks below are 32-bit little-endian values. A reference is an unsigned, shortest-form LEB128 sequence of at most three bytes. There can be at most 32,768 rules.

| Tag | Fields | Bytes produced |
|---|---|---|
| `L` | 252 bytes | A 252-byte leaf preceded by four zero bytes |
| `A` | Six `uint32` values | A 64-word leaf. Coefficients corresponding to set bits of the index are XORed together. |
| `J` | Left reference, right reference, mask | A join of two subtrees of equal height. The mask is also applied to each word on the right. |
| `D` | One reference, mask | Two copies of the same subtree. The mask is also applied to each word in the second copy. |

Each subtree refers only to earlier rules. For each set bit in the binary representation of the number of complete 256-byte pieces in the file, from highest to lowest, a root reference and four-byte initial mask are written. Each root's height must equal the corresponding bit position. The final `file_length % 256` bytes are stored directly. The normal NOP SHA-256 digest covers all decoded file bytes.

### NPQ1 numeric records

Version 1.8.7 reserves four ASCII bytes (`NPQ1`) that cannot be confused with any valid rule count in method 13. It is used for files of at least 2 MiB. Next come one byte each for word width `w` (1, 2, 4, or 8) and column count `k`, followed by a `uint16` correction count `n`. All numbers are unsigned and little-endian. Row width is `1 ≤ w × k ≤ 128` bytes. `n ≤ 4096` is required.

For each column, coefficients `a, b, c` are stored in order, each in `w` bytes. At zero-based row `r`, each column's value is `(a + r × b + r × (r − 1) / 2 × c) mod 2^(8w)`. Division is performed on integers before the modulo operation. Columns are written in order. The final record is truncated to the original length.

Corrections consist of a `uint64` absolute position and one byte containing the original value. Positions must be within the file and strictly increasing. A correction does not affect the prediction. The total payload length is exactly `8 + 3wk + 9n` bytes. The encoder finds candidates from the first 64 KiB and checks every byte. If the correction limit is exceeded, it rereads the input and falls back to the ordinary methods.

## Large-file, JPEG, and TrueType frames

Methods 14–16 are written in the first and only frame of a file. Each requires `0 < payload_length ≤ original_length ≤ 64 MiB`. The decoder first counts the file against the output quota. The archive digest and file digest cover the original file bytes. These frames are independent of the 32-slot block history.

- **14** — Four ASCII bytes `NSL2`, one LZMA2 dictionary property byte, and one terminated raw LZMA2 stream. The dictionary is at most 16 MiB. No external dictionary is required.
  Version 1.8.4 can also store little-endian ICU `CmnD` packages with the `NSI1` signature. The dictionary byte and LZMA2 stream follow the same rules. In the LZMA2 output, resources are ordered by data format, 16 KiB size bucket, and first alias. Positions in the table of contents reflect this order. The decoder restores physical order by first name and rewrites the positions. Record alignment padding and aliases sharing a position are preserved.
  The `NSB1` signature introduced in 1.8.5 is followed by a one-byte transform code, a little-endian `uint32` intermediate length, and one Brotli stream except for codes 129 and 130. The original file is at most 8 MiB, and the intermediate length is between 1 and the original length. The stream produces exactly the intermediate length in bytes. Excess input, premature termination, and results inconsistent with the original length are rejected.
  - Code `1` means direct data. Values `2–64` specify record width `w`. In both cases, the intermediate length equals the original length. Column `j` contains positions `j, j+w, j+2w, …` of the original file. The decoder reads columns in increasing order starting at zero. No padding is added to the final incomplete record.
  - Code `128` is used for NUL-free ASCII text with every line ending in LF. For each line, the low seven bits of the marker with its high bit set give the number of bytes to copy from the start of the previous line. The previous line's LF is excluded. The first line has a count of zero. The remaining bytes, with their high bits clear, follow until the next marker or end of stream. The decoder restores the LF byte. The remaining bytes cannot contain NUL or LF. Other transform codes are invalid.
  - Code `129` is for multi-architecture Mach-O files containing two CPU families. The intermediate length equals the original length. First come the original big-endian `CA FE BA BE` header, the 32-bit architecture count (2–32), and the original 20-byte table entry for each architecture. Next come the length of the first compressed stream as a big-endian `uint32` and two independent Brotli streams. The second stream exactly fills the remaining space. Neither stream may be empty or larger than its corresponding raw region.
    1. The CPU type in the table changes exactly once. Each start must follow the table and must not overlap the preceding slice. The declared size is at least 4096 bytes, and the slice remains within the file. Each slice also carries the padding up to the next start or end of file.
    2. Slices in each CPU family are divided into 512 KiB stripes from their own starts. Stripes with the same index are placed consecutively in table order. Finished slices are skipped. Padding between the end of the table and the first slice is appended to the first family stream.
    3. If the CPU type is 7 or `0x01000007`, each stripe is scanned from left to right. If five bytes fit, the first byte is `E8` or `E9`, and the fifth byte is `00` or `FF`, the first byte's position within the slice is added to the intervening little-endian three bytes modulo 2²⁴. Decoding subtracts the same value. When five bytes fit, each `E8` or `E9` advances the scan by five bytes even if the high byte is unsuitable for transformation. Otherwise the scan advances by one byte. No matches are searched for across stripes.
  - Code `130` uses the same original Mach-O header and offset validation as code 129. The intermediate length equals the file length. Exactly four entries are required, with two consecutive entries per CPU family. Each span runs from its table offset to the next offset or end of file, including padding. Let `m` be the shortest span. Require `m >= 2^20` and each span at most `m + floor(m/8)`.
    1. Eight big-endian `uint32` lengths follow the original 88-byte table and header. Eight independent Brotli streams follow in that order. The lengths must consume the remaining payload exactly. Each is positive and no larger than that packet's decoded length.
    2. Set `w = ceil(floor(4*m/15)/16384)*16384`. Split every span at offsets `w`, `2*w` and `3*w`. Packet `4*f+j` joins piece `j` of spans `2*f` and `2*f+1` in that order, for `f=0,1` and `j=0..3`. Append the bytes between the table and the first span to packet zero. Each packet must decode to exactly the resulting length.
    3. Apply the code 129 x86 branch adjustment separately within each piece, using offsets relative to the original span start. Restore the leading padding without applying this adjustment. All other bytes are unchanged.
  - Version 1.8.6 adds the `NSI2` signature for large ICU `CmnD` packages. The original length is 16–64 MiB and a multiple of 16. The payload is smaller than the original length. All numbers below are little-endian.
    1. Four `uint16` values give the counts of other regions, `ResB`, `Dict`, and `cnvt` regions, in that order. The first group contains at least one region, and the other three groups together contain at least one. The total is at most 25,001. A position shared by multiple names is stored once. The 1.8.7 encoder may split key, text, and table fields of suitable `ResB` records into separate regions at 16-byte boundaries. The decoder uses the same position table.
    2. Each region has one `uint32` word in group order. The low 28 bits give its starting position in the original file. The four high bits select a layout. The first word must be zero. Positions must be unique, 16-byte aligned, and smaller than the file size. A region ends physically at the next start position. The last region ends at the end of the file. The header, table of contents, names, and padding bytes are also entirely within these regions.
    3. Each nonempty group stores two byte sequences called planes. Each region contributes half of its bytes to each plane in listed order. Layout 0 stores even bytes in the first plane and odd bytes in the second. Readers before 1.8.8 require layout 0. Layout 1 puts the first half of the region in the first plane and the second half in the second. Layouts 2 and 3 group byte pairs as described below. Layout codes 4–15 are invalid. Both sequences have length `h` and a piece count of `p = ceil(h / 3145728)`. In each sequence, `i` increases from zero. A piece extends from `floor(h × i / p)` to `floor(h × (i+1) / p)`, excluding the latter position.
    4. Each piece is preceded by a `uint32` payload length. Zero means raw data of the calculated piece length. Other values must be smaller than the piece length and give the length of a single Brotli stream. The window is at most 22 bits. The decoder must consume all input bytes, produce exactly the expected number of bytes from each piece, and verify that no extra data remains after the last piece. The decoder reverses the selected layouts and writes the regions to their original positions.
    5. Within a group, concatenate each maximal run of consecutive layout 2 regions, then split it into chunks of 524,288 byte pairs. The last chunk may be shorter. Compression piece boundaries do not reset this grouping. In each chunk, leave the odd bytes in order in the second plane. Write the even bytes to the first plane sorted by their paired odd byte, in ascending order from 0 to 255, preserving order within each bucket. To decode, count the second plane's bytes in this chunk. The cumulative counts give the bucket boundaries. For each odd byte in order, read the next unused even byte from its bucket and output the pair.
    6. In NOP 1.8.13, layout 3 adds first differences to the low bytes sorted by page. Its block boundaries follow layout 2, resetting at class boundaries, at every layout change and after each 524,288 pairs. Group adjacent regions of layout 3 before splitting them into blocks. For each block, encode as for layout 2 and then replace each sorted low byte with its difference from the preceding sorted low byte modulo 256. The initial predecessor is zero. Leave the high bytes unchanged. To decode, compute a running sum of the stored low bytes modulo 256, starting at zero for each block, before reversing the page permutation. There is no reset between page buckets or at a Brotli piece boundary.
- **15** — The classic representation is a single Brunsli stream. The decoder reconstructs the JPEG file structure, metadata, and coding details along with its DCT coefficients. The result must equal the length declared in the archive.
  The 1.8.4 reader also decodes four independent JPEG stripes with the `NJS1` signature. Five little-endian `uint32` fields after the signature give the original scan header length in bytes, the position of the SOF height within the header, the original height, the length of the suffix after EOI, and restart marker usage (0 or 1). The next four pairs of `(decoded JPEG length, Brunsli length)` use little-endian `uint32` values. Four Brunsli streams follow the suffix bytes. The decoder checks that headers are identical except for the height field and checks the sum of stripe heights. It restores the height in the first header, concatenates each stripe's scan bytes in order, inserts `FF D7` between them if needed, and writes the original EOI and suffix. Each stripe is subject to a 64 MiB decoder memory estimate limit.
  In 1.8.5, `NJS2` uses the same structure with six length pairs and six stripes. The decoder estimate per stripe cannot exceed one sixth of the total 256 MiB limit. Join points coincide with full-byte and MCU row boundaries. The encoder tries four stripes if the six stripes are too uneven in size. Version 1.8.6 attempts to distribute scan bytes evenly among stripes in both cases. Signatures for each stripe count remain unchanged.
- **16** — First come the starting offset and length of the original `glyf` table as two `uint32` words. Bit 31 marks the grouped layout below. Bit 30 marks independent instruction packets. Bit 29 selects context-coded opcodes and bit 28 selects three-byte contexts. Clear all four flags to obtain the offset. Next come two `uint32` values for each of the 14 channels below. The first is the original channel length. The low 30 bits of the second give the stored length. If the top two bits are `00`, raw LZMA2 with a 4 MiB dictionary is used, `10` selects zlib, and `01` selects Brotli (NOP 1.8.3). In 1.8.5, `11` indicates that successive XOR differences are reversed after Brotli decoding. The first byte is unchanged. Each subsequent byte is the XOR of the intermediate byte and the preceding original byte. The encoder may use this for the PUSH byte channel. Both fields of an empty channel are zero. Channel payloads follow the header in the same order. The sum of decoded channel lengths must equal the file length.

The TrueType channels, in order, are file bytes outside `glyf`, 10-byte glyph headers, contour end indices, instruction lengths, non-simple glyph bodies, original flag sequences, X coordinates, Y coordinates, padding, opcodes, variable PUSH counts, PUSH bytes, high bytes of PUSH words, and low bytes of PUSH words. Headers and end indices are separated into columns by byte position within the record. The `loca` table gives the original glyph boundaries. The decoder consumes the expected bytes from each channel and writes them to their original locations, including gaps.

### Parallel JPEG entropy coding

The 1.8.9 native reader recognizes `NJD1`, a method 15 frame for an 8-bit baseline JPEG with one interleaved sequential Huffman scan. The writer reads the quantized DCT coefficient symbols directly. It never converts the image to pixels. Each of six packets covers consecutive complete minimum coded unit (MCU) rows and can be decoded independently. The original JPEG predictors remain implicit in the DC differences.

All frame integers are little-endian. The JPEG header retains its own byte order.

1. The four ASCII bytes `NJD1` precede two `uint32` values giving the length of the JPEG header through the end of SOS and the length of the suffix after EOI.
2. Six triples of `uint32` follow in scan order. Each gives the number of MCU rows, the original entropy byte count including stuffing and any restart markers, and the stored packet size. All three values must be positive. Each stored packet must be shorter than its original bytes.
3. The 84-byte frame header is followed by the original JPEG header, the verbatim suffix and the six packets in order. To reconstruct the JPEG, write the JPEG header, the six reconstructed ranges, the EOI marker `FF D9` and the suffix.

The Hybrid writer can fall back to ordinary blocks for repeated file sizes in a directory batch so matching blocks can use the dictionary. If a short repeating pattern is detected in the scan, the writer compares the sizes of the DCT and ordinary JPEG block representations, including framing. These decisions do not change how a frame is decoded.

The source is 256 KiB through 8 MiB, with a header of at most 64 KiB and a suffix of at most 1,024 bytes. The scan has 2–4 components, at most 10 blocks per MCU, at least eight MCU rows and at most 1,000,000 blocks. Each packet represents at most 3 MiB of entropy data. Row totals must match SOF0 dimensions and sampling factors. Lengths must account for the complete frame and exactly the declared file size. The native decoder requires a workspace allowance of 12 MiB in addition to the output.

#### Packet models

Each packet starts with 42 probability tables in ascending context order. A table starts with a one-byte symbol count. Each entry contains the one-byte JPEG symbol and a positive `uint16` frequency. Symbols strictly increase. Nonempty tables sum to 2,048. An empty table cannot be referenced. Each symbol owns a consecutive interval of slots starting at the sum of the preceding frequencies.

Process blocks in SOS order using their respective DC and AC Huffman tables. Let `c` be the zero-based SOF0 component index and `ch` equal 0 for the first component and 1 otherwise. Brackets below evaluate to 1 for true and 0 for false. For each component track the number `a` of non-EOB AC symbols in its most recent block, initially zero at each packet.

- The DC context is `3*ch + [a>0] + [a>5]`. The DC symbol is a category `d` from 0 through 11. Begin the AC scan at position `j=1` with `w=d+[a>3]` and `u=0`.
- The AC context is `6 + 18*ch + 3*band + [w>1] + [w>3]`. The band is the number of thresholds in `1, 3, 6, 10, 21` strictly below the next zigzag position `j`.
- AC symbol 0 ends the block. Otherwise set `k=j+(symbol>>4)` and reject `k>=64`. The low nibble `b` is 1–10, or zero only for the 16-zero run `F0`. Set `w=b+[u>=3 and 2*u>=k]`, increment `u` and continue at `j=k+1`. Reaching 64 ends the block without an EOB. Store `a=u` for this component.

#### Packet decoder

Two `uint32` rANS states follow the tables. Both start at or above 65,536. The rest is a stream of `uint16` words shared by both states. Alternate states for successive symbols, starting with state zero, including DC, EOB and zero runs. Refilling a state below 65,536 consumes one word and replaces the state with `(state<<16) | word`. Reject missing words.

1. For the selected state `x`, find the symbol whose interval contains `slot=x & 2047`. With interval start `s` and frequency `f`, set `x=(x>>11)*f+slot-s` and refill if needed.
2. The next `symbol & 15` low bits of this same state are the original JPEG amplitude bits. Take them verbatim, shift the state right by that count and refill again if needed.
3. Write the canonical Huffman code from the original DHT followed by the amplitude bits, most significant bit first. Reject missing or ambiguous symbol assignments. Stuff each entropy byte `FF` with a following zero.

With a nonzero DRI, every packet starts on a restart boundary. At each internal restart, pad to a byte boundary with one bits and write the original `FF D0` through `FF D7` sequence cyclically, counting from the first MCU of the image. Continue the probability model within the packet. Without DRI, internal packet boundaries must already be byte-aligned. Pad the final scan byte with one bits when needed. At each packet end both states must equal 65,536, the packet must be exhausted and the reconstructed byte count must match. The writer falls back when these conditions cannot reproduce the input exactly.

#### Counted AC symbols in NJD2

NOP 1.8.10 adds `NJD2`. It keeps the 84-byte JPEG frame header, the six independent packets and the size limits described above. The first word of each triple now counts individual MCUs. Each count is positive, and their sum must equal the number of MCU rows times the number of MCU columns. Packet starts must align with restart intervals when DRI is nonzero. Otherwise an internal packet may end anywhere between two MCUs on a byte boundary. The reader still accepts `NJD1` with its original row counts and probability tables.

For scans without restart markers the writer tries a short local scan near each proposed cut. It then parses all six slices strictly from the first bit, checking symbol widths, run lengths, stuffing, padding, exact packet lengths and the total MCU count. If a candidate fails, it can retry with a full row scan or fall back to ordinary blocks. A reader never needs to guess packet boundaries.

**Compact probability tables**

Each packet begins with 102 tables in context order. The one-byte count of symbols is followed by that many entries. At the start of each table set `next=0`. Read one byte per entry. Its upper nibble is a gap. A value of 15 means a separate byte follows containing the full gap, at least 15. Compute `symbol=next+gap` and advance `next=symbol+1`. Reject symbols above 255 and symbols outside the alphabet of the table. Add one to the lower nibble to obtain the frequency. If the lower nibble is 15, read a little-endian `uint16` after any gap byte for the full frequency, at least 16. Nonempty tables total 2,048 slots in increasing symbol order. Empty tables must remain unused.

**Contexts and coefficient order**

As in `NJD1`, let `ch` be 0 for the first SOF0 component and 1 otherwise. Track the previous block's AC token count `a` separately for each component, starting at zero in each packet. Brackets denote a Boolean value of 0 or 1.

1. Read the DC category `d` in the range 0–11 using context `3*ch + [a>0] + [a>5]`. Emit its original DC Huffman code and amplitude.
2. Let `bin` count thresholds in `0, 2, 5, 10, 20` strictly below `a`. Use context `6 + 12*ch + 2*bin + [d>3]` to read the number of AC tokens, from 0 to 63. This count has no amplitude bits and emits no Huffman code. Save it as the new `a` for this component.
3. Set `j=1`. While tokens remain, let `band` count thresholds in `1, 3, 6, 10, 21` strictly below `j`. Let `remaining` count thresholds in `2, 4, 8, 16, 32` less than or equal to the number of tokens still to read, including this one. Read an AC symbol from context `30 + 36*ch + 6*band + remaining`. The low nibble must be 1–10, except for `F0`, which represents sixteen zeros. Emit its Huffman code and amplitude, then advance `j` by `1+(symbol>>4)`. Reject a token starting at or beyond position 64 or advancing past 64.
4. When `j<64`, emit the original end-of-block Huffman code. At `j=64`, the block is already complete. The count includes zero runs and excludes the end-of-block marker.

**Entropy states**

Read two little-endian `uint64` values, each at least `2^24` and less than `2^56`. The rest of the packet consists of little-endian `uint32` words. Alternate states on every event starting with state zero, including the AC count. For each state `x`, obtain the symbol from slot `x & 2047`. Given its interval start `s` and frequency `f`, compute `x=(x>>11)*f+(x & 2047)-s`. Extract the low `w` bits as the original amplitude and shift `x` right by `w`. Here `w` is zero for a count and `symbol & 15` for a coefficient. Only then, if `x<2^24`, consume one word and set `x=(x<<32)|word`. Reject missing words. After the last event both states must equal `2^24` and all packet bytes must have been consumed.

The original DHT codes, restart markers, byte stuffing and final padding follow the same rules as in `NJD1`. Reconstructed slices must exactly match their declared lengths. The outer archive digest covers all reconstructed bytes.

#### Predicted JPEG differences in NJD3

NOP 1.8.11 keeps the six-packet framing, MCU counts, restart rules and output checks of `NJD2`. The first four bytes are `NJD3`. No floating-point operations or pixel conversions are used.

**Probability tables**

Each packet starts with 204 tables, numbered from zero. As in `NJD2`, read a one-byte count and that many entries per table. Initialize `next=0` for each table. The top three bits of an entry are the symbol gap. If they equal 7, read a byte for the full gap and require it to be at least 7. Set `symbol=next+gap`, then `next=symbol+1`. The bottom five bits give the tag. For tags below 28, set `frequency=tag+1`. Otherwise read one more byte `b` after any gap extension, set `frequency=1+256*(tag-28)+b` and require at least 29. Nonempty tables must total 1,024 slots. Intervals follow increasing symbol order. Reject invalid symbols, overlong entries and any use of an empty table.

**State and events**

Read four little-endian 64-bit integers in the range from `2^24` through `2^56-1`. Process events using states 0, 1, 2 and 3 cyclically, beginning at 0 for each packet. The slot is `x & 1023`. Given interval start `s` and frequency `f`, set `x=(x>>10)*f+slot-s`. Take the low `w` bits as amplitude and shift right by `w`. If the result is below `2^24`, read one little-endian 32-bit word and append it to the low end of the state using `x=(x<<32)|word`. Require exact input consumption and four final states of `2^24`.

Each block contains an AC count, a predicted DC residual category and the indicated number of AC tokens. All predictor histories begin at zero for each packet and continue across restart markers within the packet. Use the component's zero-based SOF0 index `c` and let `ch=[c!=0]`. Define `B(n)` as the number of thresholds in (0, 2, 5, 10, 20) strictly below `n`.

1. Let `a` be the previous count for component `c` and `u` the count one MCU row earlier, exactly `MCU columns × blocks per MCU` blocks back in scan order. Let `m=floor((a+u+1)/2)`. For component zero use table `36+B(m)`. For other components use `42+B(floor((m+v)/2))`, where `v` is the latest count for component `c-1`. Read a count `n` from 0 through 63 with no amplitude bits and update both histories.
2. Let `p` be the last residual category for this component. Use table `18*ch+3*B(n)+[p>1]+[p>4]` to read category `w` from 0 through 13 and its `w` amplitude bits. Save `w` for the next block of this component.
3. For each AC token, let `j` be the next coefficient position starting at 1 and `r` the remaining token count including this token. Set `band` to the number of thresholds in (1, 2, 3, 4, 5, 6, 9, 12, 17, 22, 30, 42) strictly below `j`. Use table `48+78*ch+6*band+floor(log2(r))`. Only symbols with low nibble 1 through 10 and the zero-run symbol 240 are allowed. Amplitude width equals the low nibble. Advance `j` by one plus the high nibble. No token may start past position 63 or advance past 64. Infer an end-of-block code if the final position is below 64.

**Reconstruction**

Interpret amplitude `a` of width `w` as `a` when `2*a>=2^w` and as `a+1-2^w` otherwise. Width zero means zero. Let `x` be the signed coefficient at position 1, zero if absent. For the same component let `y` be the previous block's value of `x`. The original DC difference equals the signed residual minus `3*(y+x)/2` with division truncated toward zero. Save `x` as the new history. Require an absolute difference of at most 2,047. Encode its magnitude's bit length as the DC category, then append the original JPEG amplitude bits, adding `2^category-1` to a negative value. Emit the AC tokens and any inferred end-of-block code using the original Huffman tables.

#### Shared JPEG probability tables in NJD4

NOP 1.8.13 keeps the 84-byte fixed header, original JPEG header and trailer bytes, six packet boundaries, four entropy states per packet and all reconstruction checks of `NJD3`. The signature is `NJD4`. A single set of 648 tables in the `NJD3` representation follows the original header and trailer bytes and precedes the first packet. No packet includes these tables in its stored byte count. Each packet starts with the four initial states. Predictor histories still reset at each packet boundary. Decoders may read the same immutable tables in parallel.

1. Tables 0–35 code DC residual categories exactly as in `NJD3`. Counts use tables 36–59. For the count, let `t` be the count table that `NJD3` would use and `a` the previous count of this component. Use table `36+2*(t-36)+[a!=0]` and update the histories as before.
2. For each AC token, let `j` be the first unfilled zigzag position (1–63) before the run, `r=64-j` and `n` the number of remaining AC tokens including this one. Let `b` count the thresholds in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 17, 20, 24, 29, 35, 41, 49, 55) strictly below `j`. Set `g=[n>1]+[n>3]+[8*n>r]+[4*n>r]+[2*n>r]+[4*n>3*r]`.
3. Let `w` be the DC residual category for the first AC token and the preceding AC token's low nibble thereafter. Use table `60+294*ch+14*b+2*g+[w>2]`. The AC alphabet, first-coefficient DC prediction, implicit end-of-block rule and original Huffman bitstream reconstruction are unchanged.

#### Progressive JPEG AC scans in NJP1

A method 15 payload starting with `NJP1` contains one to six independently coded regions. Each replaces a first-pass AC scan from a progressive JPEG. DC scans, refinement scans, original headers, metadata, unselected scans and trailing bytes remain literal. The reader reconstructs the exact entropy bytes, including stuffed zeros. It never converts coefficients to pixels.

The signature is followed by the region count in one byte. For each region, read three little-endian `uint32` lengths, in order, for the preceding literal bytes, original scan bytes and stored packet. Copy the literal bytes and expand the packet. The first literal segment must begin with `FF D8 FF`. Copy all remaining bytes after the last packet. The full output is 256 KiB to 8 MiB. Each original scan is 64 KiB to 1 MiB and its packet plus the 12 length bytes must be strictly smaller. Require exact input and output lengths.

A packet starts with a little-endian `uint32` group count (1 to four times the original scan length), followed by one byte each for the first and last positions, with `1 <= first <= last <= 63`. These are followed by 16 one-byte counts of canonical Huffman codes of lengths 1 through 16 and the corresponding symbols in code order. Codes must leave the all-ones prefix unused. Reject duplicate symbols and low nibbles above 10. Then read the 204 tables and four entropy states of `NJD3`, followed by their refill words. Start with zero preceding tokens. Use the bucket function `B` and spectral bands of `NJD3`.

1. Each group begins with a count `n` from table `36+B(previous count)` without amplitude bits. Set `j=first` and `w=0`. Require `n <= last-first+1`.
2. For each of the `n` tokens let `r` be the remaining token count including this one. Use table `48+78*[w>2]+6*band(j)+floor(log2(r))`. Set `w` to the low nibble of this token. Emit its Huffman code and the associated `w` amplitude bits. Advance `j` by one plus its high nibble. No token may start after `last` or advance beyond `last+1`.
3. If `j <= last`, read a run category `k` from table `B(n)`, with `0 <= k <= 13`. Emit the Huffman code for `16*k` and the following `k` bits. This end-of-band run can represent multiple source blocks. The next group always uses `n` as its previous count.

Require every emitted symbol to have a code. At packet end require all four final states to be `2^24` and the packet to be exhausted. Pad the last partial byte with one bits. Insert a zero after every emitted `FF`, including a padded final byte. Check the reconstructed scan length before accepting the region.

### Grouped TrueType channels

A set bit 31 in the method 16 offset requires reader 1.8.8 and an original file of at least 1 MiB. The transforms below run before channel compression. Reverse them after decompression and any XOR reconstruction. Channels are numbered from zero. Each retains its length.

- Treat channel 0 as four-byte rows, channel 2 as single bytes after the usual separation of contour indices, and channel 3 as two-byte rows. Channel 3 must have even length. For each column of complete rows, store differences from the previous row modulo 256 with an initial previous byte of zero. Concatenate columns from left to right. Append any incomplete final row unchanged.
- In each coordinate channel (6 for X and 7 for Y), write every short magnitude and the low byte of each two-byte coordinate in point order, then the high bytes of the two-byte coordinates in reverse point order. The original flags in channel 5 supply the widths. Bit 3 adds the following byte to the run length of one. If the short bit (1 for X, 2 for Y) is set, take one byte from the front. Otherwise a set same-coordinate bit (4 for X, 5 for Y) consumes no bytes. For a two-byte coordinate, take the high byte from the back and the low byte from the front. Reject truncated runs and require both cursors to meet exactly.

#### Independent TrueType instruction packets

With bits 30 and 31 set and bit 29 clear in the method 16 glyph offset, the 1.8.10 reader splits zero-based channels 9 (opcodes) and 11 (PUSH bytes) into six independent Brotli streams each. Bit 30 is invalid without bit 31. Each of these two channels must have at least 2 MiB of uncompressed data. Channel 9 uses method bits `01`. Channel 11 permits `01` or `11`.

The channel's stored length includes five little-endian `uint32` lengths followed by six payloads. The sixth length is the remaining byte count after the header and the first five payloads. Every length must be positive and within the channel. For uncompressed channel length `n`, piece `i` covers the half-open range from `floor(n*i/6)` to `floor(n*(i+1)/6)`, for `i=0..5`. Decode each stream to exactly that size. For method `11`, reverse the XOR predictor independently within each piece, retaining its first byte unchanged. Join pieces in channel order before reconstructing glyphs. All other channels keep their existing layout.

#### Context-coded TrueType opcodes

In 1.8.11, bit 29 in the glyph offset selects four-state rANS for the six packets of channel 9. It requires bits 30 and 31 and channel 9 method bits `00`. Channel 11 keeps the six Brotli streams described above. With bit 28 clear, remove bits 29 through 31 to obtain the offset. The packet lengths and their raw boundaries are unchanged.

Each opcode packet has its own models and state. All multibyte integers below are little-endian. A `uint16` count `n` from 0 through 256 is followed by `n` distinct two-byte contexts in chronological order within each pair (older opcode first). The model for listed pair `i` has number `256+i` with zero-based indexing. For any other pair use the newer opcode as the model number.

Read `256+n` models in order. Each starts with a `uint16` symbol count from 0 through 256, then that many pairs of a byte symbol and a positive `uint16` frequency. Symbols increase strictly. Frequencies in a nonempty model must sum to 1024. Its symbol intervals are consecutive, in symbol order, starting at zero. Reject any attempt to use an empty model.

Read four `uint32` initial states of at least 65536. Split the output packet into four consecutive slices of equal length, assigning one additional byte to each of the first `length mod 4` slices. Each slice has an independent two-byte history initialized to zeros. For output event `i`, select slice and state `j = i mod 4`. In that slice's model, find the interval containing `slot = x & 1023` for state `x`. Append its symbol to slice `j` and update that slice's history. For interval start `s` and frequency `f`, set `x = (x >> 10) * f + slot - s`. If `x < 65536`, consume the next `uint16` from the shared input and set `x = (x << 16) | word`. After exactly the declared raw length in events, require all four states to equal 65536 and the input to be exhausted. Concatenate slices in order, then concatenate packets in order.

### Three-byte TrueType contexts

Version 1.8.12 adds bit 28 in the method 16 glyph offset. It requires bits 29, 30 and 31. Clear all four flags to recover the offset. With bit 28 set, channel 9 retains the six rANS packets and method bits `00` defined above. Each slice now starts with three zero bytes of history. Given the three most recent bytes `a, b, c` from oldest to newest, use the two-byte key `((b + 197*a) mod 256, c)` to look up an extra model. Histories with the same key share a model. Use model `c` when the key is absent. Append the decoded byte to the original three-byte history, dropping its oldest byte. All frequency, state and packet validation rules remain in effect.

When bit 28 is set, method bits `00` on a nonempty channel 12 (the high bytes of PUSH words) indicate one rANS packet with the same three-byte model. This representation requires at least 256 KiB of raw channel data. The whole stored channel forms one packet without a length prefix or a six-part header. Other channel 12 method codes keep their existing meanings. A zero-length channel still has two zero fields. Channel 11 keeps its existing six independent Brotli streams.

The 1.8.12 reader accepts the earlier two-byte contexts when bit 29 is set and bit 28 is clear. Files using bit 28 need a 1.8.12 reader with the relevant codecs. Use `--compatible` when sharing unencrypted archives with earlier readers.

## Small-file group

The `S` byte is followed by the header and payload below. Groups cannot be nested. Root and directory records cannot enter this group.

| Field | Representation | Condition |
|---|---|---|
| Group method | `uint8` | 0, 1, 3, 5, 7, or 10 |
| File count | `uint16` | 2–4096 |
| Decoded row data length | `uint32` | At most 1,048,576 bytes |
| Payload length | `uint32` | Positive and no greater than the decoded row data length |
| Payload | Byte sequence | The payload length above |

In row order, each file's name length (`uint8`), content length (`uint16`), UTF-8 name, and content are written. Names are 1–255 bytes and contents are 0–4096 bytes. The decoded row data length is the sum of all name and content lengths plus three bytes per file.

In column order, all length pairs are written first in row order. Rows are then separated by the sum of their name and content lengths. Rows with the same total retain their original order. Data for different lengths is written in the order in which each length first appeared. For each length, the name and content in each row are placed together. First the first byte of every row is written, then the second byte, and so on through all remaining columns. The length table is sufficient to place each decoded file in its original order.

| Group method | Payload |
|---|---|
| 0 | Original bytes in row order |
| 1 or 3 | zlib or XZ, respectively, in row order |
| 5 or 7 | zlib or XZ, respectively, in column order |
| 10 | bzip2 applied to byte differences in column order |

Method 10 subtracts the preceding byte from each byte of the entire column representation, including the length table, and stores the result modulo 256. Zero is subtracted from the first byte. The decoder takes the cumulative sum of the bzip2 output modulo 256. The compressed payload consists of a single stream. Missing, extra, or overlength data is rejected.

The decoder includes each file in the digest as an ordinary `F` record. The `S` header, its payload, and the short length fields do not enter the digest. Normal name validation, ordering, and output limits also apply at group boundaries. The group neither reads nor changes block history. The value 12 in statistics denotes files in groups. It is not used as a block method number.

The encoder tries a group when at least 16 suitable files are in the same directory. It first compares the group size with the minimum size of the individual records. If the result is inconclusive, it may encode the files separately using the current block history. It does not use a group that is as large as or larger than the individual records. Since later files' history references can change, this decision compares only the size of the group in question.

## Block record

Each record contains a `uint8` method, a `uint32` payload length, and a payload of that length. The payload cannot exceed the block's original length. The decoder verifies that each record produces exactly the number of bytes derived from the file length.

| Method | Payload |
|---:|---|
| 0 | Original bytes |
| 1 | One DEFLATE stream in a zlib frame |
| 2 | One bzip2 stream |
| 3 | One XZ stream; the encoder uses LZMA2 |
| 4 | Numeric representation below |
| 5 | Method 4 payload in a zlib frame |
| 6 | Nonempty pattern. Repeated to the original length, with the final copy truncated if needed. |
| 7 | Table representation below in a zlib frame |
| 8 | First differences separated into byte planes inside bzip2 |
| 9 | Binary records grouped by type and length inside bzip2 (NOP 1.1) |
| 10 | Independent block storing embedded Base64 fields as binary data (NOP 1.3) |
| 11 | Text block separating decimal digits and hexadecimal fields (NOP 1.5) |
| 13 | File-wide XOR rules (1.7) or NPQ1 numeric records (1.8.7) |
| 14 | Independent LZMA2 file, transformed Brotli stream, or parallel resource tables and binary slices (NOP 1.8.7), including paired Mach-O packets (1.8.12) and ICU layout 3 (1.8.13) |
| 15 | JPEG repacked with Brunsli (NOP 1.8), `NJD1` (1.8.9), `NJD2` (1.8.10) `NJD3` (1.8.11), `NJD4` or `NJP1` (1.8.13) |
| 16 | TrueType channels (NOP 1.8), optionally grouped (1.8.8) with split instruction streams (1.8.10) or context-coded opcodes (1.8.11) and three-byte contexts (1.8.12) |
| 17 | JPEG byte stuffing with an exception table (NOP 1.8.8) |
| 252 | Conversion between binary data and Base64 text with new bytes (NOP 1.2) |
| 253 | Shared segments from previous blocks and new bytes (NOP 1.2) |
| 254 | Difference record against a previous block |
| 255 | `uint8` slot number of a previous block of the same length |

The 32-slot history is empty at the start of the archive. Each ordinary decoded block except method 255 occupies the next slot. Whole-file frames (13–16) and solid groups leave the history unchanged. The first slot is 0, and the slot after 31 is 0 again. Method 255 does not advance the window.

The first two bytes of a difference record are the base slot and schema ID. In schema 0, the remaining payload is a zlib stream of the full-length difference to be XORed with the base block. In schema 1, triples of `gap, length, new_bytes` are read until the payload ends. The gap is measured from the end of the preceding change; the initial end is zero. The gap and positive length are unsigned LEB128 values of at most three bytes each. Unchanged bytes come from the base block.

## JPEG byte stuffing

Method 17 is an ordinary block of at most 1 MiB. It restores exact bytes without interpreting pixels, quantization tables or coefficients. Each block starts independently. No state crosses a block boundary.

1. Within the original block, replace each pair `FF 00` with `FF`. For every other `FF`, including a final unpaired one, record its zero-based position in this compacted sequence.
2. Write the four ASCII bytes `NJE1`, the compacted length `m` as a `uint32`, the exception count as a `uint16`, and each exception offset as a `uint32`. At most 1,024 offsets are allowed. They must increase strictly, point to `FF` inside the compacted sequence, and cannot point to an `FF` followed there by zero.
3. The remaining payload contains either the `m` compacted bytes or a single shorter zlib stream that expands to exactly `m` bytes without trailing data. Reject an empty body or a body longer than `m`. For original length `n`, require `ceil(n / 2) ≤ m < n` and a total payload shorter than `n`.
4. Copy the compacted sequence, inserting a zero after every `FF` except at the recorded offsets. Consume all exceptions and require exactly `n` output bytes. Include those restored bytes in the ordinary block history and archive digest.

## Text fields for method 11

The first four bytes give the skeleton length as a little-endian unsigned number. The rest is a single raw LZMA2 stream with a 1 MiB dictionary. The decoded stream consists of the skeleton, digit groups, and binary digests. For original size n, this stream can be at most `n + floor(n/4)` bytes. Lengths, end of stream, and the ASCII 0–9 range of digits are checked.

In the skeleton, markers 0, 1, and 2 represent lowercase hexadecimal text of 64, 32, and 40 characters, respectively. The binary data follows the order of these markers in the skeleton. Markers 14–30 represent decimal fields whose width is the marker value minus 10. Groups are in increasing width order. Each group contains all first digits, then all second digits, and so on. Leading zeros are preserved. Other skeleton bytes are copied unchanged.

## Encrypted outer frame v2

The header consists of five bytes `4e 4f 50 1a 02` and 32 randomly generated salt bytes. The NFC-normalized password is encoded as UTF-8. The [scrypt](https://www.rfc-editor.org/rfc/rfc7914) parameters are fixed at `N=131072, r=8, p=1, dkLen=32`. The scrypt salt input is all 37 bytes of the header.

Inside is a complete v1 archive, including file names and the final SHA-256. Plaintext is divided into 1 MiB pieces. The final piece is 1–1048576 bytes. Each record contains ciphertext and a 16-byte authentication tag. The record count and final record length are calculated from the physical size.

- The zero-based record number is 11 bytes in **big-endian** order. A byte containing 1 for the final record or 0 for all others is appended to obtain a 12-byte nonce.
- Each record's key is the HMAC-SHA256 of `ASCII("NOP2 frame") || nonce`, using the scrypt output as the key.
- [AES-256-GCM](https://www.pycryptodome.org/src/cipher/modern) uses this key and nonce for each record. The full header is the additional authenticated data (AAD). Records that cannot be authenticated are rejected. Combining the final-record marker with the counter draws on the [age stream design](https://age-encryption.org/v1). NOP is a separate format.
- The outer file name, size, use of encryption, and any repair file are visible. Repair data is generated from the encrypted archive. Directory and version-delta operations do not apply to encrypted archives.

## Embedded data for method 10

The payload consists of `uint8 inner_method`, `uint32 body_length`, and the encoded body. The inner method can only be 0, 1, or 3. The decoded body must have exactly the declared length and must not exceed the original block size. No previous blocks are referenced.

The body starts with a `uint16 field_count` from 1 to 256. Each field contains, in order, `uint32 gap`, `uint32 n`, `gap` bytes of plain data, and `n` bytes of binary data. `n` is at least 96. The decoder copies the plain data, then writes the binary data as Base64 using the standard alphabet in RFC 4648 section 4 and `=` padding, without line breaks. After the last field, remaining bytes are copied unchanged. No intermediate step may exceed the input or output bounds. The result must equal the original block length exactly.

## Command stream for method 252

The header contains a `uint8` representation and a `uint16` command count from 1 to 256. Each command contains a `uint8` tag followed by three `uint32` values: gap, source offset, and positive binary byte count `n`. New bytes follow the commands. Representation 0 stores them raw; 1 stores them in a single zlib stream.

For each command, the decoder first writes the specified gap of new bytes. If the tag is 0–31, it converts `n` bytes starting at the offset in that slot to standard padded Base64. If the tag is 32–63, it decodes `4 × ceil(n/3)` bytes as Base64 from the same offset in slot tag minus 32. In the second case, the result must be exactly `n` bytes and re-encoding must reproduce the source text exactly. After the last command, the remaining new bytes are written. Slot ranges and total output size are checked.

## Command stream for method 253

The first byte selects the representation. `0` takes the remaining bytes directly as the command stream. `1` decodes the remaining bytes as one zlib stream. `2` contains a `uint8` dictionary slot after the first byte and a single zlib stream using the prepared dictionary. The `FDICT` flag is required. zlib checks the dictionary ID. In all representations, the decoded command stream cannot exceed the original block size. Extra bytes after the zlib stream are rejected.

The dictionary for representation 2 is derived from the specified occupied history slot. If the slot length is `L ≤ 32768`, all bytes are used. For larger slots, 1,024 bytes starting at `floor(i × (L − 1024) / 31)` are concatenated for `i = 0..31` in order. The dictionary is derived from the archive.

| One-byte tag | Following fields | Bytes produced |
|---|---|---|
| 0–31 | Start, length | Range in the occupied slot identified by the tag |
| 32 | Length, specified number of new bytes | The new bytes themselves |

Start is a zero-based absolute position. Start and positive length are unsigned LEB128 values of at most three bytes each. Commands are applied in order until the end of the stream. At most 1,025 commands and at least one copy from a slot are required. Each range must remain within its source, and the total produced must equal the original block size. Data may be taken from multiple slots, blocks of different lengths, and different positions in the same slot. Output enters history only after all commands are complete.

## Binary records with type and length headers

Method 9 is for streams in which each record starts with a two-byte type and a two-byte data length. After decoding the single bzip2 stream, the fields appear in this order.

| Field | Encoding |
|---|---|
| Header | `uint16` group count (1–256), followed by three `uint32` values for record count, prefix length, and suffix length |
| Dictionary | Original 4-byte type and length header per group |
| Edge data | Original prefix, followed by original suffix |
| Record order | One byte per record, the zero-based group number in the dictionary |
| Record bodies | Record bodies for each group in dictionary order. Bodies 1–256 bytes wide are written with bytes at the same position adjacent. Wider bodies remain in record order. A zero-length group has no body data. |

The decoder calculates the record count per group from the record order, restores each group's byte positions, then combines the four header bytes and corresponding body in record order. The prefix and suffix return to their original positions. The decoded block length must be `prefix + suffix + 4 × record_count + all_record_bodies`.

## Numeric representation

The first two bytes specify the word width (`1, 2, 4, 8` bytes) and channel count (`1, 2, 3, 4, 8`). Complete words in the original block are assigned to channels in increasing round-robin order. In the payload, each channel's stream is written as one piece in channel order. Original bytes at the end of the block that do not form a complete word are copied to the end.

| Channel tag | Contents |
|---:|---|
| 0 | Constant value |
| 1 | Initial value and constant first difference |
| 2 | Initial value, initial first difference, and constant second difference |
| 3 | Initial value and packed first differences |
| 4 | Initial value, initial first difference, and packed second differences |

Initial values and model coefficients use the selected word width. Reconstruction uses addition modulo `2^(8 × width)`. For tag 2, the initial increment is the first difference. This increment changes by the constant second difference at each subsequent step.

Packed differences are interpreted as signed two's-complement values and divided into groups of at most 64 differences. Each group first writes the minimum difference using ZigZag and unsigned LEB128. The next byte is the bit width. Each difference's deviation from the minimum occupies that many bits. The first deviation starts at the least significant bits, and the final high padding bits are zero. If the bit width is zero, all differences equal the minimum in the group.

In method 8, the bzip2 stream decodes to a representation exactly two bytes longer than the original block. The first two bytes are the word width and channel count from method 4. Each channel then contains its initial value and ZigZag-encoded signed modular first differences. For each channel, the least significant bytes of the differences are written first, followed by the next byte planes. Each plane contains one fewer byte than the number of words in the channel. Once the channels are complete, the incomplete word bytes at the end of the original block are appended directly.

## Table representation

After zlib decoding, the header contains, in order, the delimiter (`uint8`), column count (`uint8`), row count, prefix length, and suffix length (three `uint32` values). The prefix and suffix bytes follow the header. The delimiter is tab, comma, vertical bar, semicolon, or space. The body contains 2–32 columns, at least 8 rows, and at most 65,536 cells.

Each column consists of a `uint8` tag, `uint32` length, and payload. For tag 0, cells are original bytes joined by LF. For tags 1 and 2, the payload contains the word width (`uint8`), column base (signed `int64`), and a single numeric channel. A cell is the standard decimal ASCII representation of the decoded unsigned value plus the column base. Tag 2 also appends CR to each cell. Cells in each row are joined by the delimiter, and rows are joined by LF. The prefix and suffix are placed unchanged on either side of this middle section.

## Optional .nopi random-access index

The index signature `4e 4f 50 49 1a 01` and archive length (`uint64`) are written first. The tree and file metadata then follow unchanged, starting with the NOP signature. Each block header and payload is replaced by 41 bytes. The fields are, in order, the method (`uint8`), compressed payload length (`uint32`), bit mask of history slots read while decoding this block (`uint32`), and 32-byte SHA-256 digest of the compressed payload. The least significant bit is slot 0. The SHA-256 digest of each file's decoded contents follows its blocks. The final 64 bytes are the archive's final digest and the SHA-256 digest of all index bytes written so far.

For methods 13–16, the index contains a single 41-byte record. The history mask is zero, and the record represents the entire file size. The content digest is calculated over all decoded bytes.

For groups, `S`, the original 11-byte group header, and the SHA-256 digest of the payload are written. For each file, the name length (`uint8`), UTF-8 name bytes, and content length (`uint16`) follow in order. The group has no history dependencies. No separate content digest is written for these files. Indexed extraction checks the selected group's header and payload digest, then the decoded member's name and size.

The decoder derives block positions from the tree and lengths. It scans backward from the selected file, marking the block that most recently wrote each required slot and that block's dependencies. Required blocks are decoded in their original slot order. The index should be generated locally after full verification. Selective reading does not verify the current state of skipped payloads.

## Phone backup

This is a normal NOP archive with a directory root. The first file is `manifest.tsv`; the others are unique objects named `u-<sha256>`. The first line of the UTF-8 manifest is `NOP-MEDIA<TAB>1`. Subsequent lines are `D<TAB>path` for directories and `F<TAB>path<TAB>size<TAB>sha256` for files. Line endings are LF, the path separator is `/`, size is decimal, and the digest is 64 lowercase hexadecimal digits. A parent directory is listed before its children.

The manifest is limited to 64 MiB. Each name must be unique, and each object's file size and decoded SHA-256 digest must agree with the manifest. Extraction limits apply to the total size and entry count, including copies. `media restore` restores the original names. The general `x` command extracts the manifest and objects as stored.

### Manifest sharing JPEG versions

In version 2, the first line is `NOP-MEDIA<TAB>2`. The `D` and `F` lines are unchanged. At the end, each group has a line of the form `J<TAB>digest:length<TAB>digest:length…`. Each field identifies an `F` digest and the number of bytes in the prefix stored from that file. The length is a positive decimal integer with no leading zeros. A group contains 2–256 distinct digests in strictly increasing order. A digest can appear in at most one group. Multiple paths to the same file may reference the same digest.

In place of the members' `u-` objects, a file named `p-<first digest in group>` is written. It contains the prefixes in line order, followed by the common suffix. Each member's file length minus its prefix length must be the same and at least 8192 bytes. The prefixes may total at most 1 MiB, and the group object may be at most 16 MiB. Each file is reconstructed from its own prefix and the common suffix and verified against its `F` digest. Files outside a group are stored as in version 1. When no group is found, the encoder writes version 1.

The encoder follows JPEG markers. The first start of scan (SOS) and all bytes through end of file enter the common part. Earlier headers, color tables, and orientation information are preserved in their original form. Image decoding and re-encoding are unnecessary. The content digest covers the manifest and the tree of stored objects, so NOP digests for the same sources in two different manifest formats may differ.

## Cross-version update (.nopd v1)

Base and target archive sizes and digests are calculated over the entire compressed `.nop` files. An archive produced from the same content with different settings may not be usable as the base.

| Order | Format |
|---|---|
| Header | `4e 4f 50 44 1a 01`, `uint64 base_size`, 32-byte base SHA-256, `uint64 target_size` |
| Commands | `uint8 type`, `uint32 n`, followed by the field specified below |
| Target digest | 32-byte target SHA-256 |
| Update digest | 32-byte SHA-256 of all preceding `.nopd` bytes, followed by end of file |

For type 0, the following `n` bytes are appended directly to the target. For type 1, a `uint64 offset` is read and `n` bytes are copied from that absolute offset in the base. No other types are accepted. `1 ≤ n ≤ 1 MiB` is required. Copies require at least 64 bytes and the range must remain within the base. Of two consecutive type 0 commands, the first must be 1 MiB long. Commands end when the target size is reached and cannot exceed it. `apply` also verifies the base and resulting archive with the NOP reader.

## Repair data (.nopr v1)

The header contains `4e 4f 50 52 1a 01`, `uint64 N`, and a 32-byte SHA-256 covering the entire original `.nop` file. `N` is the physical length of the intact archive. Column count `C`, piece size `K`, and piece count `Q` are derived as follows.

```text
C = max(2, ceil(N / 2097152))
K = ceil(N / (32 × C))
if N < 65536: K = max(K, min(ceil(N / 4), floor(sqrt(16 × N))))
Q = ceil(N / K)
```

Zero-based piece `i` starts at `i × K` and belongs to column `i mod C`. Pieces are `K` bytes long, except that the last may be shorter. Columns are divided from left to right into groups of at most 128 columns. **For each group**, the 32-byte SHA-256 digests of its pieces are written first in increasing `i` order, followed by the `K`-byte XOR values in column order. The short final piece is padded on the right with zeros for the XOR calculation only. A 32-byte SHA-256 digest of all preceding `.nopr` bytes is written at the end. The file length is exactly `78 + 32 × Q + C × K` bytes.

An intact `.nopr` can recover one damaged or missing piece per column. For a single contiguous corruption, capacity regardless of position is `(C − 1) × K + 1` bytes. For truncation at the end only, capacity is `N − (Q − C) × K` bytes. Two damaged pieces in the same column, inserted bytes, or shifted bytes are outside this guarantee. `repair` publishes the new file after verifying the output size, physical digest, and NOP contents.

Both auxiliary-file readers bound the physical archive size to the range `39 … 46 + 270 × E + B + 5 × floor(B / 1048576)` for decoded-byte limit `B` and entry limit `E`. Digests help detect errors. To verify the source's identity, `--expect-sha256` can be used with a NOP content digest obtained through a separate trusted channel.

<!-- SPDX-License-Identifier: GPL-3.0-only -->
