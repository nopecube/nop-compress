# SPDX-License-Identifier: GPL-3.0-only
"""Opt-in OS trash. No code path falls back to permanent deletion.

The caller must verify the archive and recheck the source snapshot before
calling trash. A preflight is advisory and never moves the source.
"""

from contextlib import ExitStack
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


def _checked(path):
    path = Path(path).absolute()
    if (".." in path.parts or path == path.parent or
            Path.home().is_relative_to(path) or Path.cwd().is_relative_to(path)):
        raise ValueError(f"Protected source: {path}")
    if sys.platform == "win32":
        if not re.fullmatch("[A-Za-z]:", path.drive) or any(
                ":" in part or part.endswith((" ", ".")) for part in path.parts[1:]):
            raise ValueError(f"Unsupported Windows path: {path}")
    for item in (*reversed(path.parents), path):
        name = item.name.casefold()
        if name in ("$recycle.bin", ".trash", ".trashes", "trash") or name.startswith(".trash-"):
            raise ValueError(f"Already in a trash location: {item}")
        info = item.lstat()
        if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))):
            raise ValueError(f"Not an ordinary local path: {item}")
    if path.is_mount() or path.resolve(strict=True) != path:
        raise ValueError(f"Mount point or indirect path: {path}")
    return path


def _windows(path, move):
    import ctypes as c
    from uuid import UUID

    kernel = c.WinDLL("kernel32")
    directory = c.create_unicode_buffer(32768)
    length = kernel.GetSystemDirectoryW(directory, len(directory))
    if (not 0 < length < len(directory) or
            path.drive.casefold() != Path(directory.value).drive.casefold() or
            kernel.GetDriveTypeW(path.anchor) != 3):
        raise OSError("Recycling requires the fixed Windows system drive.")

    # ITransferSource::RecycleItem returns the new IShellItem. It has no
    # delete request or "recycle if possible" flag to fall back from.
    ptr = c.c_void_p
    shell = c.WinDLL("shell32")
    ole = c.WinDLL("ole32")
    iid_item = UUID("43826d1e-e718-42ee-bc55-a1e261c37bfe").bytes_le
    iid_transfer = UUID("00adb003-bde9-45c6-8e29-d09f9353e108").bytes_le
    bhid_transfer = UUID("d5e346a1-f753-4932-b403-4574800e2498").bytes_le

    def method(obj, slot, *types):
        table = c.cast(obj, c.POINTER(c.POINTER(ptr))).contents
        return c.WINFUNCTYPE(c.c_long, ptr, *types)(table[slot])

    def check(hr):
        if hr < 0:
            raise OSError(f"Windows Recycle Bin HRESULT 0x{hr & 0xffffffff:08X}")

    with ExitStack() as stack:
        def receive(function, *args):
            result = ptr()
            check(function(*args, c.byref(result)))
            if not result.value:
                raise OSError("Windows did not return a Recycle Bin item.")
            stack.callback(method(result, 2), result)  # IUnknown::Release
            return result

        def item(name):
            return receive(shell.SHCreateItemFromParsingName, str(name), None, iid_item)

        check(ole.CoInitializeEx(None, 2))  # COINIT_APARTMENTTHREADED
        stack.callback(ole.CoUninitialize)
        source = item(path)
        parent = item(path.parent)
        bin_item = item("::{645ff040-5081-101b-9f08-00aa002f954e}")
        transfer = receive(method(parent, 3, ptr, ptr, ptr, ptr), parent,
                           None, bhid_transfer, iid_transfer)  # BindToHandler
        if move:
            receive(method(transfer, 8, ptr, ptr, c.c_uint, ptr),
                    transfer, source, bin_item, 0)


def _run(*args):
    # Avoid loading the frozen engine's libraries into OS utilities.
    env = dict(os.environ, LC_ALL="C")
    if getattr(sys, "frozen", False):
        env.pop("LD_LIBRARY_PATH", None)
        env.pop("DYLD_LIBRARY_PATH", None)
    result = subprocess.run(args, env=env, stdin=subprocess.DEVNULL, capture_output=True)
    if result.returncode:
        raise OSError(result.stderr.decode("utf-8", "replace").strip() or "Trash unavailable")
    return result.stdout


_MAC = """
ObjC.import('Foundation')
function run(args) {
    const url = $.NSURL.fileURLWithPath(args[1]);
    const fm = $.NSFileManager.defaultManager;
    const keys = [$.NSURLVolumeIsLocalKey, $.NSURLVolumeIsInternalKey,
                  $.NSURLVolumeIsRemovableKey, $.NSURLVolumeIsEjectableKey];
    const values = url.resourceValuesForKeysError($(keys), null);
    keys.forEach(function(key, i) {
        const value = ObjC.unwrap(values.objectForKey(key));
        if (value == null || Number(value) !== (i < 2 ? 1 : 0))
            throw Error('An internal local volume is required');
    });
    if (args[0] === 'move') {
        const error = Ref();
        if (!fm.trashItemAtURLResultingItemURLError(url, null, error))
            throw Error(ObjC.unwrap(error[0].localizedDescription));
    }
}
"""


def _linux_volume(path):
    # Only persistent filesystems backed by an identifiable, fixed local
    # disk. Reject bind mounts below a directory even on the same device.
    device = path.stat().st_dev
    disk_id = f"{os.major(device)}:{os.minor(device)}"
    fs = None
    mount = None
    with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as table:
        for line in table:
            fields, tail = line.split(" - ", 1)
            parts = fields.split()
            target = Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), parts[4]))
            if target.is_relative_to(path):
                raise ValueError(f"Source contains a mount point: {target}")
            if parts[2] == disk_id and path.is_relative_to(target):
                if mount is None or target.is_relative_to(mount):
                    mount, fs = target, tail.split()[0]
    if fs not in ("ext2", "ext3", "ext4", "xfs", "f2fs"):
        raise OSError("Unsupported trash filesystem.")
    disk = (Path("/sys/dev/block") / disk_id).resolve(strict=True)
    if (disk / "partition").exists():
        disk = disk.parent
    if (any(p.startswith(("usb", "virtual", "session")) for p in disk.parts)
            or (disk / "removable").read_text().strip() != "0"):
        raise OSError("Trash requires a fixed local disk.")


def _dispatch(path, move):
    path = _checked(path)
    if sys.platform == "win32":
        _windows(path, move)
    elif sys.platform == "darwin":
        _run("/usr/bin/osascript", "-l", "JavaScript", "-e", _MAC,
             "move" if move else "check", str(path))
    elif sys.platform == "linux":
        _linux_volume(path)
        info = _run("/usr/bin/gio", "info", "-a", "access::can-trash", str(path))
        if b"access::can-trash: TRUE" not in [line.strip() for line in info.splitlines()]:
            raise OSError("GIO reports no available trash location.")
        if move:
            _run("/usr/bin/gio", "trash", str(path))
    else:
        raise OSError("OS trash unavailable.")
    if move and os.path.lexists(path):
        raise OSError(f"Trash move not confirmed: {path}")


def preflight(paths):
    for path in paths:
        _dispatch(path, False)


def trash(path):
    _dispatch(path, True)
