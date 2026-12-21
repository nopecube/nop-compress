# SPDX-License-Identifier: GPL-3.0-only
"""Recognize supported archive formats before loading their codecs."""
WRITE = ("nop", "zip", "jar", "rar", "7z", "tar", "tar.gz", "tar.bz2", "tar.xz")
SUFFIXES = {f".{n}": n for n in (*WRITE, "tar.zst")}
SUFFIXES.update({".tgz": "tar.gz", ".tbz2": "tar.bz2", ".txz": "tar.xz", ".tzst": "tar.zst"})


def extension(path):
    return next((s for s in SUFFIXES if str(path).lower().endswith(s)), "")


def extraction_name(name, fmt=None):
    """Choose a sibling output name without trimming unrelated filename bytes."""
    suffix = extension(name)
    if suffix and (fmt != "nop" or suffix == ".nop") and len(name) > len(suffix):
        return name[:-len(suffix)]
    return name + ".out"


def identify(path):
    suffix = extension(path)
    if suffix == ".nop":
        return "nop"
    from nop_archive import _open_archive
    with _open_archive(path) as stream:
        head = stream.read(512)
    for sig, fmt in ((b"NOP\x1a", "nop"), (b"PK\x03\x04", "zip"), (b"PK\x05\x06", "zip"),
                     (b"Rar!\x1a\x07", "rar"), (b"7z\xbc\xaf\x27\x1c", "7z"),
                     (b"\x1f\x8b", "tar.gz"), (b"BZh", "tar.bz2"), (b"\xfd7zXZ\0", "tar.xz"),
                     (b"\x28\xb5\x2f\xfd", "tar.zst")):
        if head.startswith(sig):
            return "jar" if fmt == "zip" and suffix == ".jar" else fmt
    if head[257:262] == b"ustar":
        return "tar"
    return SUFFIXES.get(suffix, "nop")
