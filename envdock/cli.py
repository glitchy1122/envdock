"""Command-line interface for envdock.

Owns argument parsing, subcommand routing, file-reading orchestration, the
sync interaction and process exit codes. Every line of output is delegated to
:class:`envdock.reporter.Reporter`.

Entry point: :func:`main`. It returns an integer exit code and never calls
``sys.exit`` itself (except through argparse for help/usage); ``__main__.py``
and the console-script wrapper translate the return value into the process
exit status.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path
from typing import Mapping, Sequence, TextIO

from . import __version__
from .parser import ParsedEnv, parse_text
from .reporter import Reporter, stream_is_tty
from .scanner import scan
from .sync import apply_sync, missing_keys
from .validator import (
    SEVERITY_ERROR,
    SEVERITY_WARNING,
    undocumented_findings,
    validate,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130

_SUBCOMMANDS = {"check", "sync"}
_ROOT_FLAGS = {"-h", "--help", "--version"}
_SYNC_ONLY_FLAGS = ("--yes", "--dry-run")


def build_parser() -> argparse.ArgumentParser:
    """Create the top-level argparse parser with ``check`` and ``sync``."""
    version = f"envdock {__version__}"
    parser = argparse.ArgumentParser(
        prog="envdock",
        description=(
            "Validate .env files against .env.example, scan source code for "
            "undocumented variables, and safely sync missing keys."
        ),
    )
    parser.add_argument("--version", action="version", version=version)

    subparsers = parser.add_subparsers(dest="command", metavar="{check,sync}")

    check = subparsers.add_parser(
        "check",
        help="compare .env with .env.example and validate @type hints (default)",
        description=(
            "Compare .env with .env.example, validate @type hints and report "
            "findings. This is the default when no subcommand is given."
        ),
    )
    check.add_argument("--version", action="version", version=version)
    check.add_argument(
        "--scan",
        action="store_true",
        help=(
            "also scan source files for env var references missing from "
            ".env.example"
        ),
    )
    check.add_argument(
        "--strict",
        action="store_true",
        help="treat warnings as failures (exit 1)",
    )
    check.add_argument(
        "--path",
        metavar="DIR",
        default=None,
        help="source directory to scan (requires --scan; default: .)",
    )
    check.add_argument(
        "--env-file",
        metavar="PATH",
        default=".env",
        help="path to the env file (default: .env)",
    )
    check.add_argument(
        "--example-file",
        metavar="PATH",
        default=".env.example",
        help="path to the example file (default: .env.example)",
    )
    check.add_argument("--no-color", action="store_true", help="disable ANSI colors")

    sync = subparsers.add_parser(
        "sync",
        help="append missing keys from .env.example to .env as KEY= placeholders",
        description=(
            "Append missing keys from .env.example to .env as empty KEY= "
            "placeholders without touching existing values. Prompts for "
            "confirmation and writes a .bak backup unless --yes is given."
        ),
    )
    sync.add_argument("--version", action="version", version=version)
    sync.add_argument(
        "--yes",
        action="store_true",
        help="skip the confirmation prompt (required when stdin is not a TTY)",
    )
    sync.add_argument(
        "--dry-run",
        action="store_true",
        help="show what would change without prompting or writing files",
    )
    sync.add_argument(
        "--env-file",
        metavar="PATH",
        default=".env",
        help="path to the env file (default: .env)",
    )
    sync.add_argument(
        "--example-file",
        metavar="PATH",
        default=".env.example",
        help="path to the example file (default: .env.example)",
    )
    sync.add_argument("--no-color", action="store_true", help="disable ANSI colors")

    return parser


def normalize_argv(argv: Sequence[str]) -> tuple[list[str], str | None]:
    """Insert the implicit ``check`` subcommand when none is given.

    Returns ``(normalized_args, error)``. ``error`` is a user-facing usage
    message when sync-only flags are used without ``envdock sync``.
    """
    args = list(argv)
    if not args:
        return ["check"], None
    first = args[0]
    if first in _SUBCOMMANDS or first in _ROOT_FLAGS:
        return args, None
    for flag in _SYNC_ONLY_FLAGS:
        if flag in args:
            return args, f"{flag} is only valid with 'envdock sync'"
    return ["check", *args], None


def _load_parsed(
    path: Path,
    display: str,
    reporter: Reporter,
    *,
    missing_hint: str,
) -> ParsedEnv | None:
    """Read and parse one dotenv file, reporting friendly problems.

    Returns ``None`` after rendering an error block when the file is missing
    or not valid UTF-8. Unexpected OS errors propagate to :func:`main`.
    """
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        reporter.file_error(
            f"{display} not found in {path.resolve().parent}",
            hint=missing_hint,
        )
        return None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        reporter.file_error(
            f"{display} is not valid UTF-8.",
            hint="Re-save the file as UTF-8 and try again.",
        )
        return None
    return parse_text(text)


def _issue_blocks(
    display: str,
    parsed: ParsedEnv,
) -> list[tuple[str, str, str | None]]:
    """Return ``(location, message, hint)`` blocks for parse errors and duplicates."""
    blocks: list[tuple[str, str, str | None]] = []
    for error in parsed.errors:
        blocks.append((f"{display}:{error.line}", error.message, error.hint))
    for duplicate in parsed.duplicates:
        blocks.append(
            (
                f"{display}:{duplicate.duplicate_line}",
                f"Duplicate key '{duplicate.key}' "
                f"(first defined on line {duplicate.first_line}).",
                None,
            )
        )
    return blocks


def _scan_display_prefix(scan_display: str) -> str:
    """Return the POSIX-style prefix to show in front of scanner-relative paths."""
    prefix = scan_display.replace("\\", "/")
    while prefix.startswith("./"):
        prefix = prefix[2:]
    if prefix == ".":
        return ""
    return prefix.rstrip("/")


def _print_error_blocks(
    reporter: Reporter,
    blocks: Sequence[tuple[str, str, str | None]],
) -> None:
    for index, (location, message, hint) in enumerate(blocks):
        if index:
            reporter.blank()
        reporter.error_block(location, message, hint=hint)


def _run_check(args: argparse.Namespace, reporter: Reporter) -> int:
    env_display: str = args.env_file
    example_display: str = args.example_file

    if args.path is not None and not args.scan:
        reporter.usage_error("--path requires --scan")
        return EXIT_USAGE

    scan_display: str | None = None
    scan_root: Path | None = None
    if args.scan:
        scan_display = args.path if args.path is not None else "."
        scan_root = Path(scan_display)
        if not scan_root.exists():
            reporter.usage_error(f"scan path does not exist: {scan_display}")
            return EXIT_USAGE
        if not scan_root.is_dir():
            reporter.usage_error(f"scan path is not a directory: {scan_display}")
            return EXIT_USAGE

    parsed_env = _load_parsed(
        Path(env_display),
        env_display,
        reporter,
        missing_hint=(
            f"run `envdock sync` to create it from {example_display}, "
            "or pass --env-file."
        ),
    )
    if parsed_env is None:
        return EXIT_ERROR

    parsed_example = _load_parsed(
        Path(example_display),
        example_display,
        reporter,
        missing_hint="create it to document the variables your project uses.",
    )
    if parsed_example is None:
        return EXIT_ERROR

    parse_blocks: list[tuple[str, str, str | None]] = []
    for error in parsed_env.errors:
        parse_blocks.append((f"{env_display}:{error.line}", error.message, error.hint))
    for error in parsed_example.errors:
        parse_blocks.append(
            (f"{example_display}:{error.line}", error.message, error.hint)
        )
    if parse_blocks:
        _print_error_blocks(reporter, parse_blocks)
        return EXIT_ERROR

    findings = validate(parsed_env, parsed_example)
    if scan_root is not None:
        references = scan(scan_root)
        display_prefix = _scan_display_prefix(scan_display or ".")
        if display_prefix:
            references = [
                replace(reference, path=f"{display_prefix}/{reference.path}")
                for reference in references
            ]
        findings.extend(undocumented_findings(references, parsed_example))

    keys_checked = len(set(parsed_env.to_map()) | set(parsed_example.to_map()))
    reporter.check_report(
        findings,
        env_display=env_display,
        example_display=example_display,
        scan_display=scan_display,
        keys_checked=keys_checked,
    )

    if any(finding.severity == SEVERITY_ERROR for finding in findings):
        return EXIT_ERROR
    if args.strict and any(finding.severity == SEVERITY_WARNING for finding in findings):
        return EXIT_ERROR
    return EXIT_OK


def _run_sync(args: argparse.Namespace, reporter: Reporter, stdin: TextIO) -> int:
    env_display: str = args.env_file
    example_display: str = args.example_file
    env_path = Path(env_display)

    parsed_example = _load_parsed(
        Path(example_display),
        example_display,
        reporter,
        missing_hint="create it to document the variables your project uses.",
    )
    if parsed_example is None:
        return EXIT_ERROR

    env_exists = env_path.exists()
    parsed_env: ParsedEnv | None = None
    if env_exists:
        parsed_env = _load_parsed(
            env_path,
            env_display,
            reporter,
            missing_hint=f"run `envdock sync --yes` to create it from {example_display}.",
        )
        if parsed_env is None:
            return EXIT_ERROR

    refusal_blocks: list[tuple[str, str, str | None]] = []
    if parsed_env is not None:
        refusal_blocks.extend(_issue_blocks(env_display, parsed_env))
    refusal_blocks.extend(_issue_blocks(example_display, parsed_example))
    if refusal_blocks:
        _print_error_blocks(reporter, refusal_blocks)
        return EXIT_ERROR

    missing = missing_keys(parsed_example, parsed_env)
    if not missing:
        reporter.sync_clean(
            env_display=env_display,
            example_display=example_display,
        )
        return EXIT_OK

    backup_display = env_display + ".bak"

    if args.dry_run:
        reporter.sync_dry_run(
            env_display=env_display,
            example_display=example_display,
            missing=missing,
            env_exists=env_exists,
        )
        return EXIT_OK

    if not args.yes:
        if not stream_is_tty(stdin):
            reporter.usage_error(
                "stdin is not a TTY; re-run with --yes to confirm without prompting"
            )
            return EXIT_USAGE
        question = reporter.sync_prompt(
            env_display=env_display,
            example_display=example_display,
            missing=missing,
            env_exists=env_exists,
            backup_display=backup_display,
        )
        try:
            confirmed = reporter.confirm(question, stdin)
        except KeyboardInterrupt:
            reporter.blank()
            reporter.sync_aborted()
            return EXIT_INTERRUPTED
        if not confirmed:
            reporter.sync_aborted()
            return EXIT_OK

    try:
        result = apply_sync(env_path, missing)
    except OSError as exc:
        reporter.usage_error(f"could not update {env_display}: {exc}")
        return EXIT_USAGE

    reporter.sync_success(
        env_display=env_display,
        appended_count=len(result.appended),
        created=result.created,
        backup_display=backup_display if result.backup_path is not None else None,
    )
    return EXIT_OK


def main(
    argv: Sequence[str] | None = None,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    """Run envdock and return the process exit code.

    ``stdin``, ``stdout``, ``stderr`` and ``env`` can be injected for tests.
    """
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    stdin_stream: TextIO = sys.stdin if stdin is None else stdin
    stdout_stream: TextIO = sys.stdout if stdout is None else stdout
    stderr_stream: TextIO = sys.stderr if stderr is None else stderr

    pre_reporter = Reporter(stdout_stream, error_stream=stderr_stream, env=env)

    args_list, normalization_error = normalize_argv(raw_argv)
    if normalization_error is not None:
        pre_reporter.usage_error(normalization_error)
        return EXIT_USAGE

    parser = build_parser()
    try:
        args = parser.parse_args(args_list)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return EXIT_OK
        return code if isinstance(code, int) else EXIT_USAGE

    no_color = bool(getattr(args, "no_color", False))
    reporter = Reporter(
        stdout_stream,
        error_stream=stderr_stream,
        color=False if no_color else None,
        env=env,
    )

    command = args.command or "check"
    try:
        if command == "sync":
            return _run_sync(args, reporter, stdin_stream)
        return _run_check(args, reporter)
    except KeyboardInterrupt:
        reporter.blank()
        return EXIT_INTERRUPTED
    except OSError as exc:
        reporter.usage_error(f"I/O error: {exc}")
        return EXIT_USAGE


__all__ = [
    "EXIT_OK",
    "EXIT_ERROR",
    "EXIT_USAGE",
    "EXIT_INTERRUPTED",
    "build_parser",
    "normalize_argv",
    "main",
]
