import io
import unittest

from envdock.reporter import (
    Reporter,
    stream_is_tty,
    stream_supports_unicode,
)
from envdock.validator import (
    CODE_DUPLICATE,
    CODE_EMPTY,
    CODE_EXTRA,
    CODE_MISSING,
    CODE_TYPE,
    CODE_UNDOCUMENTED,
    SEVERITY_ERROR,
    SEVERITY_WARNING,
    Finding,
)


class FakeStream:
    """Minimal text stream with controllable TTY and encoding behaviour."""

    def __init__(self, tty: bool = False, encoding: str = "utf-8"):
        self._chunks: list[str] = []
        self._tty = tty
        self.encoding = encoding
        self.flushed = 0

    def write(self, text: str) -> int:
        self._chunks.append(text)
        return len(text)

    def flush(self) -> None:
        self.flushed += 1

    def isatty(self) -> bool:
        return self._tty

    def getvalue(self) -> str:
        return "".join(self._chunks)


def make_reporter(**kwargs):
    stream = FakeStream()
    error_stream = FakeStream()
    kwargs.setdefault("env", {})
    reporter = Reporter(stream, error_stream=error_stream, **kwargs)
    return reporter, stream, error_stream


SAMPLE_FINDINGS = [
    Finding(CODE_MISSING, SEVERITY_ERROR, "DATABASE_URL", "defined in .env.example, missing from .env"),
    Finding(CODE_EMPTY, SEVERITY_ERROR, "API_KEY", "value is empty (example has a placeholder)"),
    Finding(CODE_TYPE, SEVERITY_ERROR, "PORT", "expected int, got an invalid value"),
    Finding(CODE_DUPLICATE, SEVERITY_ERROR, "PORT", "line 7 duplicates line 3"),
    Finding(CODE_EXTRA, SEVERITY_WARNING, "LEGACY_TOKEN", "in .env, not documented in .env.example"),
]


class DetectionTests(unittest.TestCase):
    def test_stream_is_tty(self):
        self.assertTrue(stream_is_tty(FakeStream(tty=True)))
        self.assertFalse(stream_is_tty(FakeStream(tty=False)))
        self.assertFalse(stream_is_tty(io.StringIO()))

        class Broken:
            def isatty(self):
                raise ValueError("boom")

        self.assertFalse(stream_is_tty(Broken()))

    def test_stream_supports_unicode(self):
        self.assertTrue(stream_supports_unicode(FakeStream(encoding="utf-8")))
        self.assertFalse(stream_supports_unicode(FakeStream(encoding="cp1252")))
        self.assertFalse(stream_supports_unicode(FakeStream(encoding="ascii")))
        self.assertTrue(stream_supports_unicode(io.StringIO()))

    def test_color_auto_disabled_for_non_tty(self):
        reporter, _, _ = make_reporter()
        self.assertFalse(reporter.color)

    def test_color_auto_enabled_for_tty(self):
        reporter = Reporter(FakeStream(tty=True), env={})
        self.assertTrue(reporter.color)

    def test_no_color_env_disables_color_on_tty(self):
        reporter = Reporter(FakeStream(tty=True), env={"NO_COLOR": "1"})
        self.assertFalse(reporter.color)
        reporter_empty = Reporter(FakeStream(tty=True), env={"NO_COLOR": ""})
        self.assertTrue(reporter_empty.color)

    def test_color_can_be_forced(self):
        self.assertTrue(Reporter(FakeStream(), color=True, env={}).color)
        self.assertFalse(Reporter(FakeStream(tty=True), color=False, env={}).color)

    def test_unicode_auto_detection_and_override(self):
        self.assertTrue(Reporter(FakeStream(encoding="utf-8"), env={}).unicode)
        self.assertFalse(Reporter(FakeStream(encoding="cp1252"), env={}).unicode)
        self.assertTrue(Reporter(FakeStream(encoding="cp1252"), unicode=True, env={}).unicode)
        self.assertFalse(Reporter(FakeStream(encoding="utf-8"), unicode=False, env={}).unicode)


class CheckReportTests(unittest.TestCase):
    def test_clean_report_unicode(self):
        reporter, stream, _ = make_reporter()
        reporter.check_report(
            [],
            env_display=".env",
            example_display=".env.example",
            keys_checked=12,
        )
        self.assertEqual(
            stream.getvalue(),
            "envdock  check  .env \u2194 .env.example\n"
            "\n"
            "\u2714 All good \u2014 12 keys checked\n",
        )

    def test_clean_report_singular(self):
        reporter, stream, _ = make_reporter()
        reporter.check_report([], env_display=".env", example_display=".env.example", keys_checked=1)
        self.assertIn("\u2714 All good \u2014 1 key checked\n", stream.getvalue())

    def test_clean_report_ascii_fallback(self):
        stream = FakeStream(encoding="cp1252")
        reporter = Reporter(stream, env={})
        reporter.check_report([], env_display=".env", example_display=".env.example", keys_checked=2)
        output = stream.getvalue()
        output.encode("cp1252")  # must not raise
        self.assertIn("envdock  check  .env <-> .env.example\n", output)
        self.assertIn("OK All good - 2 keys checked\n", output)
        self.assertNotIn("\u2714", output)

    def test_report_with_errors_and_warnings(self):
        reporter, stream, _ = make_reporter()
        reporter.check_report(
            SAMPLE_FINDINGS,
            env_display=".env",
            example_display=".env.example",
            keys_checked=7,
        )
        expected = (
            "envdock  check  .env \u2194 .env.example\n"
            "\n"
            "\u2716 Errors (4)\n"
            "  MISSING    DATABASE_URL  defined in .env.example, missing from .env\n"
            "  EMPTY      API_KEY       value is empty (example has a placeholder)\n"
            "  TYPE       PORT          expected int, got an invalid value\n"
            "  DUPLICATE  PORT          line 7 duplicates line 3\n"
            "\u26a0 Warnings (1)\n"
            "  EXTRA      LEGACY_TOKEN  in .env, not documented in .env.example\n"
            "\n"
            "\u2716 4 errors, 1 warning\n"
        )
        self.assertEqual(stream.getvalue(), expected)

    def test_report_with_scan_header_and_undocumented_rows(self):
        reporter, stream, _ = make_reporter()
        findings = [
            Finding(CODE_MISSING, SEVERITY_ERROR, "DATABASE_URL", "defined in .env.example, missing from .env"),
            Finding(CODE_EXTRA, SEVERITY_WARNING, "LEGACY_TOKEN", "in .env, not documented in .env.example"),
            Finding(CODE_UNDOCUMENTED, SEVERITY_WARNING, "REDIS_URL", "not documented in .env.example", line=9, path="src/cache.py", snippet='os.getenv("REDIS_URL")'),
            Finding(CODE_UNDOCUMENTED, SEVERITY_WARNING, "STRIPE_KEY", "not documented in .env.example", line=14, path="src/payments.ts", snippet="process.env.STRIPE_KEY"),
        ]
        reporter.check_report(
            findings,
            env_display=".env",
            example_display=".env.example",
            scan_display=".",
            keys_checked=5,
        )
        expected = (
            "envdock  check --scan  .env \u2194 .env.example  (scan: .)\n"
            "\n"
            "\u2716 Errors (1)\n"
            "  MISSING       DATABASE_URL  defined in .env.example, missing from .env\n"
            "\u26a0 Warnings (3)\n"
            "  EXTRA         LEGACY_TOKEN  in .env, not documented in .env.example\n"
            "  UNDOCUMENTED  REDIS_URL     src/cache.py:9  (os.getenv(\"REDIS_URL\"))\n"
            "  UNDOCUMENTED  STRIPE_KEY    src/payments.ts:14  (process.env.STRIPE_KEY)\n"
            "\n"
            "\u2716 1 error, 3 warnings\n"
        )
        self.assertEqual(stream.getvalue(), expected)

    def test_warnings_only_summary(self):
        reporter, stream, _ = make_reporter()
        reporter.check_report(
            [Finding(CODE_EXTRA, SEVERITY_WARNING, "OLD", "in .env, not documented in .env.example")],
            env_display=".env",
            example_display=".env.example",
            keys_checked=1,
        )
        output = stream.getvalue()
        self.assertNotIn("Errors (", output)
        self.assertIn("\u26a0 Warnings (1)\n", output)
        self.assertTrue(output.endswith("\u26a0 1 warning\n"))

    def test_ascii_report_is_cp1252_safe(self):
        stream = FakeStream(encoding="cp1252")
        reporter = Reporter(stream, env={})
        reporter.check_report(
            SAMPLE_FINDINGS,
            env_display=".env",
            example_display=".env.example",
            keys_checked=7,
        )
        output = stream.getvalue()
        output.encode("cp1252")
        self.assertIn("ERR Errors (4)\n", output)
        self.assertIn("WARN Warnings (1)\n", output)
        self.assertIn("ERR 4 errors, 1 warning\n", output)
        self.assertNotIn("\x1b[", output)

    def test_color_codes_only_when_enabled(self):
        plain_reporter, plain_stream, _ = make_reporter()
        plain_reporter.check_report(SAMPLE_FINDINGS, env_display=".env", example_display=".env.example", keys_checked=7)
        self.assertNotIn("\x1b[", plain_stream.getvalue())

        color_reporter, color_stream, _ = make_reporter(color=True)
        color_reporter.check_report(SAMPLE_FINDINGS, env_display=".env", example_display=".env.example", keys_checked=7)
        colored = color_stream.getvalue()
        self.assertIn("\x1b[", colored)
        self.assertIn("\x1b[31m", colored)
        self.assertIn("\x1b[33m", colored)
        import re

        stripped = re.sub(r"\x1b\[[0-9;]*m", "", colored)
        self.assertEqual(stripped, plain_stream.getvalue())


class ErrorBlockTests(unittest.TestCase):
    def test_error_block_with_location_message_and_hint(self):
        reporter, stream, _ = make_reporter()
        reporter.error_block(
            ".env:7",
            "Unclosed quote - multiline values are not supported in v1.",
            hint="Close the quote on the same line.",
        )
        self.assertEqual(
            stream.getvalue(),
            "envdock  error  .env:7\n"
            "  Unclosed quote - multiline values are not supported in v1.\n"
            "  Hint: Close the quote on the same line.\n",
        )

    def test_file_error_without_location(self):
        reporter, stream, _ = make_reporter()
        reporter.file_error(".env not found in C:\\proj", hint="run `envdock sync`.")
        self.assertEqual(
            stream.getvalue(),
            "envdock  error\n"
            "  .env not found in C:\\proj\n"
            "  Hint: run `envdock sync`.\n",
        )

    def test_error_block_without_hint(self):
        reporter, stream, _ = make_reporter()
        reporter.error_block(".env:2", "Duplicate key 'A' (first defined on line 1).")
        self.assertEqual(
            stream.getvalue(),
            "envdock  error  .env:2\n"
            "  Duplicate key 'A' (first defined on line 1).\n",
        )

    def test_usage_error_goes_to_error_stream(self):
        reporter, stream, error_stream = make_reporter()
        reporter.usage_error("--path requires --scan")
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(error_stream.getvalue(), "envdock: error: --path requires --scan\n")


class SyncRenderingTests(unittest.TestCase):
    def test_sync_clean(self):
        reporter, stream, _ = make_reporter()
        reporter.sync_clean(env_display=".env", example_display=".env.example")
        self.assertEqual(
            stream.getvalue(),
            "envdock  sync  .env \u2190 .env.example\n"
            "\n"
            "\u2714 .env is already in sync with .env.example \u2014 nothing to append\n",
        )

    def test_sync_dry_run_existing(self):
        reporter, stream, _ = make_reporter()
        reporter.sync_dry_run(
            env_display=".env",
            example_display=".env.example",
            missing=["REDIS_URL", "SENTRY_DSN"],
            env_exists=True,
        )
        self.assertEqual(
            stream.getvalue(),
            "envdock  sync --dry-run  .env \u2190 .env.example\n"
            "\n"
            "Would append 2 keys to .env:\n"
            "  + REDIS_URL=\n"
            "  + SENTRY_DSN=\n"
            "\n"
            "(dry run \u2014 no files changed)\n",
        )

    def test_sync_dry_run_create_singular(self):
        reporter, stream, _ = make_reporter()
        reporter.sync_dry_run(
            env_display=".env",
            example_display=".env.example",
            missing=["REDIS_URL"],
            env_exists=False,
        )
        self.assertIn("Would create .env with 1 key:\n", stream.getvalue())
        self.assertIn("  + REDIS_URL=\n", stream.getvalue())

    def test_sync_prompt_existing(self):
        reporter, stream, _ = make_reporter()
        question = reporter.sync_prompt(
            env_display=".env",
            example_display=".env.example",
            missing=["REDIS_URL", "SENTRY_DSN"],
            env_exists=True,
            backup_display=".env.bak",
        )
        self.assertEqual(
            question,
            "Append 2 keys to .env? A backup will be saved to .env.bak [y/N] ",
        )
        screen = stream.getvalue()
        self.assertTrue(screen.startswith("envdock  sync  .env \u2190 .env.example\n\n"))
        self.assertIn("Missing from .env (2):\n  + REDIS_URL=\n  + SENTRY_DSN=\n\n", screen)

    def test_sync_prompt_create(self):
        reporter, stream, _ = make_reporter()
        question = reporter.sync_prompt(
            env_display=".env",
            example_display=".env.example",
            missing=["B", "A"],
            env_exists=False,
            backup_display=".env.bak",
        )
        self.assertEqual(question, "Create .env with 2 keys? [y/N] ")
        self.assertIn(".env does not exist; it will be created with 2 keys:\n", stream.getvalue())
        self.assertNotIn("backup", stream.getvalue())

    def test_confirm_accepts_yes_variants(self):
        for answer in ["y\n", "Y\n", "yes\n", "YES\n", "  Yes  \n"]:
            with self.subTest(answer=answer):
                reporter, stream, _ = make_reporter()
                self.assertTrue(reporter.confirm("Proceed? [y/N] ", io.StringIO(answer)))
                self.assertEqual(stream.getvalue(), "Proceed? [y/N] ")
                self.assertGreaterEqual(stream.flushed, 1)

    def test_confirm_rejects_no_and_blank(self):
        for answer in ["n\n", "N\n", "no\n", "\n", "maybe\n", "yess\n"]:
            with self.subTest(answer=answer):
                reporter, _, _ = make_reporter()
                self.assertFalse(reporter.confirm("Proceed? [y/N] ", io.StringIO(answer)))

    def test_confirm_eof_is_no_and_moves_to_new_line(self):
        reporter, stream, _ = make_reporter()
        self.assertFalse(reporter.confirm("Proceed? [y/N] ", io.StringIO("")))
        self.assertEqual(stream.getvalue(), "Proceed? [y/N] \n")

    def test_sync_success_appended(self):
        reporter, stream, _ = make_reporter()
        reporter.sync_success(
            env_display=".env",
            appended_count=2,
            created=False,
            backup_display=".env.bak",
        )
        self.assertEqual(
            stream.getvalue(),
            "\u2714 Backed up .env \u2192 .env.bak\n"
            "\u2714 Appended 2 keys to .env\n",
        )

    def test_sync_success_created_singular(self):
        reporter, stream, _ = make_reporter()
        reporter.sync_success(
            env_display=".env",
            appended_count=1,
            created=True,
            backup_display=None,
        )
        self.assertEqual(stream.getvalue(), "\u2714 Created .env with 1 key\n")

    def test_sync_aborted_unicode_and_ascii(self):
        reporter, stream, _ = make_reporter()
        reporter.sync_aborted()
        self.assertEqual(stream.getvalue(), "Aborted \u2014 no changes made.\n")

        ascii_stream = FakeStream(encoding="cp1252")
        ascii_reporter = Reporter(ascii_stream, env={})
        ascii_reporter.sync_aborted()
        self.assertEqual(ascii_stream.getvalue(), "Aborted - no changes made.\n")
        ascii_stream.getvalue().encode("cp1252")


if __name__ == "__main__":
    unittest.main()
