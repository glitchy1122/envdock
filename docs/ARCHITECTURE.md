# envdock Architecture

This document explains how the code is organized, how data flows, and where to
make changes. For exact behavior see [`SPEC.md`](SPEC.md); for rationale see
[`DECISIONS.md`](DECISIONS.md).

## Design principles

1. **Zero runtime dependencies.** `envdock/` imports only the Python standard
   library (enforced by `tests/test_meta.py`).
2. **Pure core, thin shell.** `parser.py`, `validator.py`, `scanner.py` and
   the helpers in `sync.py` never print, never call `sys.exit`, and never
   prompt. They are plain functions over dataclasses and are unit-testable
   without a terminal.
3. **One place for output.** `reporter.py` produces every byte written to
   stdout/stderr. No other module formats user-facing text.
4. **One place for exit codes.** `cli.py` maps outcomes to exit codes
   (`0`, `1`, `2`, `130`).
5. **Deterministic output.** Sorting lives in the core modules so reports are
   stable across platforms.

## Module map

```text
                    ┌────────────────────────────────────────────┐
        argv ──────▶│ cli.py                                     │
                    │  normalize_argv → argparse → dispatch      │
                    └───────┬───────────────┬────────────────────┘
                            │               │
              ┌─────────────▼──┐     ┌──────▼──────────────┐
              │ parser.py      │     │ sync.py             │
              │ parse_text     │     │ missing_keys        │
              │ ParsedEnv      │     │ backup_path_for     │
              └───────┬────────┘     │ apply_sync          │
                      │              └──────▲──────────────┘
              ┌───────▼────────┐            │ keys to append
              │ validator.py   │            │
              │ validate       │            │
              │ undocumented_  │     ┌──────┴──────────────┐
              │ findings       │     │ scanner.py          │
              └───────┬────────┘     │ scan(root)          │
                      │              │ Reference           │
                      │ findings     └──────▲──────────────┘
                      ▼                     │ references
              ┌────────────────────────────┴──┐
              │ reporter.py                   │
              │ Reporter: headers, rows,      │
              │ prompts, colors, glyphs       │
              └───────────────────────────────┘
```

| Module | Responsibility | Purity |
| --- | --- | --- |
| `__init__.py` | `__version__ = "0.1.0"` | data |
| `__main__.py` | `raise SystemExit(main())` for `python -m envdock` | trivial |
| `parser.py` | Dotenv text → `ParsedEnv` (`entries`, `errors`, `duplicates`, `hints`). Regex + small scanners in `_parse_value`. | pure |
| `validator.py` | `validate(actual, example)` → sorted `Finding` list; `undocumented_findings(refs, example)`; type predicates; `sort_findings`. | pure |
| `scanner.py` | Walk a directory, regex-match env references, return sorted `Reference` objects with relative POSIX paths. | read-only I/O |
| `sync.py` | `missing_keys`, `backup_path_for`, `apply_sync` (create/append with backup, BOM/CRLF preservation). Never prompts/prints. | file I/O |
| `reporter.py` | `Reporter` class: all rendering, ANSI/unicode/ASCII decisions, confirmation prompt. | writes to injected streams |
| `cli.py` | `build_parser`, `normalize_argv`, `_run_check`, `_run_sync`, `main`. Reads files, orchestrates, decides exit codes, prefixes scan display paths. | orchestrates |

## Key data structures

```python
# parser.py
EnvEntry(key, value, line, exported)
ParseError(line, message, hint)
DuplicateKey(key, first_line, duplicate_line)
ParsedEnv(entries, errors, duplicates, hints)
    .to_map() -> dict[str, EnvEntry]        # last occurrence wins

# scanner.py
Reference(key, path, line, column, pattern)

# validator.py
Finding(code, severity, key, message="", line=None, path=None, snippet=None)

# sync.py
SyncResult(env_path, appended, backup_path, created)
```

`Finding.severity` is `"error"` or `"warning"`. Discovery codes are the string
constants `CODE_*` in `validator.py`; their report order is `CATEGORY_ORDER`.

## Data flow

### `envdock [check] ...`

1. `main` normalizes argv, parses arguments, builds a `Reporter` honoring
   `--no-color`, and calls `_run_check`.
2. `_run_check` validates usage (`--path` requires `--scan`, scan path must
   exist and be a directory) → exit `2` on failure.
3. `_load_parsed` reads `.env` then `.env.example` as bytes, decodes
   `utf-8-sig`, calls `parse_text`. Missing file / invalid UTF-8 → reporter
   error block → exit `1`.
4. Any parse errors from either file are printed as error blocks → exit `1`
   (duplicates are *not* parse errors; they are findings).
5. `validate(parsed_env, parsed_example)` returns sorted findings.
6. If `--scan`: `scan(root)` → rewrite each `Reference.path` with the display
   prefix (`_scan_display_prefix`) → `undocumented_findings(refs, example)`
   appended (already sorted after the check findings).
7. `keys_checked = len(set(actual_keys) | set(example_keys))`;
   `reporter.check_report(...)` renders output.
8. Exit `1` if any error finding or (`--strict` and any warning); else `0`.

### `envdock sync ...`

1. `_run_sync` loads `.env.example` first (fatal if missing/invalid).
2. If `.env` exists, loads it too.
3. `_issue_blocks` turns parse errors and duplicate keys into
   `(location, message, hint)` tuples, env first then example. If any →
   `_print_error_blocks` → exit `1`, no writes.
4. `missing_keys(example, env)`; empty → `reporter.sync_clean` → exit `0`.
5. `--dry-run` → `reporter.sync_dry_run` → exit `0`.
6. Without `--yes`: non-TTY stdin → usage error exit `2`; otherwise
   `reporter.sync_prompt` renders the list and returns the question, then
   `reporter.confirm(question, stdin)` reads stdin. `KeyboardInterrupt` →
   aborted + exit `130`; declined/EOF → aborted + exit `0`.
7. `apply_sync(env_path, missing)` writes backup + appends (or creates).
   `OSError` → usage error exit `2`.
8. `reporter.sync_success(...)` → exit `0`.

## `Reporter` design

`Reporter(stream=None, *, error_stream=None, color=None, unicode=None, env=None)`

- `color=None` → auto: `stream_is_tty(stream) and not env.get("NO_COLOR")`.
  `--no-color` is passed as `color=False`.
- `unicode=None` → auto: `stream_supports_unicode(stream)` probes whether the
  stream's encoding can encode `✔✖⚠↔←→—`. If not, `_ASCII_GLYPHS` replaces the
  symbols with `OK`, `ERR`, `WARN`, `<->`, `<-`, `->`, `-`.
- Rendering uses `_style(text, *ansi_codes)` which is a no-op when color is
  off, so colored and plain outputs strip to the same text. Padding is always
  applied to the unstyled text before wrapping with ANSI codes.
- Public methods:
  - `usage_error(message)` → stderr `envdock: error: ...`
  - `blank()`
  - `check_report(findings, env_display, example_display, scan_display, keys_checked)`
  - `error_block(location, message, hint=None)` / `file_error(message, hint=None)`
  - `sync_clean(...)`, `sync_dry_run(...)`, `sync_prompt(...) -> question`
  - `confirm(question, stdin) -> bool`
  - `sync_aborted()`, `sync_success(...)`
- Unit tests inject a `FakeStream` with controllable `isatty()` and `encoding`.

## Extension guide

### Add a new `@type:` rule

1. `validator.py`: add a predicate and register it in `_TYPE_CHECKS`; add the
   name to `KNOWN_TYPES` (remove the "unknown" behavior for that name).
2. `tests/test_validator.py`: valid/invalid value matrix, empty handling,
   message format.
3. `tests/test_cli.py`: one end-to-end pass/fail case if useful.
4. `README.md` (type table) and `docs/SPEC.md` (§5) — update both.
5. Add an example to a test fixture or README snippet.

### Add a scanner pattern or extension

1. `scanner.py`: add a `_ScanPattern` to `_PATTERNS` (capture group 1 must be
   the key; snippet template uses `{key}`), or add the suffix to
   `SCAN_EXTENSIONS`, or a dir to `SKIP_DIRS`.
2. `tests/test_scanner.py`: positive match, canonical snippet, word-boundary
   false positives, skipped cases.
3. `README.md` (scanning section) and `docs/SPEC.md` (§6).
4. `tests/test_cli.py` only if display/exit behavior changes.

### Add or change a CLI flag / subcommand

1. `cli.py`: `build_parser` and/or `normalize_argv`, then `_run_check` /
   `_run_sync`.
2. `reporter.py`: any new output text; keep layout rules from `SPEC.md` §9.
3. `tests/test_cli.py` (+ `tests/test_reporter.py` for layout): success,
   failure, exit codes, usage errors, help text.
4. `README.md` options table + synopsis, `docs/SPEC.md` §2/§8/§9, and update
   the dev skill if the contract changes.

### Change UI text or layout

- Edit only `reporter.py` (and headings/prefixes in `cli.py` only if data
  passed to reporter changes).
- Update mockups in `docs/SPEC.md` §9 **before** the code so code and docs
  stay in lockstep.
- Update `tests/test_reporter.py` exact-output expectations.
- ASCII fallback must remain cp1252/cp437 safe: no new non-ASCII characters
  outside `_UNICODE_GLYPHS`; add any new glyph to both tables and
  `_UNICODE_PROBE`.

### Change sync behavior

- Pure key computation/append logic → `sync.py`.
- Interaction/prompt/flow → `cli.py` + `reporter.py`.
- Tests: `tests/test_sync.py` (bytes-level), `tests/test_cli.py` (prompt,
  dry-run, refusals, backups).
- Keep the safety invariants: never overwrite existing bytes, backup before
  append, refuse broken files, dry-run never writes, non-TTY requires `--yes`.

## Testing strategy

- Stdlib `unittest`; run with `python -m unittest discover -s tests -v`.
- `cli.main(argv, stdin=..., stdout=..., stderr=..., env=...)` is injectable.
  Tests use temp directories, `FakeStdin` (controllable `isatty`, optional
  `KeyboardInterrupt`), and `FakeStream`/`TtyOut` (controllable `isatty` and
  `encoding`).
- CLI tests `chdir` into a temp dir (restored in `finally`) so default file
  names and messages are exercised realistically; output streams are separate
  from `cwd`.
- `contextlib.redirect_stdout/stderr` captures argparse's own help/error
  output inside `run_cli`.
- Windows safety: scanner paths are normalized to POSIX in `Reference.path`;
  tests avoid POSIX-only assumptions (e.g. backup-failure test uses a
  directory at the backup path rather than `chmod`).
- `tests/test_meta.py` guards version sync, entry point, Python floor and the
  stdlib-only rule.

## Packaging and release

- `pyproject.toml`: setuptools backend (`setuptools>=77` for PEP 639 license
  fields), PEP 621 metadata, no dependencies, console script
  `envdock = "envdock.cli:main"`, package list `["envdock"]`.
- Version is duplicated in `envdock/__init__.py` and `pyproject.toml`; the
  meta test keeps them equal. Bump both together.
- CI (`.github/workflows/ci.yml`): test matrix on Ubuntu + Windows across
  Python 3.11–3.14, then a `package` job that builds sdist/wheel and smoke
  tests the installed console script.
- `.gitattributes` forces LF in the repo and working trees; `.gitignore`
  excludes `.env*` (except `.env.example`), `*.bak`, caches and build output.
- Publishing: `.github/workflows/publish.yml` runs on published GitHub releases
  (and manual `workflow_dispatch`), builds sdist/wheel, smoke tests the wheel,
  and uploads via PyPI Trusted Publishing (OIDC, `pypi` environment, no API
  tokens). One-time setup: add a pending trusted publisher on PyPI for owner
  `glitchy1122`, repository `envdock`, workflow `publish.yml`, environment
  `pypi`. Release credentials remain the repository owner's responsibility.
