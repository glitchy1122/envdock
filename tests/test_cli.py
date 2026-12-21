import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from envdock.cli import main

REPO_ROOT = Path(__file__).resolve().parents[1]


class FakeStdin(io.StringIO):
    def __init__(self, text: str = "", tty: bool = True, interrupt: bool = False):
        super().__init__(text)
        self._tty = tty
        self._interrupt = interrupt

    def isatty(self) -> bool:
        return self._tty

    def readline(self, *args):
        if self._interrupt:
            raise KeyboardInterrupt
        return super().readline(*args)


class TtyOut:
    """TTY-like stdout with controllable encoding and output buffer."""

    def __init__(self, tty: bool = True, encoding: str = "utf-8"):
        self._tty = tty
        self.encoding = encoding
        self._chunks: list[str] = []

    def write(self, text: str) -> int:
        self._chunks.append(text)
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return self._tty

    def getvalue(self) -> str:
        return "".join(self._chunks)


def run_cli(
    args,
    *,
    cwd=None,
    stdin_text: str = "",
    stdin_tty: bool = True,
    stdin_interrupt: bool = False,
    env=None,
    stdout=None,
):
    out = stdout if stdout is not None else io.StringIO()
    err = io.StringIO()
    stdin = FakeStdin(stdin_text, stdin_tty, stdin_interrupt)
    old_cwd = os.getcwd()
    try:
        if cwd is not None:
            os.chdir(cwd)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(
                list(args),
                stdin=stdin,
                stdout=out,
                stderr=err,
                env={} if env is None else env,
            )
    finally:
        os.chdir(old_cwd)
    return code, out.getvalue(), err.getvalue()


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel: str, content):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_bytes(content.replace("\n", "\n").encode("utf-8"))
        return path


class CheckCliTests(CliTestCase):
    def test_clean_default_check_without_subcommand(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\n")
        code, out, err = run_cli([], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("envdock  check  .env \u2194 .env.example\n", out)
        self.assertIn("\u2714 All good \u2014 1 key checked\n", out)

    def test_explicit_check_subcommand(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\n")
        code, out, err = run_cli(["check"], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")

    def test_missing_key_exits_1(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\nB=2\n")
        code, out, _ = run_cli([], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("\u2716 Errors (1)\n", out)
        self.assertIn("MISSING", out)
        self.assertIn("B", out)
        self.assertIn("defined in .env.example, missing from .env", out)
        self.assertIn("\u2716 1 error\n", out)

    def test_extra_key_is_warning_and_exits_0(self):
        self.write(".env", "A=1\nOLD=2\n")
        self.write(".env.example", "A=1\n")
        code, out, _ = run_cli([], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertIn("EXTRA", out)
        self.assertIn("OLD", out)
        self.assertIn("\u26a0 1 warning\n", out)

    def test_strict_promotes_warnings_to_exit_1(self):
        self.write(".env", "A=1\nOLD=2\n")
        self.write(".env.example", "A=1\n")
        code, out, _ = run_cli(["--strict"], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("EXTRA", out)
        code_explicit, _, _ = run_cli(["check", "--strict"], cwd=self.root)
        self.assertEqual(code_explicit, 1)

    def test_strict_without_warnings_still_exits_0(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\n")
        code, _, _ = run_cli(["--strict"], cwd=self.root)
        self.assertEqual(code, 0)

    def test_empty_and_type_errors_do_not_echo_values(self):
        self.write(
            ".env",
            "PORT=abc-secret-value\nAPI_URL=not-a-url\nDEBUG=maybe\nAPI_KEY=\n",
        )
        self.write(
            ".env.example",
            "# @type:int\nPORT=3000\n"
            "# @type:url\nAPI_URL=https://example.com\n"
            "# @type:bool\nDEBUG=false\n"
            "API_KEY=changeme\n",
        )
        code, out, _ = run_cli([], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("\u2716 Errors (4)\n", out)
        self.assertIn("EMPTY", out)
        self.assertIn("TYPE", out)
        self.assertIn("expected int, got an invalid value", out)
        self.assertIn("expected url, got an invalid value", out)
        self.assertIn("expected bool, got an invalid value", out)
        self.assertNotIn("abc-secret-value", out)
        self.assertNotIn("not-a-url", out)
        self.assertNotIn("maybe", out)
        self.assertNotIn("changeme", out)

    def test_unknown_type_warning_and_empty_example_hint_skip(self):
        self.write(".env", "ID=123\nEMPTY_ONE=anything\n")
        self.write(
            ".env.example",
            "# @type:uuid\nID=123\n"
            "# @type:int\nEMPTY_ONE=\n",
        )
        code, out, _ = run_cli([], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertIn("UNKNOWN_TYPE", out)
        self.assertIn("unknown @type:uuid hint in .env.example", out)
        self.assertNotIn("EMPTY_ONE", out)
        self.assertIn("\u26a0 1 warning\n", out)

        strict_code, _, _ = run_cli(["--strict"], cwd=self.root)
        self.assertEqual(strict_code, 1)

    def test_missing_env_file_is_friendly_error(self):
        self.write(".env.example", "A=1\n")
        code, out, err = run_cli([], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        self.assertIn("envdock  error\n", out)
        self.assertIn(".env not found in", out)
        self.assertIn("Hint:", out)
        self.assertIn("envdock sync", out)
        self.assertIn("--env-file", out)

    def test_missing_example_file_is_friendly_error(self):
        self.write(".env", "A=1\n")
        code, out, _ = run_cli([], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn(".env.example not found in", out)
        self.assertIn("Hint:", out)

    def test_custom_env_and_example_paths(self):
        self.write("config/custom.env", "A=1\n")
        self.write("config/example.dist", "A=1\nB=2\n")
        code, out, _ = run_cli(
            ["--env-file", "config/custom.env", "--example-file", "config/example.dist"],
            cwd=self.root,
        )
        self.assertEqual(code, 1)
        self.assertIn("config/custom.env \u2194 config/example.dist", out)
        self.assertIn("MISSING", out)
        self.assertIn("B", out)
        self.assertIn("defined in .env.example, missing from .env", out)

    def test_parse_error_in_env(self):
        self.write(".env", 'A=1\nB="oops\n')
        self.write(".env.example", "A=1\n")
        code, out, err = run_cli([], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        self.assertIn("envdock  error  .env:2\n", out)
        self.assertIn("Unclosed quote", out)
        self.assertIn("Hint: Close the quote on the same line.", out)
        self.assertNotIn("All good", out)

    def test_parse_errors_in_both_files_are_reported_together(self):
        self.write(".env", 'A="oops\n')
        self.write(".env.example", "B=1\nJUNK LINE\n")
        code, out, _ = run_cli([], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("envdock  error  .env:1\n", out)
        self.assertIn("envdock  error  .env.example:2\n", out)
        self.assertIn("Invalid line", out)
        # Blocks are separated by a blank line.
        self.assertIn("Hint: Close the quote on the same line.\n\nenvdock  error  .env.example:2\n", out)

    def test_invalid_utf8_env_file(self):
        self.write(".env", b"A=\xff\xfe\n")
        self.write(".env.example", "A=1\n")
        code, out, _ = run_cli([], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("envdock  error\n", out)
        self.assertIn(".env is not valid UTF-8.", out)
        self.assertIn("Hint:", out)

    def test_duplicate_key_in_env_is_error_with_lines(self):
        self.write(".env", "A=1\nA=2\n")
        self.write(".env.example", "A=1\n")
        code, out, _ = run_cli([], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("DUPLICATE", out)
        self.assertIn("A", out)
        self.assertIn("line 2 duplicates line 1", out)

    def test_duplicate_key_in_example_mentions_example_file(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\nA=2\n")
        code, out, _ = run_cli([], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("DUPLICATE", out)
        self.assertIn("line 2 duplicates line 1 in .env.example", out)

    def test_bom_prefixed_env_file_is_read(self):
        self.write(".env", b"\xef\xbb\xbfA=1\n")
        self.write(".env.example", "A=1\n")
        code, out, _ = run_cli([], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertIn("All good", out)

    def test_crlf_files_are_read(self):
        self.write(".env", b"A=1\r\nB=2\r\n")
        self.write(".env.example", b"A=1\r\nB=2\r\n")
        code, out, _ = run_cli([], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertIn("2 keys checked", out)


class ScanCliTests(CliTestCase):
    def _write_scan_fixture(self):
        self.write(".env", "API_URL=https://example.com\n")
        self.write(".env.example", "API_URL=https://example.com\n")
        self.write(
            "src/app.ts",
            "export const a = process.env.API_URL;\nexport const b = process.env.STRIPE_KEY;\n",
        )
        self.write(
            "src/config.py",
            'import os\nREDIS = os.getenv("REDIS_URL")\n',
        )

    def test_bare_scan_flag_runs_implicit_check_with_scan(self):
        self._write_scan_fixture()
        code, out, err = run_cli(["--scan", "--path", "src"], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("envdock  check --scan  .env \u2194 .env.example  (scan: src)\n", out)
        self.assertIn("UNDOCUMENTED", out)
        self.assertIn("src/app.ts:2", out)
        self.assertIn("(process.env.STRIPE_KEY)", out)
        self.assertIn("src/config.py:2", out)
        self.assertIn('(os.getenv("REDIS_URL"))', out)
        self.assertIn("\u26a0 2 warnings\n", out)
        self.assertLess(out.index("STRIPE_KEY"), out.index("REDIS_URL"))

    def test_scan_strict_exits_1(self):
        self._write_scan_fixture()
        code, out, _ = run_cli(["--scan", "--path", "src", "--strict"], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("2 warnings", out)

    def test_explicit_check_scan_defaults_path_to_cwd(self):
        self._write_scan_fixture()
        code, out, _ = run_cli(["check", "--scan"], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertIn("envdock  check --scan  .env \u2194 .env.example  (scan: .)\n", out)
        self.assertIn("STRIPE_KEY", out)

    def test_scan_combined_with_errors_summary(self):
        self._write_scan_fixture()
        self.write(".env", "API_URL=https://example.com\nEXTRA=1\n")
        self.write(
            ".env.example",
            "API_URL=https://example.com\nDATABASE_URL=postgres://localhost/db\n",
        )
        code, out, _ = run_cli(["check", "--scan", "--path", "src"], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("\u2716 Errors (1)\n", out)
        self.assertIn("MISSING", out)
        self.assertIn("\u26a0 Warnings (3)\n", out)
        self.assertIn("EXTRA", out)
        self.assertIn("\u2716 1 error, 3 warnings\n", out)

    def test_path_without_scan_is_usage_error(self):
        self._write_scan_fixture()
        code, out, err = run_cli(["--path", "src"], cwd=self.root)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertEqual(err, "envdock: error: --path requires --scan\n")

    def test_scan_path_missing_or_not_a_directory(self):
        self._write_scan_fixture()
        self.write("a-file.txt", "x")
        code, out, err = run_cli(["check", "--scan", "--path", "nope"], cwd=self.root)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("scan path does not exist: nope", err)

        code, out, err = run_cli(["check", "--scan", "--path", "a-file.txt"], cwd=self.root)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("scan path is not a directory: a-file.txt", err)

    def test_documented_keys_are_not_flagged_even_if_unused(self):
        self._write_scan_fixture()
        code, out, _ = run_cli(["check", "--scan", "--path", "src"], cwd=self.root)
        self.assertEqual(code, 0)
        # API_URL is documented and referenced: no warning for it.
        self.assertNotIn("UNDOCUMENTED  API_URL", out)


class SyncCliTests(CliTestCase):
    def test_sync_nothing_to_do(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\n")
        code, out, err = run_cli(["sync"], cwd=self.root, stdin_tty=False)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("envdock  sync  .env \u2190 .env.example\n", out)
        self.assertIn("\u2714 .env is already in sync with .env.example \u2014 nothing to append\n", out)
        self.assertFalse((self.root / ".env.bak").exists())

    def test_sync_dry_run_does_not_touch_disk(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\nB=2\nC=3\n")
        code, out, err = run_cli(["sync", "--dry-run"], cwd=self.root, stdin_tty=False)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("envdock  sync --dry-run  .env \u2190 .env.example\n", out)
        self.assertIn("Would append 2 keys to .env:\n", out)
        self.assertIn("  + B=\n", out)
        self.assertIn("  + C=\n", out)
        self.assertIn("(dry run \u2014 no files changed)\n", out)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=1\n")
        self.assertFalse((self.root / ".env.bak").exists())

    def test_sync_dry_run_create_preview(self):
        self.write(".env.example", "A=1\nB=2\n")
        code, out, _ = run_cli(["sync", "--dry-run"], cwd=self.root, stdin_tty=False)
        self.assertEqual(code, 0)
        self.assertIn("Would create .env with 2 keys:\n", out)
        self.assertIn("  + A=\n", out)
        self.assertFalse((self.root / ".env").exists())
        self.assertFalse((self.root / ".env.bak").exists())

    def test_sync_requires_yes_when_stdin_is_not_a_tty(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\nB=2\n")
        code, out, err = run_cli(["sync"], cwd=self.root, stdin_tty=False)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("stdin is not a TTY", err)
        self.assertIn("--yes", err)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=1\n")
        self.assertFalse((self.root / ".env.bak").exists())

    def test_sync_yes_appends_placeholders_and_backs_up(self):
        self.write(".env", "A=1 # keep\n")
        self.write(".env.example", "A=1\nB=2\nC=3\n")
        code, out, err = run_cli(["sync", "--yes"], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("\u2714 Backed up .env \u2192 .env.bak\n", out)
        self.assertIn("\u2714 Appended 2 keys to .env\n", out)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=1 # keep\n\nB=\nC=\n")
        self.assertEqual((self.root / ".env.bak").read_bytes(), b"A=1 # keep\n")
        # Sample values from the example must never be copied.
        content = (self.root / ".env").read_text(encoding="utf-8")
        self.assertNotIn("B=2", content)
        self.assertNotIn("C=3", content)

    def test_sync_yes_creates_missing_env_without_backup(self):
        self.write(".env.example", "# @type:int\nA=1\n# docs\nB=2\n")
        code, out, err = run_cli(["sync", "--yes"], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("\u2714 Created .env with 2 keys\n", out)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=\nB=\n")
        self.assertFalse((self.root / ".env.bak").exists())

    def test_sync_keeps_extra_keys_and_custom_crlf(self):
        self.write(".env", b"A=1\r\nEXTRA=keep\r\n")
        self.write(".env.example", "A=1\nB=2\n")
        code, _, _ = run_cli(["sync", "--yes"], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=1\r\nEXTRA=keep\r\n\r\nB=\r\n")
        self.assertEqual((self.root / ".env.bak").read_bytes(), b"A=1\r\nEXTRA=keep\r\n")

    def test_sync_prompt_accept(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\nB=2\nC=3\n")
        code, out, err = run_cli(["sync"], cwd=self.root, stdin_text="y\n", stdin_tty=True)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("Missing from .env (2):\n", out)
        self.assertIn("  + B=\n  + C=\n", out)
        self.assertIn("Append 2 keys to .env? A backup will be saved to .env.bak [y/N] ", out)
        self.assertIn("\u2714 Backed up .env \u2192 .env.bak\n", out)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=1\n\nB=\nC=\n")
        self.assertEqual((self.root / ".env.bak").read_bytes(), b"A=1\n")

    def test_sync_prompt_decline_writes_nothing(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\nB=2\n")
        code, out, err = run_cli(["sync"], cwd=self.root, stdin_text="n\n", stdin_tty=True)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("Aborted \u2014 no changes made.", out)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=1\n")
        self.assertFalse((self.root / ".env.bak").exists())

    def test_sync_prompt_eof_counts_as_decline(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\nB=2\n")
        code, out, _ = run_cli(["sync"], cwd=self.root, stdin_text="", stdin_tty=True)
        self.assertEqual(code, 0)
        self.assertIn("Aborted \u2014 no changes made.", out)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=1\n")
        self.assertFalse((self.root / ".env.bak").exists())

    def test_sync_prompt_create_question(self):
        self.write(".env.example", "A=1\nB=2\n")
        code, out, _ = run_cli(["sync"], cwd=self.root, stdin_text="yes\n", stdin_tty=True)
        self.assertEqual(code, 0)
        self.assertIn(".env does not exist; it will be created with 2 keys:\n", out)
        self.assertIn("Create .env with 2 keys? [y/N] ", out)
        self.assertIn("\u2714 Created .env with 2 keys\n", out)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=\nB=\n")
        self.assertFalse((self.root / ".env.bak").exists())

    def test_sync_prompt_ctrl_c_exits_130_without_changes(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\nB=2\n")
        code, out, _ = run_cli(["sync"], cwd=self.root, stdin_tty=True, stdin_interrupt=True)
        self.assertEqual(code, 130)
        self.assertIn("Aborted \u2014 no changes made.", out)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=1\n")
        self.assertFalse((self.root / ".env.bak").exists())

    def test_sync_refuses_when_env_has_duplicate_keys(self):
        self.write(".env", "A=1\nA=2\n")
        self.write(".env.example", "A=1\nB=2\n")
        code, out, err = run_cli(["sync", "--yes"], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        self.assertIn("envdock  error  .env:2\n", out)
        self.assertIn("Duplicate key 'A' (first defined on line 1).", out)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=1\nA=2\n")
        self.assertFalse((self.root / ".env.bak").exists())

    def test_sync_refuses_when_example_has_duplicate_keys(self):
        self.write(".env", "A=1\nB=2\n")
        self.write(".env.example", "A=1\nA=2\nB=2\n")
        code, out, _ = run_cli(["sync", "--yes"], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("envdock  error  .env.example:2\n", out)
        self.assertIn("Duplicate key 'A' (first defined on line 1).", out)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=1\nB=2\n")
        self.assertFalse((self.root / ".env.bak").exists())

    def test_sync_refuses_on_parse_error(self):
        self.write(".env", 'A="oops\n')
        self.write(".env.example", "A=1\nB=2\n")
        code, out, _ = run_cli(["sync", "--yes"], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("envdock  error  .env:1\n", out)
        self.assertIn("Unclosed quote", out)
        self.assertEqual((self.root / ".env").read_bytes(), b'A="oops\n')
        self.assertFalse((self.root / ".env.bak").exists())

    def test_sync_reports_both_env_and_example_errors(self):
        self.write(".env", "A=1\nA=2\n")
        self.write(".env.example", "A=1\nJUNK LINE\n")
        code, out, _ = run_cli(["sync", "--yes"], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("envdock  error  .env:2\n", out)
        self.assertIn("envdock  error  .env.example:2\n", out)
        self.assertIn("Invalid line", out)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=1\nA=2\n")
        self.assertFalse((self.root / ".env.bak").exists())

    def test_sync_missing_example_file(self):
        self.write(".env", "A=1\n")
        code, out, _ = run_cli(["sync", "--yes"], cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn(".env.example not found in", out)
        self.assertEqual((self.root / ".env").read_bytes(), b"A=1\n")

    def test_sync_custom_file_paths(self):
        self.write("cfg/app.env", "A=1\n")
        self.write("cfg/app.example", "A=1\nB=2\n")
        code, out, _ = run_cli(
            ["sync", "--yes", "--env-file", "cfg/app.env", "--example-file", "cfg/app.example"],
            cwd=self.root,
        )
        self.assertEqual(code, 0)
        self.assertIn("\u2714 Backed up cfg/app.env \u2192 cfg/app.env.bak\n", out)
        self.assertIn("\u2714 Appended 1 key to cfg/app.env\n", out)
        self.assertEqual((self.root / "cfg/app.env").read_bytes(), b"A=1\n\nB=\n")
        self.assertEqual((self.root / "cfg/app.env.bak").read_bytes(), b"A=1\n")


class CliUsageTests(CliTestCase):
    def test_sync_only_flags_at_top_level_are_usage_errors(self):
        for flag in ["--yes", "--dry-run"]:
            with self.subTest(flag=flag):
                code, out, err = run_cli([flag], cwd=self.root)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertEqual(err, f"envdock: error: {flag} is only valid with 'envdock sync'\n")

    def test_sync_rejects_check_only_flags(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\n")
        for flag in ["--scan", "--strict", "--path"]:
            with self.subTest(flag=flag):
                args = ["sync", flag] if flag != "--path" else ["sync", "--path", "."]
                code, _, err = run_cli(args, cwd=self.root)
                self.assertEqual(code, 2)
                self.assertIn("unrecognized arguments", err)

    def test_check_rejects_sync_only_flags(self):
        code, _, err = run_cli(["check", "--yes"], cwd=self.root)
        self.assertEqual(code, 2)
        self.assertIn("unrecognized arguments: --yes", err)

    def test_unknown_flag_exits_2(self):
        code, _, err = run_cli(["--definitely-not-a-flag"], cwd=self.root)
        self.assertEqual(code, 2)
        self.assertIn("unrecognized arguments", err)

    def test_version_root_and_subcommands(self):
        for args in [["--version"], ["check", "--version"], ["sync", "--version"]]:
            with self.subTest(args=args):
                code, out, err = run_cli(args, cwd=self.root)
                self.assertEqual(code, 0)
                self.assertEqual(out.strip(), "envdock 0.1.0")
                self.assertEqual(err, "")

    def test_help_pages(self):
        code, out, _ = run_cli(["--help"], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertIn("usage: envdock", out)
        self.assertIn("{check,sync}", out)

        code, out, _ = run_cli(["check", "--help"], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertIn("usage: envdock check", out)
        for flag in ["--scan", "--strict", "--path", "--env-file", "--example-file", "--no-color"]:
            self.assertIn(flag, out)

        code, out, _ = run_cli(["sync", "--help"], cwd=self.root)
        self.assertEqual(code, 0)
        self.assertIn("usage: envdock sync", out)
        for flag in ["--yes", "--dry-run", "--env-file", "--example-file", "--no-color"]:
            self.assertIn(flag, out)
        self.assertNotIn("--scan", out)

    def test_python_m_envdock_subprocess(self):
        result = subprocess.run(
            [sys.executable, "-m", "envdock", "--version"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "envdock 0.1.0")


class ColorCliTests(CliTestCase):
    def setUp(self):
        super().setUp()
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=1\n")

    def test_tty_utf8_gets_unicode_and_color(self):
        out = TtyOut(tty=True, encoding="utf-8")
        code, text, _ = run_cli([], cwd=self.root, stdout=out)
        self.assertEqual(code, 0)
        self.assertIn("\x1b[32m", text)
        self.assertIn("\u2714 All good \u2014 1 key checked", text)

    def test_no_color_flag_disables_color_on_tty(self):
        out = TtyOut(tty=True, encoding="utf-8")
        code, text, _ = run_cli(["--no-color"], cwd=self.root, stdout=out)
        self.assertEqual(code, 0)
        self.assertNotIn("\x1b[", text)
        self.assertIn("\u2714 All good", text)

    def test_no_color_environment_variable_disables_color(self):
        out = TtyOut(tty=True, encoding="utf-8")
        code, text, _ = run_cli([], cwd=self.root, stdout=out, env={"NO_COLOR": "1"})
        self.assertEqual(code, 0)
        self.assertNotIn("\x1b[", text)

    def test_non_tty_has_no_color(self):
        out = TtyOut(tty=False, encoding="utf-8")
        code, text, _ = run_cli([], cwd=self.root, stdout=out)
        self.assertEqual(code, 0)
        self.assertNotIn("\x1b[", text)

    def test_cp1252_tty_uses_ascii_glyphs(self):
        out = TtyOut(tty=True, encoding="cp1252")
        code, text, _ = run_cli([], cwd=self.root, stdout=out)
        self.assertEqual(code, 0)
        text.encode("cp1252")  # must not raise
        import re

        plain = re.sub(r"\x1b\[[0-9;]*m", "", text)
        self.assertIn("OK All good - 1 key checked", plain)
        self.assertIn("envdock  check  .env <-> .env.example", plain)
        self.assertIn("\x1b[", text)


if __name__ == "__main__":
    unittest.main()
