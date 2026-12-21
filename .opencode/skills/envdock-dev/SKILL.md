---
name: envdock Development
description: Use when working on the envdock repository — adding or changing features, fixing bugs, editing the parser, validator, scanner, reporter, or CLI, writing tests, updating docs, or releasing. Contains the locked v1 contract, module boundaries, conventions, and definition of done for any AI or human contributor.
---

# envdock Development

Before changing anything, read the repo's own docs (created with the project):

1. `AGENTS.md` — repo map, commands, conventions
2. `docs/SPEC.md` — authoritative locked behavior contract
3. `docs/ARCHITECTURE.md` — module boundaries and data flow
4. `docs/DECISIONS.md` — decision log (why things are the way they are)

If code and docs disagree, stop and surface the conflict to the repository owner. Do not silently pick a side.

## Locked v1 contract (never change silently)

- **Name:** `envdock` everywhere — PyPI package, CLI command, Python import package.
- **Runtime:** Python 3.11+, **stdlib only** (`argparse`, `pathlib`, `re`, `shutil`, `urllib.parse`, `unittest`, …). No third-party imports under `envdock/`, no runtime dependencies in `pyproject.toml`.
- **Subcommands:**
  - `envdock` (no subcommand) = `check`; top-level check flags (`--scan`, `--strict`, `--path`, `--env-file`, `--example-file`, `--no-color`) work without typing `check`.
  - `envdock check [--scan] [--strict] [--path DIR] [--env-file PATH] [--example-file PATH] [--no-color]`
  - `envdock sync [--yes] [--dry-run] [--env-file PATH] [--example-file PATH] [--no-color]`
  - Sync-only flags (`--yes`, `--dry-run`) at top level are a usage error (exit 2) naming the flag.
  - Check-only flags (`--scan`, `--strict`, `--path`) on `sync` and sync-only flags on `check` are argparse errors (exit 2). Subcommands must come first.
  - `--path` without `--scan` is a usage error (exit 2). `--path` must exist and be a directory (exit 2 otherwise).
  - `--version` prints `envdock <version>` at root, after `check`, and after `sync`.
- **Defaults:** files `.env` and `.env.example` in the current directory; `--path` defaults to `.`.
- **Parser:** `KEY=VALUE`, `export KEY=VALUE`, single/double quotes, inline `#` comments only at line start or after whitespace and outside quotes, blank lines. Quotes are special only at the start of a value. Escapes in double quotes (`\n \t \r \\ \" \'`; unknown escapes kept verbatim); single quotes literal. No variable expansion. No multiline values in v1 — an unclosed quote is a parse error with the line number. Trailing junk after a closing quote is a parse error. UTF-8 with optional BOM. Duplicate keys = error (last occurrence wins for value checks and its hint block).
- **Empty value:** `KEY=`, whitespace-only, `""`, `''` all count as empty (`value.strip() == ""`). Empty in `.env` is an error only when `.env.example` has a non-empty placeholder.
- **Types:** only `int`, `url`, `bool` in v1. `bool` accepts `true/false`, `1/0`, `yes/no`, `on/off` (case-insensitive). `int` = optional leading `-` + ASCII digits. `url` = `http://` or `https://` with non-empty host, no whitespace, valid port. Unknown `@type:` = warning (even when the example value is empty). Hints live only in `.env.example`, in the contiguous comment block directly above the key (blank line breaks it; same-line hints ignored; multiple hints all apply). Value type checks are skipped when the example value is empty or the actual value is empty.
- **Severities:** errors = MISSING, EMPTY, TYPE, DUPLICATE; warnings = EXTRA, UNKNOWN_TYPE, UNDOCUMENTED (scan). `--strict` promotes every warning to exit 1.
- **Ordering:** errors before warnings; categories `MISSING, EMPTY, TYPE, DUPLICATE, EXTRA, UNKNOWN_TYPE, UNDOCUMENTED`; alphabetical by key within a category; scan findings sorted by path, line, key, snippet.
- **Scan (`--scan`):** fixed extension list, skips `.git`, `node_modules`, `.venv`, `venv`, `__pycache__`, `dist`, `build`, `.next`, and `.env*` files. Detects `process.env.KEY`, `process.env["KEY"]`, `import.meta.env.KEY`, `import.meta.env["KEY"]`, `os.getenv("KEY")`, `os.environ["KEY"]`, `os.environ.get("KEY")`. Dynamic indexing is ignored. Flags only keys absent from `.env.example` (warning, UNDOCUMENTED). Report paths are POSIX and prefixed with the `--path` display value.
- **Sync:** appends missing example keys to `.env` alphabetically as literal `KEY=` (never copies example values). Never overwrites or reorders existing content. Creates `.env` if missing (UTF-8, LF, no BOM, no backup). Refuses to run (exit 1, no writes, no backup) when `.env` or `.env.example` has a parse error or duplicate keys. Prompt `[y/N]` unless `--yes`; only `y`/`yes` confirms; decline or EOF prints `Aborted — no changes made.` and exits 0; non-TTY stdin without `--yes` is a usage error (exit 2, stderr, nothing on stdout); Ctrl-C aborts with exit 130 and no changes. Writes `<env-file>.bak` (overwritten each run, skipped when `.env` did not exist) before modifying. `--dry-run` previews only — no prompt, no backup, no write; `--dry-run` wins over `--yes`. Preserves CRLF/LF and BOM; separates the appended block by exactly one blank line without changing existing bytes. Sync exits 0 when the file was updated, already in sync, or the prompt was declined.
- **Exit codes:** 0 = no errors (warnings allowed unless `--strict`), 1 = validation errors / strict warnings / refused sync / parse errors / missing files / invalid UTF-8, 2 = CLI usage error, invalid `--path`, non-TTY `sync` without `--yes`, unexpected OS/IO error, 130 = Ctrl-C at the sync prompt.
- **Behavior details:** missing `.env` or `.env.example` = friendly error block, exit 1. Reports and friendly error blocks go to stdout; usage and unexpected I/O errors go to stderr as `envdock: error: <message>`. Values from `.env` are **never** echoed. `NO_COLOR` (non-empty) and non-TTY disable color; `--no-color` always wins. Auto-detect version with `--version`.

## Module boundaries

| Module | Owns | Must NOT |
| --- | --- | --- |
| `cli.py` | argparse wiring, argv normalization, orchestration, exit codes, scan display prefixes | print report lines directly, parse files |
| `parser.py` | pure `.env` text → entries + hints + duplicates + parse errors (with line numbers) | print, call `sys.exit`, touch stdout |
| `validator.py` | diff `.env` vs `.env.example`, `@type` checks, findings model, ordering, scan→finding conversion | print, read files directly, call `sys.exit` |
| `scanner.py` | walk source tree, extract key references (path + line + column + canonical snippet) | print, call `sys.exit` |
| `sync.py` | `missing_keys`, `backup_path_for`, `apply_sync` (create/append with backup, BOM/CRLF preservation) | print, prompt, call `sys.exit` |
| `reporter.py` | **all** terminal output, color/symbol decisions, ASCII fallback, sync prompt, confirmation read | make validation decisions |
| `__main__.py` | `python -m envdock` entry | anything else |

Sync file writing lives in `sync.py` and never prompts; the prompt/preview/success text belongs in `reporter.py`; orchestration + exit code in `cli.py`.

## Non-negotiables

- **Output goes through `reporter.py` only.** Colors: ANSI only when stdout is a TTY, `NO_COLOR` unset/empty, and `--no-color` absent. Unicode glyphs `✔ ✖ ⚠ ↔ ← → —` only when stdout encoding can encode all of them; otherwise ASCII `OK`, `ERR`, `WARN`, `<->`, `<-`, `->`, `-`. (The dev machine's Windows console is cp1252.) Do not add non-ASCII characters outside the glyph tables.
- **Safety:** never print values from `.env` (type errors say `expected <type>, got an invalid value`; show key names, expected types, line numbers, and paths only). Never overwrite existing `.env` values. Never write when `--dry-run` or when the user declines or input is EOF.
- **Purity:** parser, validator, and scanner are pure (scanner does read-only walking) and unit-testable without a terminal, filesystem side effects, or `sys.exit`; `sync.py` only performs the requested file write.
- **Tests:** stdlib `unittest` only. Every behavior, edge case, message, and exit code in `docs/SPEC.md` needs a test in `tests/`. Run with `python -m unittest discover -s tests -v`. Tests must pass on Windows and Linux (no POSIX-only assumptions such as `chmod`; mock TTY/encoding where needed).

## How to add things

- **New `@type:` rule:** implement check + register in `validator.py` (`_TYPE_CHECKS`, `KNOWN_TYPES`), add tests, add a row to the README type table, and update `docs/SPEC.md` §5.
- **New scanner pattern or extension:** extend `scanner.py` tables/regexes, add tests, update README + `docs/SPEC.md` §6.
- **New flag / subcommand:** wire in `cli.py`, add output in `reporter.py`, add specs/tests/README, update this skill if it changes the locked contract.
- **UI text or layout change:** edit `reporter.py`, keep the mockups in `docs/SPEC.md` §9 in sync, add/adjust reporter tests (and CLI tests where exact text matters).
- **Sync writing change:** `sync.py` + byte-level tests in `tests/test_sync.py`; interaction changes in `cli.py`/`reporter.py`.
- **Spec change:** update `docs/SPEC.md` first, log the reason in `docs/DECISIONS.md`, then code + tests + README + this skill.

## Definition of done

1. `python -m unittest discover -s tests -v` passes.
2. `python -m envdock --version` prints `envdock <version>`; changed commands behave exactly as documented in `docs/SPEC.md`.
3. `README.md`, `docs/SPEC.md`, `docs/DECISIONS.md`, `docs/ARCHITECTURE.md` and this skill updated if behavior/UI changed.
4. No new runtime dependencies; `envdock/` imports stdlib only (`tests/test_meta.py` guards this).
5. Exit-code table still holds; no secret values printed.
6. `git status` shows no `.env`, `.env.bak`, caches, or build artifacts.

## Release facts

- PyPI name `envdock` was unclaimed as of 2026-12-21 — recheck `https://pypi.org/pypi/envdock/json` before publishing.
- `gh` is installed on the dev machine but **not logged in**; pushing/publishing needs `gh auth login` first.
- Local dev machine: Windows, Python 3.14.10 (target is ≥3.11), git present, no uv/pipx/pytest/ruff — use `python -m pip install -e .` and stdlib `unittest`.
- Version lives in both `envdock/__init__.py` and `pyproject.toml`; bump both together.
- Git history stays under the repository owner's identity only — no co-author trailers or tool attributions.
