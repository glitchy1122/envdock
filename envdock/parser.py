"""Pure parser for dotenv files.

Turns ``.env`` text into structured entries, ``@type`` hint comments and parse
errors. This module performs no I/O, never prints and never exits, which keeps
it trivial to test and reuse.

Grammar (v1)::

    file        := line*
    line        := blank | comment | assignment
    blank       := ws*
    comment     := ws* '#' text
    assignment  := ws* ['export' ws+] KEY ws* '=' value
    KEY         := [A-Za-z_][A-Za-z0-9_]*
    value       := quoted | unquoted
    quoted      := "'" raw-text "'" (ws* comment?)      # no escapes, literal
                 | '"' escaped-text '"' (ws* comment?)  # \\n \\t \\r \\\\ \\" \\'
    unquoted    := text-without-comment                 # trimmed, '#' comments
                                                        # only after whitespace
    comment     := '#' text

Multiline quoted values are not supported in v1: a quote that starts a value
and does not close on the same line is reported as a parse error on that line.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

KEY_PATTERN = r"[A-Za-z_][A-Za-z0-9_]*"

_ASSIGNMENT_RE = re.compile(
    rf"^\s*(?:(?P<export>export)\s+)?(?P<key>{KEY_PATTERN})\s*=(?P<raw>.*)$"
)
_TYPE_HINT_RE = re.compile(r"@type:\s*([A-Za-z0-9_-]+)")

_ESCAPES = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "\\": "\\",
    '"': '"',
    "'": "'",
}


@dataclass(frozen=True)
class ParseError:
    """A syntax problem tied to a 1-based line number."""

    line: int
    message: str
    hint: str | None = None


@dataclass(frozen=True)
class DuplicateKey:
    """A key that appeared again later in the same file."""

    key: str
    first_line: int
    duplicate_line: int


@dataclass(frozen=True)
class EnvEntry:
    """One parsed ``KEY=VALUE`` assignment."""

    key: str
    value: str
    line: int
    exported: bool = False


@dataclass
class ParsedEnv:
    """Everything :func:`parse_text` learned about one dotenv file."""

    entries: list[EnvEntry] = field(default_factory=list)
    errors: list[ParseError] = field(default_factory=list)
    duplicates: list[DuplicateKey] = field(default_factory=list)
    hints: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def to_map(self) -> dict[str, EnvEntry]:
        """Return entries keyed by name; the last occurrence wins."""
        result: dict[str, EnvEntry] = {}
        for entry in self.entries:
            result[entry.key] = entry
        return result


def _closing_quote_index(raw: str, quote: str) -> int | None:
    """Find the closing quote in ``raw`` (which starts with ``quote``)."""
    index = 1
    length = len(raw)
    while index < length:
        char = raw[index]
        if quote == '"' and char == "\\":
            index += 2
            continue
        if char == quote:
            return index
        index += 1
    return None


def _decode_quoted(body: str, quote: str) -> str:
    """Decode the body between the quotes.

    Single-quoted values are literal. Double-quoted values understand the
    escapes in ``_ESCAPES``; any other backslash sequence is kept verbatim.
    """
    if quote == "'":
        return body
    result: list[str] = []
    index = 0
    length = len(body)
    while index < length:
        char = body[index]
        if char == "\\" and index + 1 < length:
            following = body[index + 1]
            if following in _ESCAPES:
                result.append(_ESCAPES[following])
            else:
                result.append("\\" + following)
            index += 2
        else:
            result.append(char)
            index += 1
    return "".join(result)


def _strip_inline_comment(raw: str) -> str:
    """Drop a ``#`` comment that starts the value or follows whitespace."""
    for index, char in enumerate(raw):
        if char == "#" and (index == 0 or raw[index - 1].isspace()):
            return raw[:index]
    return raw


def _parse_value(raw: str, line: int) -> tuple[str | None, ParseError | None]:
    """Parse the text after ``=``. Returns ``(value, error)``."""
    stripped = raw.strip()
    if stripped[:1] in ("'", '"'):
        quote = stripped[0]
        closing = _closing_quote_index(stripped, quote)
        if closing is None:
            return None, ParseError(
                line=line,
                message="Unclosed quote - multiline values are not supported in v1.",
                hint="Close the quote on the same line.",
            )
        rest = stripped[closing + 1 :].lstrip()
        if rest and not rest.startswith("#"):
            return None, ParseError(
                line=line,
                message="Unexpected characters after the closing quote.",
                hint="Only a comment may follow a closing quote.",
            )
        return _decode_quoted(stripped[1:closing], quote), None
    return _strip_inline_comment(raw).strip(), None


def _extract_type_hints(comment_lines: list[str]) -> tuple[str, ...]:
    """Collect ``@type:<name>`` tokens from a contiguous comment block."""
    hints: list[str] = []
    for line in comment_lines:
        for match in _TYPE_HINT_RE.finditer(line):
            token = match.group(1)
            if token not in hints:
                hints.append(token)
    return tuple(hints)


def parse_text(text: str) -> ParsedEnv:
    """Parse dotenv ``text`` into a :class:`ParsedEnv`.

    Never raises for malformed content; problems are collected in
    ``ParsedEnv.errors`` so callers can report every issue at once.
    """
    parsed = ParsedEnv()
    if text.startswith("\ufeff"):
        text = text[1:]

    pending_comments: list[str] = []
    first_lines: dict[str, int] = {}

    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            pending_comments.clear()
            continue
        if stripped.startswith("#"):
            pending_comments.append(stripped)
            continue

        comment_block = pending_comments
        pending_comments = []

        match = _ASSIGNMENT_RE.match(line)
        if match is None:
            parsed.errors.append(
                ParseError(
                    line=line_number,
                    message="Invalid line - expected KEY=VALUE.",
                    hint=(
                        "Keys must start with a letter or underscore and contain "
                        "only letters, digits and underscores."
                    ),
                )
            )
            continue

        key = match.group("key")
        exported = match.group("export") is not None
        value, error = _parse_value(match.group("raw"), line_number)
        if error is not None:
            parsed.errors.append(error)
            continue
        assert value is not None

        parsed.entries.append(
            EnvEntry(key=key, value=value, line=line_number, exported=exported)
        )

        if key in first_lines:
            parsed.duplicates.append(
                DuplicateKey(
                    key=key,
                    first_line=first_lines[key],
                    duplicate_line=line_number,
                )
            )
        else:
            first_lines[key] = line_number

        # The last assignment of a key wins, including its hint block.
        parsed.hints[key] = _extract_type_hints(comment_block)

    return parsed
