"""File-writing side of ``envdock sync``.

Pure helpers for computing which keys to add and applying them to disk.
Nothing here prompts, prints or exits; ``cli.py`` owns the interaction and
``reporter.py`` owns the wording.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .parser import ParsedEnv

_UNICODE_BOM = b"\xef\xbb\xbf"


@dataclass(frozen=True)
class SyncResult:
    """What :func:`apply_sync` did."""

    env_path: Path
    appended: tuple[str, ...]
    backup_path: Path | None
    created: bool


def missing_keys(example: ParsedEnv, actual: ParsedEnv | None) -> list[str]:
    """Return example keys absent from ``.env``, sorted alphabetically.

    When ``actual`` is ``None`` (the env file does not exist yet) every
    example key is missing.
    """
    existing = actual.to_map() if actual is not None else {}
    return sorted(key for key in example.to_map() if key not in existing)


def backup_path_for(env_path: Path) -> Path:
    """Return the backup path for ``env_path`` (``.env`` -> ``.env.bak``)."""
    env_path = Path(env_path)
    return env_path.with_name(env_path.name + ".bak")


def _placeholder_block(keys: Sequence[str], newline: str) -> str:
    return "".join(f"{key}={newline}" for key in keys)


def apply_sync(env_path: Path, keys: Sequence[str]) -> SyncResult:
    """Create or update ``env_path`` by appending ``KEY=`` placeholder lines.

    Existing bytes are never modified or reordered; new content is only
    appended. When the file exists, a backup is written to ``<name>.bak``
    (overwriting an older backup) before any change is made. Appended keys are
    separated from existing content by a single blank line and use the file's
    existing line endings. New files are written as UTF-8 with LF endings.
    """
    env_path = Path(env_path)
    ordered = tuple(keys)

    if not env_path.exists():
        data = _placeholder_block(ordered, "\n").encode("utf-8")
        with open(env_path, "xb") as handle:
            handle.write(data)
        return SyncResult(
            env_path=env_path,
            appended=ordered,
            backup_path=None,
            created=True,
        )

    raw = env_path.read_bytes()
    has_bom = raw.startswith(_UNICODE_BOM)
    body = raw[len(_UNICODE_BOM) :] if has_bom else raw
    text = body.decode("utf-8")

    newline = "\r\n" if "\r\n" in text else "\n"
    if text == "":
        separator = ""
    elif text.endswith(newline + newline):
        separator = ""
    elif text.endswith("\n"):
        separator = newline
    else:
        separator = newline + newline

    addition = (separator + _placeholder_block(ordered, newline)).encode("utf-8")
    backup_path = backup_path_for(env_path)
    if backup_path.is_dir():
        raise IsADirectoryError(f"backup path is a directory: {backup_path}")
    shutil.copy2(env_path, backup_path)
    with open(env_path, "ab") as handle:
        handle.write(addition)

    return SyncResult(
        env_path=env_path,
        appended=ordered,
        backup_path=backup_path,
        created=False,
    )
