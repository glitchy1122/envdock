"""Terminal rendering for envdock.

Every line envdock prints is produced here. The reporter decides whether ANSI
colors and Unicode symbols are allowed based on the target stream, the
``NO_COLOR`` environment variable and the ``--no-color`` flag. It never makes
validation decisions and never reads or writes project files.
"""

from __future__ import annotations

import os
import sys
from typing import Mapping, Sequence, TextIO

from .validator import (
    CODE_UNDOCUMENTED,
    SEVERITY_ERROR,
    SEVERITY_WARNING,
    Finding,
)

_RESET = "\x1b[0m"
_BOLD = "\x1b[1m"
_DIM = "\x1b[2m"
_RED = "\x1b[31m"
_GREEN = "\x1b[32m"
_YELLOW = "\x1b[33m"
_CYAN = "\x1b[36m"

_UNICODE_GLYPHS = {
    "ok": "\u2714",  # ✔
    "err": "\u2716",  # ✖
    "warn": "\u26a0",  # ⚠
    "check": "\u2194",  # ↔
    "sync": "\u2190",  # ←
    "right": "\u2192",  # →
    "dash": "\u2014",  # —
}

_ASCII_GLYPHS = {
    "ok": "OK",
    "err": "ERR",
    "warn": "WARN",
    "check": "<->",
    "sync": "<-",
    "right": "->",
    "dash": "-",
}

_UNICODE_PROBE = "\u2714\u2716\u26a0\u2194\u2190\u2192\u2014"


def stream_is_tty(stream: TextIO) -> bool:
    """Return True when ``stream`` reports itself as an interactive terminal."""
    isatty = getattr(stream, "isatty", None)
    if isatty is None:
        return False
    try:
        return bool(isatty())
    except Exception:
        return False


def stream_supports_unicode(stream: TextIO) -> bool:
    """Return True when every glyph envdock uses can be encoded on ``stream``."""
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        _UNICODE_PROBE.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return False
    return True


def _plural(count: int, singular: str, plural: str) -> str:
    return singular if count == 1 else plural


def _summary_sentence(errors: int, warnings: int) -> str:
    parts: list[str] = []
    if errors:
        parts.append(f"{errors} {_plural(errors, 'error', 'errors')}")
    if warnings:
        parts.append(f"{warnings} {_plural(warnings, 'warning', 'warnings')}")
    return ", ".join(parts)


class Reporter:
    """Render envdock output to text streams.

    Parameters
    ----------
    stream:
        Where reports go (``sys.stdout`` by default).
    error_stream:
        Where usage and unexpected errors go (``sys.stderr`` by default).
    color:
        ``None`` auto-detects (TTY stdout and no ``NO_COLOR``), ``True``
        forces ANSI colors, ``False`` disables them.
    unicode:
        ``None`` auto-detects from the stdout encoding, ``True`` forces the
        Unicode glyphs, ``False`` forces the ASCII fallback
        (``OK`` / ``ERR`` / ``WARN`` and ``<->`` style arrows).
    env:
        Environment mapping consulted for ``NO_COLOR`` (defaults to
        ``os.environ``).
    """

    def __init__(
        self,
        stream: TextIO | None = None,
        *,
        error_stream: TextIO | None = None,
        color: bool | None = None,
        unicode: bool | None = None,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.stream: TextIO = stream if stream is not None else sys.stdout
        self.error_stream: TextIO = (
            error_stream if error_stream is not None else sys.stderr
        )
        environment = os.environ if env is None else env
        if color is None:
            self.color = stream_is_tty(self.stream) and not environment.get("NO_COLOR")
        else:
            self.color = color
        if unicode is None:
            self.unicode = stream_supports_unicode(self.stream)
        else:
            self.unicode = unicode
        self._glyphs = _UNICODE_GLYPHS if self.unicode else _ASCII_GLYPHS

    # -- low level ---------------------------------------------------------

    def _style(self, text: str, *codes: str) -> str:
        if not self.color or not codes:
            return text
        return "".join(codes) + text + _RESET

    def _write(self, text: str = "") -> None:
        self.stream.write(text + "\n")

    def _write_error(self, text: str) -> None:
        self.error_stream.write(text + "\n")

    def blank(self) -> None:
        """Write an empty line to the report stream."""
        self._write()

    def usage_error(self, message: str) -> None:
        """Write a one-line usage or I/O error to the error stream."""
        self._write_error(f"envdock: error: {message}")

    # -- shared pieces -----------------------------------------------------

    def _header_line(
        self,
        command: str,
        env_display: str,
        example_display: str,
        arrow_key: str,
        *,
        scan_display: str | None = None,
    ) -> str:
        glyphs = self._glyphs
        brand = self._style("envdock", _BOLD)
        command_text = self._style(command, _BOLD, _CYAN)
        arrow = self._style(glyphs[arrow_key], _DIM)
        line = f"{brand}  {command_text}  {env_display} {arrow} {example_display}"
        if scan_display is not None:
            line += f"  {self._style(f'(scan: {scan_display})', _DIM)}"
        return line

    def _check_header_line(
        self,
        env_display: str,
        example_display: str,
        scan_display: str | None = None,
    ) -> str:
        return self._header_line(
            "check --scan" if scan_display is not None else "check",
            env_display,
            example_display,
            "check",
            scan_display=scan_display,
        )

    def _sync_header_line(
        self,
        env_display: str,
        example_display: str,
        *,
        dry_run: bool,
    ) -> str:
        command = "sync --dry-run" if dry_run else "sync"
        return self._header_line(command, env_display, example_display, "sync")

    def _finding_detail(self, finding: Finding) -> str:
        if finding.code == CODE_UNDOCUMENTED:
            parts: list[str] = []
            if finding.path:
                location = (
                    f"{finding.path}:{finding.line}"
                    if finding.line is not None
                    else finding.path
                )
                parts.append(self._style(location, _DIM))
            if finding.snippet:
                parts.append(self._style(f"({finding.snippet})", _DIM))
            return "  ".join(parts)
        return finding.message

    def _finding_line(
        self,
        finding: Finding,
        code_width: int,
        key_width: int,
        tag_color: str,
    ) -> str:
        code = self._style(finding.code.ljust(code_width), _BOLD, tag_color)
        key = self._style(finding.key.ljust(key_width), _BOLD)
        detail = self._finding_detail(finding)
        return f"  {code}  {key}  {detail}"

    # -- check output ------------------------------------------------------

    def check_report(
        self,
        findings: Sequence[Finding],
        *,
        env_display: str,
        example_display: str,
        scan_display: str | None = None,
        keys_checked: int,
    ) -> None:
        """Render the full ``envdock check`` report."""
        glyphs = self._glyphs
        self._write(
            self._check_header_line(env_display, example_display, scan_display)
        )
        self._write()

        errors = [f for f in findings if f.severity == SEVERITY_ERROR]
        warnings = [f for f in findings if f.severity == SEVERITY_WARNING]

        if not errors and not warnings:
            keys_word = _plural(keys_checked, "key", "keys")
            self._write(
                self._style(
                    f"{glyphs['ok']} All good {glyphs['dash']} {keys_checked} "
                    f"{keys_word} checked",
                    _GREEN,
                )
            )
            return

        code_width = max(len(f.code) for f in findings)
        key_width = max(len(f.key) for f in findings)

        if errors:
            self._write(
                self._style(
                    f"{glyphs['err']} Errors ({len(errors)})", _BOLD, _RED
                )
            )
            for finding in errors:
                self._write(self._finding_line(finding, code_width, key_width, _RED))

        if warnings:
            self._write(
                self._style(
                    f"{glyphs['warn']} Warnings ({len(warnings)})", _BOLD, _YELLOW
                )
            )
            for finding in warnings:
                self._write(
                    self._finding_line(finding, code_width, key_width, _YELLOW)
                )

        self._write()
        summary = _summary_sentence(len(errors), len(warnings))
        if errors:
            symbol = glyphs["err"]
            summary_color = _RED
        else:
            symbol = glyphs["warn"]
            summary_color = _YELLOW
        self._write(self._style(f"{symbol} {summary}", _BOLD, summary_color))

    # -- error blocks ------------------------------------------------------

    def error_block(
        self,
        location: str | None,
        message: str,
        *,
        hint: str | None = None,
    ) -> None:
        """Render a block such as a parse error or a refused sync."""
        header = f"{self._style('envdock', _BOLD)}  {self._style('error', _BOLD, _RED)}"
        if location:
            header += f"  {location}"
        self._write(header)
        self._write(f"  {message}")
        if hint:
            self._write(f"  {self._style('Hint:', _DIM)} {hint}")

    def file_error(self, message: str, *, hint: str | None = None) -> None:
        """Render a friendly file-level error block (no line number)."""
        self.error_block(None, message, hint=hint)

    # -- sync output -------------------------------------------------------

    def _write_key_list(self, keys: Sequence[str]) -> None:
        plus = self._style("+", _GREEN)
        for key in keys:
            self._write(f"  {plus} {key}=")

    def sync_clean(self, *, env_display: str, example_display: str) -> None:
        """Render the already-in-sync result."""
        glyphs = self._glyphs
        self._write(self._sync_header_line(env_display, example_display, dry_run=False))
        self._write()
        self._write(
            self._style(
                f"{glyphs['ok']} {env_display} is already in sync with "
                f"{example_display} {glyphs['dash']} nothing to append",
                _GREEN,
            )
        )

    def sync_dry_run(
        self,
        *,
        env_display: str,
        example_display: str,
        missing: Sequence[str],
        env_exists: bool,
    ) -> None:
        """Render the preview for ``envdock sync --dry-run``."""
        glyphs = self._glyphs
        count = len(missing)
        keys_word = _plural(count, "key", "keys")
        self._write(self._sync_header_line(env_display, example_display, dry_run=True))
        self._write()
        if env_exists:
            heading = f"Would append {count} {keys_word} to {env_display}:"
        else:
            heading = f"Would create {env_display} with {count} {keys_word}:"
        self._write(heading)
        self._write_key_list(missing)
        self._write()
        self._write(self._style(f"(dry run {glyphs['dash']} no files changed)", _DIM))

    def sync_prompt(
        self,
        *,
        env_display: str,
        example_display: str,
        missing: Sequence[str],
        env_exists: bool,
        backup_display: str,
    ) -> str:
        """Render the pre-confirmation screen and return the question text."""
        count = len(missing)
        keys_word = _plural(count, "key", "keys")
        self._write(self._sync_header_line(env_display, example_display, dry_run=False))
        self._write()
        if env_exists:
            self._write(f"Missing from {env_display} ({count}):")
            self._write_key_list(missing)
            self._write()
            return (
                f"Append {count} {keys_word} to {env_display}? "
                f"A backup will be saved to {backup_display} [y/N] "
            )
        self._write(
            f"{env_display} does not exist; it will be created with "
            f"{count} {keys_word}:"
        )
        self._write_key_list(missing)
        self._write()
        return f"Create {env_display} with {count} {keys_word}? [y/N] "

    def confirm(self, question: str, stdin: TextIO) -> bool:
        """Ask ``question`` on the report stream and read one answer line.

        Only ``y`` / ``yes`` (case-insensitive, surrounding whitespace ignored)
        confirm. End of input counts as "no".
        """
        self.stream.write(question)
        self.stream.flush()
        try:
            answer = stdin.readline()
        except EOFError:
            answer = ""
        if answer == "":
            self._write()
            return False
        return answer.strip().lower() in {"y", "yes"}

    def sync_aborted(self) -> None:
        """Render the cancellation notice."""
        self._write(f"Aborted {self._glyphs['dash']} no changes made.")

    def sync_success(
        self,
        *,
        env_display: str,
        appended_count: int,
        created: bool,
        backup_display: str | None,
    ) -> None:
        """Render the result lines after a successful sync write."""
        glyphs = self._glyphs
        keys_word = _plural(appended_count, "key", "keys")
        if created:
            lines = [
                f"{glyphs['ok']} Created {env_display} with {appended_count} {keys_word}"
            ]
        else:
            lines = []
            if backup_display:
                lines.append(
                    f"{glyphs['ok']} Backed up {env_display} {glyphs['right']} "
                    f"{backup_display}"
                )
            lines.append(
                f"{glyphs['ok']} Appended {appended_count} {keys_word} to {env_display}"
            )
        for line in lines:
            self._write(self._style(line, _GREEN))
