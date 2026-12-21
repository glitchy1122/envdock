"""Validation logic: diff .env against .env.example and check @type hints.

Every function here is pure: it takes parsed data and returns findings. It
never prints, reads files or exits. Values from the env file are never echoed
in finding messages, so secrets cannot leak into reports.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable
from urllib.parse import urlsplit

from .parser import ParsedEnv

if TYPE_CHECKING:  # pragma: no cover - imported only for type checkers
    from .scanner import Reference

SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"

CODE_MISSING = "MISSING"
CODE_EMPTY = "EMPTY"
CODE_TYPE = "TYPE"
CODE_DUPLICATE = "DUPLICATE"
CODE_EXTRA = "EXTRA"
CODE_UNKNOWN_TYPE = "UNKNOWN_TYPE"
CODE_UNDOCUMENTED = "UNDOCUMENTED"

#: Findings are reported in this category order (errors first, then warnings).
CATEGORY_ORDER: tuple[str, ...] = (
    CODE_MISSING,
    CODE_EMPTY,
    CODE_TYPE,
    CODE_DUPLICATE,
    CODE_EXTRA,
    CODE_UNKNOWN_TYPE,
    CODE_UNDOCUMENTED,
)

#: ``@type:`` names understood by v1. Anything else is an UNKNOWN_TYPE warning.
KNOWN_TYPES = frozenset({"int", "url", "bool"})

_INT_RE = re.compile(r"-?[0-9]+")
_BOOL_VALUES = frozenset({"true", "false", "1", "0", "yes", "no", "on", "off"})


@dataclass(frozen=True)
class Finding:
    """One validation or scan result to display."""

    code: str
    severity: str
    key: str
    message: str = ""
    line: int | None = None
    path: str | None = None
    snippet: str | None = None


def is_empty_value(value: str) -> bool:
    """A value counts as empty when it is empty or only whitespace."""
    return value.strip() == ""


def _is_int(value: str) -> bool:
    return _INT_RE.fullmatch(value) is not None


def _is_bool(value: str) -> bool:
    return value.lower() in _BOOL_VALUES


def _is_url(value: str) -> bool:
    if not value or any(char.isspace() for char in value):
        return False
    try:
        parts = urlsplit(value)
        hostname = parts.hostname
        _ = parts.port  # raises ValueError for a malformed port
    except ValueError:
        return False
    scheme = (parts.scheme or "").lower()
    return scheme in {"http", "https"} and bool(parts.netloc) and bool(hostname)


_TYPE_CHECKS = {
    "int": _is_int,
    "url": _is_url,
    "bool": _is_bool,
}


def is_valid_type_value(type_name: str, value: str) -> bool:
    """Return True when ``value`` satisfies the named ``@type`` rule."""
    check = _TYPE_CHECKS.get(type_name)
    return check(value) if check is not None else False


def _finding_sort_key(finding: Finding) -> tuple[int, str, int, str, str]:
    category = (
        CATEGORY_ORDER.index(finding.code)
        if finding.code in CATEGORY_ORDER
        else len(CATEGORY_ORDER)
    )
    if finding.code == CODE_UNDOCUMENTED:
        return (
            category,
            finding.path or "",
            finding.line or 0,
            finding.key,
            finding.snippet or "",
        )
    return (
        category,
        finding.key,
        finding.line or 0,
        finding.message,
        finding.snippet or "",
    )


def sort_findings(findings: Iterable[Finding]) -> list[Finding]:
    """Return findings in canonical report order."""
    return sorted(findings, key=_finding_sort_key)


def validate(actual: ParsedEnv, example: ParsedEnv) -> list[Finding]:
    """Compare parsed ``.env`` (``actual``) against ``.env.example`` (``example``).

    Returns findings in canonical order: errors before warnings, categories in
    :data:`CATEGORY_ORDER`, keys alphabetical within a category.
    """
    findings: list[Finding] = []
    actual_map = actual.to_map()
    example_map = example.to_map()

    # MISSING: documented in the example but absent from .env.
    for key, entry in example_map.items():
        if key not in actual_map:
            findings.append(
                Finding(
                    code=CODE_MISSING,
                    severity=SEVERITY_ERROR,
                    key=key,
                    message="defined in .env.example, missing from .env",
                    line=entry.line,
                )
            )

    # EXTRA: present in .env but not documented in the example.
    for key, entry in actual_map.items():
        if key not in example_map:
            findings.append(
                Finding(
                    code=CODE_EXTRA,
                    severity=SEVERITY_WARNING,
                    key=key,
                    message="in .env, not documented in .env.example",
                    line=entry.line,
                )
            )

    # EMPTY, TYPE and UNKNOWN_TYPE for keys present in both files.
    for key, example_entry in example_map.items():
        actual_entry = actual_map.get(key)
        if actual_entry is None:
            continue
        example_is_empty = is_empty_value(example_entry.value)
        actual_is_empty = is_empty_value(actual_entry.value)

        if not example_is_empty and actual_is_empty:
            findings.append(
                Finding(
                    code=CODE_EMPTY,
                    severity=SEVERITY_ERROR,
                    key=key,
                    message="value is empty (example has a placeholder)",
                    line=actual_entry.line,
                )
            )

        for type_name in example.hints.get(key, ()):
            if type_name not in KNOWN_TYPES:
                findings.append(
                    Finding(
                        code=CODE_UNKNOWN_TYPE,
                        severity=SEVERITY_WARNING,
                        key=key,
                        message=f"unknown @type:{type_name} hint in .env.example",
                        line=example_entry.line,
                    )
                )
            elif (
                not example_is_empty
                and not actual_is_empty
                and not is_valid_type_value(type_name, actual_entry.value)
            ):
                findings.append(
                    Finding(
                        code=CODE_TYPE,
                        severity=SEVERITY_ERROR,
                        key=key,
                        message=f"expected {type_name}, got an invalid value",
                        line=actual_entry.line,
                    )
                )

    # DUPLICATE keys are errors in either file.
    for duplicate in actual.duplicates:
        findings.append(
            Finding(
                code=CODE_DUPLICATE,
                severity=SEVERITY_ERROR,
                key=duplicate.key,
                message=(
                    f"line {duplicate.duplicate_line} duplicates line "
                    f"{duplicate.first_line}"
                ),
                line=duplicate.duplicate_line,
            )
        )
    for duplicate in example.duplicates:
        findings.append(
            Finding(
                code=CODE_DUPLICATE,
                severity=SEVERITY_ERROR,
                key=duplicate.key,
                message=(
                    f"line {duplicate.duplicate_line} duplicates line "
                    f"{duplicate.first_line} in .env.example"
                ),
                line=duplicate.duplicate_line,
            )
        )

    return sort_findings(findings)


def undocumented_findings(
    references: Iterable["Reference"], example: ParsedEnv
) -> list[Finding]:
    """Turn scan references into UNDOCUMENTED warnings.

    Only keys absent from ``example`` are flagged. Every reference occurrence
    produces its own warning, ordered by path, line, key and snippet.
    """
    documented = example.to_map()
    findings: list[Finding] = []
    for reference in references:
        if reference.key in documented:
            continue
        findings.append(
            Finding(
                code=CODE_UNDOCUMENTED,
                severity=SEVERITY_WARNING,
                key=reference.key,
                message="not documented in .env.example",
                line=reference.line,
                path=reference.path,
                snippet=reference.pattern,
            )
        )
    return sort_findings(findings)
