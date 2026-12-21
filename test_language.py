# SPDX-License-Identifier: GPL-3.0-only
"""Exercise translations on the real parser without touching user preferences."""

from contextlib import chdir, redirect_stderr, redirect_stdout
from concurrent.futures import ThreadPoolExecutor
import getpass
import importlib.util
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import nop
import nop_language as language


class TestLanguage(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        # Restoring all of os.environ can erase unrelated empty native
        # environment values on Windows and break Git in subsequent tests.
        if "NOP_LANG" in os.environ:
            self.addCleanup(os.environ.__setitem__, "NOP_LANG", os.environ["NOP_LANG"])
        else:
            self.addCleanup(os.environ.pop, "NOP_LANG", None)
        os.environ["NOP_LANG"] = ""

    def run_cli(self, *argv, status=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = nop.main(list(argv))
            except SystemExit as e:
                code = e.code
        self.assertEqual(code, status, err.getvalue())
        return (err if status else out).getvalue()

    def test_precedence_and_invocation_isolation(self):
        self.assertEqual(language.gui_language(), "en")
        language.set_gui_language("tr")
        self.assertEqual(language.gui_language(), "tr")
        self.assertIn(language.text("intro", "en"), self.run_cli("--help"))
        os.environ["NOP_LANG"] = "hi"
        self.assertEqual(language.gui_language(), "hi")
        self.assertIn(language.text("intro", "hi"), self.run_cli("--help"))
        self.assertIn(language.text("intro", "es"), self.run_cli("--lang=es", "--help"))
        self.assertIn(language.text("intro", "bn"), self.run_cli("--lang=bn", "--help"))
        self.assertEqual(language.gui_language(), "hi")
        os.environ["NOP_LANG"] = "unsupported"
        self.assertEqual(language.gui_language(), "tr")

    def test_invalid_preference_and_failed_write(self):
        pref = self.home / ".nop-language"
        for invalid in [b"no", b"tr  unexpected", b"\xff", b""]:
            pref.write_bytes(invalid)
            self.assertEqual(language.gui_language(), "en")
        language.set_gui_language("zh")
        with self.assertRaises(ValueError):
            language.set_gui_language("invalid")
        with patch("os.replace", side_effect=PermissionError), self.assertRaises(PermissionError):
            language.set_gui_language("pt")
        self.assertEqual(pref.read_bytes(), b"zh")
        self.assertEqual(list(self.home.iterdir()), [pref])

    def test_catalog_and_nested_parser(self):
        for key, row in language._TEXT.items():
            self.assertEqual(len(row), len(language.LANGUAGES), key)
            self.assertTrue(all(row), key)
        for code in language.LANGUAGES:
            with self.subTest(language=code):
                help_text = self.run_cli("media", "backup", "--lang", code, "--help")
                self.assertIn(language.text("usage", code), help_text)
                self.assertIn(language.text("options", code), help_text)
                self.assertIn("--photos", help_text)
                err = self.run_cli("--lang", code, "c", "-m", "invalid", status=2)
                self.assertIn(language.text("invalid", code), err)
                self.assertIn("invalid", err)
        for args in [("--lang",), ("--lang", "xx")]:
            self.assertIn("--lang", self.run_cli(*args, status=2))

    def test_roundtrip_and_literal_flag_name(self):
        with chdir(self.home):
            Path("--lang=xx").write_bytes(b"test")
            self.run_cli("c", "--compatible", "-o", "a.nop", "--", "--lang=xx")
            for code in language.LANGUAGES:
                self.assertIn(language.text("verified", code),
                              self.run_cli("t", "--lang", code, "a.nop", "--stats"))
                self.run_cli("--lang", code, "x", "a.nop", "-o", code)
                self.assertEqual(Path(code).read_bytes(), b"test")
                self.assertIn(language.text("exists", code),
                              self.run_cli("x", "--lang", code, "a.nop", "-o", code, status=1))

    def test_pipe_validation_and_hidden_input(self):
        secret = "İğüşöç + 🔒 word "
        for raw in [secret.encode("utf-8"), (secret + "\r\n").encode("utf-8")]:
            with patch("sys.stdin", io.TextIOWrapper(io.BytesIO(raw), encoding="ascii")):
                self.assertEqual(nop._password(True, confirm=True), secret)
                with self.assertRaises(ValueError):
                    nop._password(False)
        for bad in (b"\xff", b"secret", b"z"*1025, b"a"*16388, b"x"*12+b"\nx", b" "*15):
            with patch("sys.stdin", io.TextIOWrapper(io.BytesIO(bad))), self.assertRaises(ValueError):
                nop._password(True)
        with patch("sys.stdin") as stdin:
            stdin.isatty.return_value = True
            with self.assertRaises(ValueError):
                nop._password(True)
            with patch("getpass.getpass", side_effect=getpass.GetPassWarning), self.assertRaises(ValueError):
                nop._password(False)
            with patch("getpass.getpass", side_effect=[secret, "mismatch"]), self.assertRaises(ValueError):
                nop._password(False, confirm=True)
        self.run_cli("c", "input", "--password-stdin", status=2)
        self.run_cli("c", "input", "--encrypt", "--compatible", status=2)
        self.run_cli("x", "input", "--password-stdin", "--indexed", status=2)
        for unsafe in (["--password", secret], ["--password=" + secret],
                       ["--password-stdin=" + secret], ["--encrypt=" + secret]):
            self.assertNotIn(secret, self.run_cli("c", "input", *unsafe, status=2))

    def test_encrypted_listing_limit_no_spill_or_early_output(self):
        def names(path, on_entry, **kwargs):
            on_entry("private", 60)
            on_entry("too long " * 20, 60)
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(nop._PrivateListing, "limit", 50), patch.object(nop, "verify", names), \
             patch.object(nop, "_password", return_value="sufficient test secret"), \
             patch("tempfile.SpooledTemporaryFile", side_effect=AssertionError), \
             redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(nop.main(["l", "a.nop", "--password-stdin"]), 1)
        self.assertIn(language.text("listing_limit"), stderr.getvalue())
        self.assertEqual(stdout.getvalue(), "")

    def test_post_creation_failure_reports_committed_archive(self):
        from nop_archive import PostCreateError
        with patch.object(nop, "pack", side_effect=PostCreateError("example")) as pack:
            error = self.run_cli("--lang", "tr", "c", "input", "--trash-source", "--recovery-copy", status=1)
        self.assertTrue(pack.call_args.kwargs["trash"])
        self.assertTrue(pack.call_args.kwargs["recovery_copy"])
        self.assertIn(language.text("post_create_error", "tr"), error)

    def test_progress_options_and_worker_language(self):
        def pack(*args, progress, **kwargs):
            if progress is None:
                return
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(progress, dict(stage="compress", percent=37, eta=3723,
                                           savings=-1.25, name="sensitive")).result()
            progress(dict(stage="verify", percent=0, eta=None, savings=12.3))
            progress(dict(stage="done", percent=100, eta=0, savings=12.3))

        with patch.object(nop, "pack", side_effect=pack) as engine:
            for code in language.LANGUAGES:
                stdout, stderr = io.StringIO(), io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    status = nop.main(["c", "sample", "--lang", code, "--progress"])
                self.assertEqual(status, 0, stderr.getvalue())
                lines = stderr.getvalue().splitlines()
                self.assertEqual(len(lines), 3)
                self.assertIn(language.text("stage_compress", code), lines[0])
                self.assertIn("37%", lines[0])
                self.assertIn("~01:02:03", lines[0])
                self.assertIn("~-1.2%", lines[0])
                self.assertIn(language.text("stage_verify", code), lines[1])
                self.assertIn("0%", lines[1])
                self.assertNotIn("~", lines[1])
                self.assertIn(language.text("done", code), lines[2])
                self.assertIn("12.3%", lines[2])
                self.assertNotIn("sensitive", stderr.getvalue())
                self.assertNotIn("37%", stdout.getvalue())
            self.run_cli("c", "sample")
            self.assertIsNone(engine.call_args.kwargs["progress"])
            for flags in ([], ["--no-progress"]):
                stderr = io.StringIO()
                with patch.object(stderr, "isatty", return_value=True), \
                     redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                    self.assertEqual(nop.main(["c", "sample", *flags]), 0)
                if flags:
                    self.assertIsNone(engine.call_args.kwargs["progress"])
                    self.assertEqual(stderr.getvalue(), "")
                else:
                    self.assertIn("\r", stderr.getvalue())
                    self.assertEqual(stderr.getvalue().count("\n"), 1)
            self.run_cli("c", "sample", "--no-progress", "--progress", status=2)

    def test_progress_failure_does_not_claim_completion(self):
        def fail(*args, progress, **kwargs):
            progress(dict(stage="prepare", percent=None, eta=None, savings=None))
            raise KeyboardInterrupt
        stderr = io.StringIO()
        with patch.object(stderr, "isatty", return_value=True), redirect_stderr(stderr), \
             patch.object(nop, "pack", side_effect=fail):
            self.assertEqual(nop.main(["c", "sample"]), 130)
        self.assertIn(language.text("stage_prepare") + "\n", stderr.getvalue())
        self.assertNotIn(language.text("done"), stderr.getvalue())

    def test_progress_does_not_change_archive(self):
        with chdir(self.home):
            Path("sample").write_bytes(b"measurement" * 40000)
            self.run_cli("c", "sample", "-m", "max", "-o", "quiet.nop", "--no-progress")
            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                status = nop.main(["c", "sample", "-m", "max", "-o", "live.nop",
                                   "--progress", "--verify", "--lang", "tr"])
            self.assertEqual(status, 0, stderr.getvalue())
            self.assertEqual(Path("quiet.nop").read_bytes(), Path("live.nop").read_bytes())
            self.assertIn(language.text("stage_verify", "tr"), stderr.getvalue())
            self.assertIn(language.text("done", "tr"), stderr.getvalue())
            self.assertNotIn("sample", stderr.getvalue())
            self.assertNotIn("%", stdout.getvalue())

    @unittest.skipUnless(importlib.util.find_spec("Cryptodome"), "optional encryption dependency")
    def test_encrypted_roundtrip_repair_and_autoprompt(self):
        secret = "İçi gözükmez 12 🔒"
        with chdir(self.home):
            Path("input").mkdir()
            member = Path("input/private.txt")
            member.write_bytes(b"private data")

            def pipe(*argv, password=secret, status=0):
                with patch("sys.stdin", io.TextIOWrapper(io.BytesIO(password.encode("utf-8")))):
                    response = self.run_cli(*argv, "--password-stdin", status=status)
                self.assertNotIn(password, response)
                return response

            pipe("c", "input", "-o", "a.nop", "--encrypt", "--recovery-copy")
            self.assertTrue(Path("a.nopr").exists())
            self.assertNotIn(b"private.txt", Path("a.nop").read_bytes())
            error = pipe("l", "a.nop", "--lang", "tr", password="wrong password", status=1)
            self.assertIn(language.text("bad_password", "tr"), error)
            with patch("sys.stdin") as stdin, patch("getpass.getpass", return_value=secret) as prompt:
                stdin.isatty.return_value = True
                self.assertIn("private.txt", self.run_cli("l", "a.nop"))
                prompt.assert_called_once()
            pipe("protect", "a.nop", "-o", "other.nopr")
            arc = Path("a.nop")
            arc.write_bytes(arc.read_bytes()[:-4])
            pipe("repair", "a.nop", "-o", "fixed.nop")
            pipe("x", "fixed.nop", "-o", "out")
            self.assertEqual(Path("out/private.txt").read_bytes(), member.read_bytes())


if __name__ == "__main__":
    unittest.main()
