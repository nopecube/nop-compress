# SPDX-License-Identifier: GPL-3.0-only
"""NOP v1 command line."""

import argparse
import io
import os
from functools import partial
import shutil
import sys
import tempfile
from pathlib import Path
from time import perf_counter

import nop_format_ids as format_ids
from nop_archive import DEFAULT_MAX_BYTES, DEFAULT_MAX_ENTRIES, pack, unpack, verify
from nop_language import LANGUAGES, explicit_language, error_message, text
from nop_version import VERSION


def _password(from_pipe, *, confirm=False):
    from nop_crypto import normalized

    if sys.stdin is None or sys.stdin.isatty() == from_pipe:
        raise ValueError(text("hidden_input"))
    if from_pipe:
        # Up to 4096 unnormalized code points (4 bytes each), plus CRLF.
        # Never echo the offending input on malformed or oversized lines.
        source = sys.stdin.buffer
        data = source.readline(16387)
        if data.endswith(b"\n"):
            data = data[:-1].removesuffix(b"\r")
        if len(data) > 16384 or b"\r" in data or source.read(1):
            raise ValueError(text("password_stdin"))
        try:
            password = data.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError(text("password_stdin")) from None
    else:
        import getpass
        import warnings

        # getpass otherwise falls back to reading with echo enabled.
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                password = getpass.getpass(text("password") + "  ")
                if confirm and password != getpass.getpass(text("confirm_password") + "  "):
                    raise ValueError(text("mismatch"))
            except (getpass.GetPassWarning, EOFError):
                raise ValueError(text("hidden_input")) from None
    try:
        normalized(password)
    except ValueError:
        raise ValueError(text("short_password")) from None
    return password


def _read(args, operation, *paths, **kwargs):
    from nop_crypto import PasswordRequired

    if not args.password_stdin:
        try:
            return operation(*paths, **kwargs)
        except PasswordRequired:
            pass
    return operation(*paths, password=_password(args.password_stdin), **kwargs)


def _sidecar(path, suffix=".nopi"):
    if path.suffix.lower() == ".nop":
        return path.with_suffix(suffix)
    return path.with_name(path.name + suffix)


def _size(n):
    return f"{n:,} {text('bytes')}"


def _digest(value):
    print(f"NOP {text('content')} SHA-256  {value}")


class _Progress:
    """One line on a terminal, individual records on a forced pipe."""

    def __init__(self, stream):
        self.stream = stream
        self.tty = stream.isatty()
        self.width = 0
        # Compression workers need not inherit the current language context.
        self.stages = {s: text("stage_" + s) for s in
                       ("prepare", "compress", "verify", "recovery", "trash", "finish")}
        self.stages["done"] = text("done")
        self.remaining = text("eta")
        self.savings = text("savings")

    def _write(self, value):
        if self.stream is not None:
            try:
                self.stream.write(value)
                self.stream.flush()
            except (OSError, ValueError):
                self.stream = None  # Losing a progress stream must not abort the archive.

    def __call__(self, event):
        stage = event["stage"]
        fields = [self.stages[stage]]
        if event["percent"] is not None:
            fields.append(f"{event['percent']}%")
        if event["eta"] is not None and stage != "done":
            minutes, seconds = divmod(event["eta"], 60)
            hours, minutes = divmod(minutes, 60)
            fields.append(f"{self.remaining} ~{hours:02d}:{minutes:02d}:{seconds:02d}")
        if event["savings"] is not None:
            estimate = "~" if stage == "compress" else ""
            value = f"{event['savings']:.1f}%"
            if value == "100.0%":
                value = ">99.9%"
            fields.append(f"{self.savings} {estimate}{value}")
        line = "  ".join(fields)
        if self.tty:
            from unicodedata import east_asian_width

            width = sum(2 if east_asian_width(c) in ("F", "W") else 1 for c in line)
            self._write("\r" + line + " " * max(0, self.width - width))
            self.width = width
        else:
            self._write(line + "\n")

    def close(self):
        if self.width:
            self._write("\n")
            self.width = 0


def _recovery(args):
    from nop_recovery import protect, repair

    limits = dict(max_bytes=args.max_bytes, max_entries=args.max_entries,
                  expected_sha256=args.expect_sha256)
    if args.command == "protect":
        dst = args.output or _sidecar(args.source, ".nopr")
        result = _read(args, protect, args.source, dst, **limits)
        print(text("burst"), _size(result["burst_bytes"]))
        print(text("tail"), _size(result["tail_bytes"]))
        return f"{text('done')}  {dst} ({_size(result['recovery_bytes'])})"
    recovery = args.recovery or _sidecar(args.source, ".nopr")
    result = _read(args, repair, args.source, args.output, recovery=recovery, **limits)
    _digest(result["sha256"])
    print(f"{text('fixed')}  {result['repaired_chunks']:,}")
    return f"{text('verified')}  {args.output}"


def _update(args):
    from nop_update import apply_patch, create_patch

    limits = dict(max_bytes=args.max_bytes, max_entries=args.max_entries,
                  expected_sha256=args.expect_sha256)
    if args.command == "diff":
        dst = args.output or _sidecar(args.source, ".nopd")
        result = create_patch(args.base, args.source, dst, **limits)
        print(text("archive"), _size(result["archive_bytes"]))
        print(text("reused"), _size(result["reused_bytes"]))
        _digest(result["sha256"])
        if result["patch_bytes"] >= result["archive_bytes"]:
            print(text("send"))
        return f"{text('done')}  {dst} ({_size(result['patch_bytes'])})"
    result = apply_patch(args.base, args.source, args.output, **limits)
    _digest(result["sha256"])
    return f"{text('verified')}  {args.output} ({_size(result['archive_bytes'])})"


def _media(args):
    from nop_media import backup_media, list_media, restore_media, scan_media

    if args.action == "list":
        list_media(args.source, max_bytes=args.max_bytes, max_entries=args.max_entries,
                   on_entry=_show_entry, expected_sha256=args.expect_sha256)
        return text("verified")
    if args.action == "restore":
        result = restore_media(args.source, args.output, max_bytes=args.max_bytes,
                               max_entries=args.max_entries, only=args.only, expected_sha256=args.expect_sha256)
        print(f"{text('files')}  {result['files']:,}")
        return f"{text('verified')}  {args.output}"
    if args.action == "backup":
        result = backup_media(args.source, args.output, photos=args.photos)
        if args.photos:
            print(f"{text('shared_images')}  {result['photo_groups']:,} ({_size(result['photo_bytes'])})")
    else:
        result = scan_media(args.source)
        for group in result["groups"]:
            print("  =  ".join(group))
    print(f"{text('files')}  {result['files']:,} ({_size(result['bytes'])})")
    print(f"{text('copies')}  {result['duplicates']:,} ({_size(result['duplicate_bytes'])})")
    if args.action == "backup":
        _digest(result["sha256"])
        return f"{text('verified')}  {args.output} ({_size(result['archive_bytes'])})"
    return text("done")


def _show_stats(result):
    original = result["source_bytes"]
    stored = result["archive_bytes"]
    print(f"{text('content')}  {_size(original)}")
    print(f"{text('archive')}  {_size(stored)}")
    _digest(result["sha256"])
    if original:
        print(f"{text('archive')} / {text('content')}  {100 * stored / original:.2f}%")
    methods = {0: text("raw"), 1: "DEFLATE", 2: "bzip2", 3: "XZ", 4: text("numeric"),
               5: text("numeric") + " + DEFLATE", 6: text("motif"), 7: text("table"), 8: text("delta"),
               9: text("records"), 10: text("embedded"), 11: text("json"), 12: text("grouped"), 13: "XOR grammar",
               14: "NOP Stream", 15: "JPEG (Brunsli / NJD1 / NJD2 / NJD3 / NJD4 / NJP1)", 16: "TrueType", 17: "JPEG NJE1",
               252: text("match"),
               253: text("chunks"), 254: text("difference"), 255: text("copy")}
    print(text("blocks"))
    for kind, count in sorted(result["blocks"].items()):
        print(f"{methods[kind]}  {count:,}")


def _show_entry(name, size, *, stream=None):
    if size is None:
        print(f"     <{text('folder')}>  {name}/", file=stream)
    else:
        print(f"{size:>13,d}  {name}", file=stream)


class _PrivateListing(io.StringIO):
    limit = 16 << 20  # characters, at most 64 MiB of UTF-32 text

    def write(self, value):
        if self.tell() + len(value) > self.limit:
            raise ValueError(text("listing_limit"))
        return super().write(value)


def _inspect(args, *, password=None):
    options = dict(max_bytes=args.max_bytes, max_entries=args.max_entries,
                   stats=args.stats, expected_sha256=args.expect_sha256, password=password)
    if args.command in ("test", "t"):
        return verify(args.source, **options)
    # Show names only after the final integrity and source checks succeed.
    # Decrypted names must never spill into a temporary file. Without a
    # password, encrypted readers raise before the first entry callback.
    buffer = (_PrivateListing() if password is not None else
              tempfile.SpooledTemporaryFile(max_size=1 << 20, mode="w+t", encoding="utf-8"))
    with buffer as listing:
        result = verify(args.source, on_entry=partial(_show_entry, stream=listing), **options)
        listing.seek(0)
        shutil.copyfileobj(listing, sys.stdout)
        return result


class _Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, add_help=False, allow_abbrev=False, **kwargs)
        self._positionals.title = text("args")
        self._optionals.title = text("options")
        self.add_argument("-h", "--help", action="help", help=text("help"))
        self.add_argument("--lang", choices=LANGUAGES, help=text("lang") + " (NOP_LANG)")

    def format_usage(self):
        return super().format_usage().replace("usage:", text("usage") + ":", 1)

    def format_help(self):
        return super().format_help().replace("usage:", text("usage") + ":", 1)

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: {text('invalid')} ({message})\n")


def _external(args, fmt):
    import nop_formats as formats
    if getattr(args, "mode", None) == "hybrid":
        raise ValueError("Hybrid mode requires the NOP format")
    if any(getattr(args, k, None) for k in ("embedded", "encrypt", "compatible", "workers",
            "trash_source", "recovery_copy", "password_stdin", "indexed", "index", "expect_sha256", "skip_links", "follow_links")):
        raise ValueError("This option requires the NOP format")
    if args.command in ("compress", "c"):
        dst = args.output or args.source.absolute().with_name(args.source.absolute().name + "." + fmt)
        enabled = sys.stderr.isatty() if args.progress is None else args.progress
        progress = _Progress(sys.stderr) if enabled else None
        try:
            result = formats.pack([args.source], dst, fmt, args.mode, progress=progress)
        finally:
            if progress is not None:
                progress.close()
        return f"{dst} ({_size(result['archive_bytes'])})"
    options = dict(max_bytes=args.max_bytes, max_entries=args.max_entries)
    if args.command in ("extract", "x"):
        only = args.only
        if only is not None:
            only = only.replace("\\", "/").removesuffix("/")
        dst = args.output
        if dst is None:
            basename = format_ids.extraction_name(args.source.name, fmt)
            if only and only != ".":
                basename = only.rsplit("/", 1)[-1]
            dst = args.source.with_name(basename)
        formats.read(args.source, fmt, dst=dst, only=only, **options)
        return str(dst)
    with tempfile.SpooledTemporaryFile(max_size=1 << 20, mode="w+t", encoding="utf-8") as listing:
        show = partial(_show_entry, stream=listing) if args.command in ("l", "list") else None
        stats = formats.read(args.source, fmt, on_entry=show, **options)
        listing.seek(0)
        shutil.copyfileobj(listing, sys.stdout)
    if args.stats:
        print(f"{stats['files']:,}  ·  {_size(stats['source_bytes'])} → {_size(stats['archive_bytes'])}")
    return text("read") + " · " + fmt.upper()


def main(argv=None):
    # Select the language before argparse handles --help or displays errors.
    # Stop at '--' to allow filenames literally named --lang or --lang=xx.
    args = iter(sys.argv[1:] if argv is None else argv)
    remaining = []
    code = None
    for arg in args:
        if arg == "--":
            remaining.extend([arg, *args])
            break
        # Reject common attempts to pass a password as an argument without
        # reflecting the secret in argparse diagnostics.
        if arg == "--password" or arg.startswith(("--password=", "--password-stdin=", "--encrypt=")):
            print("NOP:", text("hidden_input", code), file=sys.stderr)
            return 2
        if arg == "--lang" or arg.startswith("--lang="):
            code = next(args, None) if arg == "--lang" else arg.split("=", 1)[1]
            if code not in LANGUAGES:
                print(f"NOP: {text('invalid')} (--lang {', '.join(LANGUAGES)})", file=sys.stderr)
                return 2
        else:
            remaining.append(arg)
    token = explicit_language.set(code)
    try:
        if not remaining and Path(sys.argv[0]).stem.lower() == "nop-cli":
            remaining.append("--help")
        return _main(remaining)
    finally:
        explicit_language.reset(token)


def _main(argv):
    if not argv:
        argv = ["--help"]
    parser = _Parser(description="NOP Compress (NOPECUBE LLC) — " + text("intro"))
    parser.add_argument("--version", action="version", version=f"NOP {VERSION}", help=text("version"))
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("compress", aliases=["c"], help=text("compress"))
    create.add_argument("source", type=Path, metavar=text("source"))
    create.add_argument("-o", "--output", type=Path, help=text("output"), metavar=text("path"))
    create.add_argument("--format", choices=format_ids.WRITE, help=text("format"))
    create.add_argument("--verify", action="store_true", help=text("verify"))
    create.add_argument("--embedded", action="store_true",
                        help=text("embedded") + " (NOP 1.3+)")
    create.add_argument("-m", "--mode", choices=["fast", "smart", "balanced", "max", "hybrid"],
                        default="balanced", help=text("mode"))
    format_options = create.add_mutually_exclusive_group()
    format_options.add_argument("--compatible", action="store_true", help=text("compatible"))
    format_options.add_argument("--encrypt", action="store_true", help=text("encrypt") + " (NOP 1.7+)")
    create.add_argument("--trash-source", action="store_true", help=text("trash"))
    create.add_argument("--recovery-copy", action="store_true", help=text("recovery_copy") + " (.nopr)")
    links = create.add_mutually_exclusive_group()
    links.add_argument("--skip-links", action="store_true", help=text("skip_links"))
    links.add_argument("--follow-links", action="store_true", help=text("follow_links"))
    display = create.add_mutually_exclusive_group()
    display.add_argument("--progress", action="store_true", help=text("progress"))
    display.add_argument("--no-progress", action="store_false", dest="progress", help=text("no_progress"))
    create.set_defaults(progress=None)
    create.add_argument("-j", "--workers", type=int, choices=range(1, 7),
                        help=text("workers"))
    extract = commands.add_parser("extract", aliases=["x"], help=text("extract"))
    extract.add_argument("-o", "--output", type=Path, help=text("output"), metavar=text("path"))
    extract.add_argument("--only", metavar=text("path"), help=text("only"))
    lookup = extract.add_mutually_exclusive_group()
    lookup.add_argument("--indexed", action="store_true", help=text("indexed"))
    lookup.add_argument("--index", type=Path, help=text("path") + " (.nopi)", metavar=".nopi")
    build = commands.add_parser("index", help=text("index"))
    build.add_argument("-o", "--output", type=Path, help=text("output"), metavar=text("path"))
    protect = commands.add_parser("protect", help=text("protect"))
    repair = commands.add_parser("repair", help=text("repair"))
    repair.add_argument("--recovery", type=Path, help=text("path") + " (.nopr)", metavar=".nopr")
    diff = commands.add_parser("diff", help=text("diff"))
    apply = commands.add_parser("apply", help=text("apply"))
    for sub in (diff, apply):
        sub.add_argument("base", type=Path, metavar=text("base"))
    for sub in (protect, diff, repair, apply):
        sub.add_argument("-o", "--output", type=Path, required=sub in (repair, apply), help=text("output"), metavar=text("path"))
    media = commands.add_parser("media", help=text("media"))
    actions = media.add_subparsers(dest="action", required=True)
    scan = actions.add_parser("scan", help=text("scan"))
    backup = actions.add_parser("backup", help=text("backup"))
    backup.add_argument("--photos", action="store_true",
                        help=text("photos") + " (NOP 1.3+)")
    media_list = actions.add_parser("list", help=text("list"))
    restore = actions.add_parser("restore", help=text("restore"))
    restore.add_argument("--only", metavar=text("path"), help=text("only"))
    for sub in (scan, backup):
        sub.add_argument("source", type=Path, metavar=text("folder"))
    for sub in (backup, restore):
        sub.add_argument("-o", "--output", type=Path, required=True, help=text("output"), metavar=text("path"))
    test = commands.add_parser("test", aliases=["t"], help=text("test"))
    listing = commands.add_parser("list", aliases=["l"], help=text("list"))
    for sub in (test, listing):
        sub.add_argument("--stats", action="store_true", help=text("stats"))
    for sub in (create, extract, test, listing, protect, repair):
        sub.add_argument("--password-stdin", action="store_true", help=text("password_stdin"))
    for sub in (extract, test, listing, build, restore, media_list, protect, repair, diff, apply):
        sub.add_argument("source", type=Path, metavar=".nopd" if sub is apply else text("archive"))
        sub.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES, help=text("max_bytes"), metavar="N")
        sub.add_argument("--max-entries", type=int, default=DEFAULT_MAX_ENTRIES, help=text("max_entries"), metavar="N")
        options = lookup if sub is extract else sub
        options.add_argument("--expect-sha256", metavar="SHA-256",
                             help=text("expected"))
    args = parser.parse_args(argv)
    if getattr(args, "password_stdin", False):
        if args.command in ("compress", "c") and not args.encrypt:
            parser.error("--password-stdin + --encrypt")
        if args.command in ("extract", "x") and (args.indexed or args.index):
            parser.error("--password-stdin + --indexed/--index")
    start = perf_counter()
    try:
        fmt = "nop"
        if args.command in ("compress", "c"):
            out_fmt = format_ids.SUFFIXES.get(format_ids.extension(args.output)) if args.output else None
            fmt = args.format or out_fmt or "nop"
            if fmt not in format_ids.WRITE or (out_fmt and out_fmt != fmt):
                raise ValueError("Unsupported or conflicting output format")
        elif args.command in ("l", "list", "t", "test", "x", "extract"):
            fmt = format_ids.identify(args.source)
        if fmt != "nop":
            message = _external(args, fmt)
        elif args.command in ("compress", "c"):
            dst = args.output or args.source.absolute().with_name(args.source.absolute().name + ".nop")
            enabled = sys.stderr.isatty() if args.progress is None else args.progress
            progress = _Progress(sys.stderr) if enabled else None
            try:
                digest = pack(args.source, dst, args.mode, workers=args.workers,
                              verify_output=args.verify, embedded=args.embedded, compatible=args.compatible,
                              password=_password(args.password_stdin, confirm=True) if args.encrypt else None,
                              trash=args.trash_source, recovery_copy=args.recovery_copy, progress=progress,
                              skip_links=args.skip_links, follow_links=args.follow_links,
                              stats=args.skip_links or args.follow_links)
            finally:
                if progress is not None:
                    progress.close()
            if args.skip_links or args.follow_links:
                summary, digest = digest, digest["sha256"]
                field = "skipped_links" if args.skip_links else "followed_links"
                print(f"{text(field)} {summary.get(field, 0)}")
            if args.verify or args.encrypt or args.trash_source or args.recovery_copy or args.skip_links or args.follow_links:
                print(text("verified"))
            if args.verify:
                _digest(digest)
            if args.recovery_copy:
                print(_sidecar(dst, ".nopr"))
            message = str(dst)
            try:
                output_bytes = dst.stat().st_size
            except OSError:
                pass  # A watch-folder consumer can already have moved the archive.
            else:
                message += f" ({_size(output_bytes)})"
        elif args.command in ("protect", "repair"):
            message = _recovery(args)
        elif args.command in ("diff", "apply"):
            message = _update(args)
        elif args.command == "media":
            message = _media(args)
        elif args.command == "index":
            from nop_index import build_index
            dst = args.output or _sidecar(args.source)
            result = build_index(args.source, dst, max_bytes=args.max_bytes, max_entries=args.max_entries,
                                 expected_sha256=args.expect_sha256)
            message = f"{text('verified')}  {dst} ({_size(result['index_bytes'])})"
        elif args.command in ("extract", "x"):
            dst = args.output
            if dst is None and args.only:
                member = args.only.replace("\\", "/").removesuffix("/")
                if member != ".":
                    dst = args.source.with_name(member.split("/")[-1])
            if dst is None:
                dst = args.source.with_name(format_ids.extraction_name(args.source.name, fmt))
            if args.indexed or args.index:
                from nop_index import extract_indexed
                if not args.only:
                    raise ValueError(text("need_only"))
                result = extract_indexed(args.source, dst, index=args.index or _sidecar(args.source),
                                         only=args.only, max_bytes=args.max_bytes, max_entries=args.max_entries)
                print(text("checked"))
                print(f"{text('blocks')}  {result['blocks_read']:,}/{result['blocks_total']:,}")
                print(text("read"), _size(result["source_bytes_read"]))
            else:
                _read(args, unpack, args.source, dst, max_bytes=args.max_bytes, max_entries=args.max_entries,
                      only=args.only, expected_sha256=args.expect_sha256)
            message = str(dst)
        else:
            result = _read(args, _inspect, args)
            if args.stats:
                _show_stats(result)
            message = text("verified")
    except KeyboardInterrupt:
        print("NOP:", text("cancelled"), file=sys.stderr)
        return 130
    except (ValueError, OSError) as exc:
        print("NOP:", error_message(exc), file=sys.stderr)
        return 1
    print(f"{message}  [{perf_counter() - start:.3f} s]")
    return 0


def launch():
    # Windowed launches may lack standard handles. Keep inherited pipes intact
    # for programs calling nop.exe directly, without allocating a console.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    for stream in (sys.stdout, sys.stderr):
        if stream.isatty() or os.environ.get("PYTHONIOENCODING"):
            stream.reconfigure(errors="backslashreplace")
        else:
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())


if __name__ == "__main__":
    launch()
