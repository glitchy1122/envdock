"""Scan source files for environment variable references.

The scanner is deliberately regex-based: one lightweight pass covers the
JS/TS and Python access patterns supported in v1 without executing or parsing
the scanned files. Known limitation: matches inside comments or string
literals are reported too.

This module performs read-only filesystem walking, never prints and never
exits.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Sequence

#: File extensions scanned by ``envdock check --scan``.
SCAN_EXTENSIONS = frozenset(
    {
        ".py",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".mjs",
        ".cjs",
        ".go",
        ".rb",
        ".php",
        ".java",
        ".rs",
        ".cs",
        ".vue",
        ".svelte",
    }
)

#: Directory names never descended into during a scan.
SKIP_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        "dist",
        "build",
        ".next",
    }
)

_KEY = r"[A-Za-z_][A-Za-z0-9_]*"
_JS_LEFT = r"(?<![\w$.])"
_PY_LEFT = r"(?<![\w.])"


@dataclass(frozen=True)
class Reference:
    """One environment variable reference found in source code."""

    key: str
    path: str
    line: int
    column: int
    pattern: str


@dataclass(frozen=True)
class _ScanPattern:
    regex: re.Pattern[str]
    template: str

    def snippet(self, key: str) -> str:
        return self.template.format(key=key)


_PATTERNS: tuple[_ScanPattern, ...] = (
    # JavaScript / TypeScript / Vue / Svelte
    _ScanPattern(
        re.compile(rf"{_JS_LEFT}process\.env\.({_KEY})"),
        "process.env.{key}",
    ),
    _ScanPattern(
        re.compile(rf"""{_JS_LEFT}process\.env\[\s*["']({_KEY})["']\s*\]"""),
        'process.env["{key}"]',
    ),
    _ScanPattern(
        re.compile(rf"{_JS_LEFT}import\.meta\.env\.({_KEY})"),
        "import.meta.env.{key}",
    ),
    _ScanPattern(
        re.compile(rf"""{_JS_LEFT}import\.meta\.env\[\s*["']({_KEY})["']\s*\]"""),
        'import.meta.env["{key}"]',
    ),
    # Python
    _ScanPattern(
        re.compile(rf"""{_PY_LEFT}os\.getenv\(\s*["']({_KEY})["']\s*(?=[,)])"""),
        'os.getenv("{key}")',
    ),
    _ScanPattern(
        re.compile(
            rf"""{_PY_LEFT}os\.environ\.get\(\s*["']({_KEY})["']\s*(?=[,)])"""
        ),
        'os.environ.get("{key}")',
    ),
    _ScanPattern(
        re.compile(rf"""{_PY_LEFT}os\.environ\[\s*["']({_KEY})["']\s*\]"""),
        'os.environ["{key}"]',
    ),
)


def _iter_source_files(
    root: Path,
    skip_dirs: frozenset[str],
    extensions: frozenset[str],
) -> Iterator[Path]:
    """Yield candidate source files under ``root`` in a stable order."""
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames[:] = sorted(name for name in dirnames if name not in skip_dirs)
        for filename in sorted(filenames):
            if filename.startswith(".env"):
                continue
            path = Path(dirpath) / filename
            if path.suffix.lower() not in extensions:
                continue
            yield path


def scan_text(text: str, rel_path: str) -> list[Reference]:
    """Extract env references from ``text`` that came from ``rel_path``."""
    references: list[Reference] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        for scan_pattern in _PATTERNS:
            for match in scan_pattern.regex.finditer(line):
                key = match.group(1)
                references.append(
                    Reference(
                        key=key,
                        path=rel_path,
                        line=line_number,
                        column=match.start(),
                        pattern=scan_pattern.snippet(key),
                    )
                )
    references.sort(key=lambda ref: (ref.line, ref.column, ref.key, ref.pattern))
    return references


def scan(
    root: Path,
    *,
    skip_dirs: frozenset[str] = SKIP_DIRS,
    extensions: frozenset[str] = SCAN_EXTENSIONS,
) -> list[Reference]:
    """Walk ``root`` and return every env reference found, sorted.

    Results are ordered by relative POSIX path, line, column, key and pattern.
    Files that cannot be read are skipped silently; undecodable bytes are
    replaced so ASCII patterns still match.
    """
    root = Path(root)
    references: list[Reference] = []
    for path in _iter_source_files(root, skip_dirs, extensions):
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        text = raw.decode("utf-8", errors="replace")
        rel_path = path.relative_to(root).as_posix()
        references.extend(scan_text(text, rel_path))
    references.sort(key=lambda ref: (ref.path, ref.line, ref.column, ref.key, ref.pattern))
    return references
