# AGENTS.md

Guide for anyone — human or coding agent — changing the `envdock` repository.

## Read first

1. [`docs/SPEC.md`](docs/SPEC.md) — authoritative behavior contract.
2. [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — module map, data flow,
   extension guide, testing strategy.
3. [`docs/DECISIONS.md`](docs/DECISIONS.md) — why things are the way they are.

If code, tests, and SPEC disagree, stop and surface the conflict to the
repository owner before changing behavior. Do not silently pick a side.

The project skill `.opencode/skills/envdock-dev/SKILL.md` carries the same rules
in compact form for contributors using agent tooling. Keep it in sync when the
contract changes.

## Commands

```bash
# Run the whole test suite (stdlib unittest only; works on Windows and Linux)
python -m unittest discover -s tests -v

# Run from a checkout without installing
python -m envdock --help
python -m envdock --version
python -m envdock check
python -m envdock check --scan
python -m envdock sync --dry-run

# Install in editable mode (if you want the `envdock` console script)
python -m pip install -e .
```

There are no runtime or dev dependencies. Do not add `pytest`, `click`,
`python-dotenv`, `rich`, `colorama`, etc.

## Repository map

```text
envdock/
├── envdock/
│   ├── __init__.py     # __version__ (must equal pyproject version)
│   ├── __main__.py     # python -m envdock entry
│   ├── cli.py          # argparse, argv normalization, orchestration, exit codes
│   ├── parser.py       # pure dotenv parser (+ hints, duplicates, parse errors)
│   ├── validator.py    # pure diff + @type checks + findings + ordering
│   ├── scanner.py      # regex scanner for source references
│   ├── sync.py         # backup + append writer (no prompts, no printing)
│   └── reporter.py     # ALL terminal output (colors, glyphs, prompts, errors)
├── tests/              # one module per area + CLI end-to-end + meta guards
├── docs/               # SPEC, ARCHITECTURE, DECISIONS
├── .github/workflows/  # CI (tests on 3.11-3.14, Linux + Windows, build job)
├── .opencode/skills/   # project skill for coding agents
├── pyproject.toml
├── README.md
└── LICENSE             # MIT, Copyright (c) 2026 Glitch
```

## Non-negotiable rules

1. **Zero runtime dependencies.** `envdock/` imports only the Python standard
   library. `tests/test_meta.py` fails otherwise. Target Python 3.11+ syntax
   (no 3.12+ only features such as PEP 695 `type` aliases or `type` statements).
2. **Output only through `Reporter`.** No `print()`, `sys.stdout.write`, or
   `sys.stderr.write` in `parser.py`, `validator.py`, `scanner.py`, `sync.py`,
   or outside `Reporter` methods in `cli.py`.
3. **Exit codes only in `cli.py`.** Core modules never call `sys.exit` or raise
   for user-facing validation problems.
   - `0` ok / warnings allowed, `1` validation or parse errors / strict warnings
     / refused sync / missing or undecodable files, `2` usage or unexpected I/O
     errors, `130` Ctrl+C at the sync prompt.
4. **Pure core.** `parser.py`, `validator.py`, `scanner.py` are pure (scanner
   does read-only walking); `sync.py` only does the requested file write. This
   keeps them unit-testable without a terminal.
5. **Never print values from `.env`.** Finding messages carry key names, expected
   types, line numbers, and paths only.
6. **Sync is append-only and safe.** Never overwrite or reorder existing `.env`
   bytes. Backup before append. Refuse when either file has parse errors or
   duplicate keys. `--dry-run` never prompts, backs up, or writes. Non-TTY stdin
   without `--yes` is a usage error (never hang). Ctrl+C leaves files untouched.
7. **Output must stay Windows-safe.** Colors only on TTY + no `NO_COLOR` +
   no `--no-color`. Unicode glyphs only when the stream encoding can encode all
   of `✔✖⚠↔←→—`; otherwise ASCII `OK`/`ERR`/`WARN`, `<->`, `<-`, `->`, `-`.
   No new non-ASCII characters outside the glyph tables.
8. **Docs are part of the change.** Behavior change → `docs/SPEC.md` first,
   rationale in `docs/DECISIONS.md`, README updates, tests, and the skill if it
   affects the locked contract.
9. **Tests are stdlib `unittest`.** Every behavior, edge case, message, and
   exit code in `docs/SPEC.md` should have a test. Tests must pass on Windows
   and Linux (avoid POSIX-only assumptions such as `chmod`).
10. **Repo hygiene.** Never commit `.env`, `.env.bak`, real secrets, caches,
    or build artifacts. Fixtures must use obviously fake values. The repo is
    LF-normalized by `.gitattributes`.

## Where to make common changes

| Change | Files |
| --- | --- |
| New `@type:` rule | `validator.py` (`_TYPE_CHECKS`, `KNOWN_TYPES`), `tests/test_validator.py`, `README.md`, `docs/SPEC.md` §5 |
| New scanner pattern/extension/skip dir | `scanner.py` (`_PATTERNS` / `SCAN_EXTENSIONS` / `SKIP_DIRS`), `tests/test_scanner.py`, `README.md`, `docs/SPEC.md` §6 |
| New flag or subcommand | `cli.py` (`build_parser`, `normalize_argv`, `_run_check`/`_run_sync`), `reporter.py`, `tests/test_cli.py`, `tests/test_reporter.py`, `README.md`, `docs/SPEC.md` §2 |
| UI text/layout | `reporter.py` only, then mockups in `docs/SPEC.md` §9 and `tests/test_reporter.py` (+ `tests/test_cli.py` where exact text matters) |
| Sync writing | `sync.py` (+ `tests/test_sync.py` at byte level); interaction changes in `cli.py`/`reporter.py` |
| Version bump | `envdock/__init__.py` and `pyproject.toml` together (`tests/test_meta.py` enforces) |

## Definition of done

1. `python -m unittest discover -s tests -v` passes with no failures or errors.
2. `python -m envdock --version` prints `envdock <version>`.
3. Changed commands behave exactly as documented in `docs/SPEC.md`.
4. README, SPEC, DECISIONS, ARCHITECTURE and the project skill updated if
   behavior, UI, flags, or contracts changed.
5. No new runtime dependencies; stdlib-only check still passes.
6. No secret values are echoed in any new output.
7. `git status` shows no `.env`, `.env.bak`, caches, or build artifacts.

## Release checklist (owner only)

1. Re-check PyPI name availability (`https://pypi.org/pypi/envdock/json`).
2. Bump version in `envdock/__init__.py` and `pyproject.toml`.
3. Run tests locally and let CI pass on all matrix entries.
4. Commit, tag (`git tag vX.Y.Z`), push the tag, and publish a GitHub Release.
   Publishing the release runs `.github/workflows/publish.yml`, which builds
   sdist/wheel, smoke tests the wheel, and uploads to PyPI via Trusted
   Publishing (OIDC). No API tokens are stored.
5. One-time PyPI setup: add a pending Trusted Publisher on PyPI with owner
   `glitchy1122`, repository `envdock`, workflow `publish.yml`, environment
   `pypi`. The GitHub repo also needs a `pypi` environment (created
   automatically on first run, or add it under Settings -> Environments).
6. Git history and contributors stay under the repository owner's identity only;
   do not add co-author trailers or tool attributions (see D24).
