# envdock

[![CI](https://github.com/glitchy1122/envdock/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/glitchy1122/envdock/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen)
![License](https://img.shields.io/badge/license-MIT-green)

A zero-dependency `.env` validator and sync CLI.

`envdock` compares your real `.env` against `.env.example`, validates inline
`@type:` schema hints, optionally scans your source code for env vars that are
used but never documented, and can safely append missing keys to `.env` without
touching a single existing value.

![envdock demo: check --scan and sync --dry-run](https://raw.githubusercontent.com/glitchy1122/envdock/main/docs/demo.gif)

- **Zero dependencies** — Python 3.11+ standard library only.
- **Strict parser** — quotes, escapes, inline comments, `export` prefix, BOM,
  CRLF, duplicate detection, and clear parse errors with line numbers.
- **Schema hints** — `# @type:int`, `# @type:url`, `# @type:bool` right in
  `.env.example`.
- **Codebase scanner** — `--scan` finds `process.env.*`, `import.meta.env.*`
  and Python `os.getenv` / `os.environ` references missing from `.env.example`.
- **Safe sync** — confirmation prompt, `.env.bak` backup, `--dry-run`, and
  refusal to touch a broken or duplicate-keyed file.
- **Terminal-aware output** — colors on TTYs, respects `NO_COLOR` and
  `--no-color`, and falls back to ASCII (`OK` / `ERR` / `WARN`) on legacy
  Windows code pages such as cp1252.

## Requirements

- Python 3.11 or newer.
- Nothing else. No runtime dependencies.

## Installation

Once published on PyPI:

```bash
pipx install envdock
# or
uvx envdock --help
# or
pip install envdock
```

Install straight from this repository today:

```bash
pipx install git+https://github.com/glitchy1122/envdock.git
# or, from a clone
pip install -e .
```

## Quick start

Given `.env.example`:

```dotenv
# @type:int
PORT=3000
# @type:url
API_URL=https://example.com
# @type:bool
DEBUG=false
DATABASE_URL=postgres://user:pass@localhost:5432/app
API_KEY=changeme
```

and `.env`:

```dotenv
PORT=abc
API_URL=not-a-url
DEBUG=maybe
API_KEY=
OLD_FLAG=1
```

Run `envdock`:

```text
envdock  check  .env ↔ .env.example

✖ Errors (5)
  MISSING  DATABASE_URL  defined in .env.example, missing from .env
  EMPTY    API_KEY       value is empty (example has a placeholder)
  TYPE     API_URL       expected url, got an invalid value
  TYPE     DEBUG         expected bool, got an invalid value
  TYPE     PORT          expected int, got an invalid value
⚠ Warnings (1)
  EXTRA    OLD_FLAG      in .env, not documented in .env.example

✖ 5 errors, 1 warning
```


Exit code: `1`.

Fix `.env`, then append whatever is still missing with `envdock sync`:

```text
envdock  sync  .env ← .env.example

Missing from .env (1):
  + DATABASE_URL=

Append 1 key to .env? A backup will be saved to .env.bak [y/N]
```

Answer `y`, and `envdock` backs up `.env` to `.env.bak` and appends
`DATABASE_URL=` as an empty placeholder while leaving every existing line
untouched.

## Commands

### `envdock check` (default)

```text
envdock [check] [--scan] [--strict] [--path DIR]
                     [--env-file PATH] [--example-file PATH] [--no-color]
```

Compares `.env` with `.env.example`, validates `@type:` hints, and reports
findings. Running `envdock` with no subcommand runs `check`, so bare flags like
`envdock --scan` work too.

| Option | Description |
| --- | --- |
| `--scan` | Also scan source files for env var references missing from `.env.example`. |
| `--strict` | Treat warnings as failures (exit `1`). |
| `--path DIR` | Source directory to scan. Requires `--scan`. Default: `.` |
| `--env-file PATH` | Env file to validate. Default: `.env` |
| `--example-file PATH` | Example file to compare against. Default: `.env.example` |
| `--no-color` | Disable ANSI colors. |

### `envdock sync`

```text
envdock sync [--yes] [--dry-run] [--env-file PATH]
             [--example-file PATH] [--no-color]
```

Appends missing keys from `.env.example` to `.env` as empty `KEY=` placeholders.
Existing values are never overwritten or reordered.

| Option | Description |
| --- | --- |
| `--yes` | Skip the confirmation prompt. Required when stdin is not a TTY. |
| `--dry-run` | Preview what would be added. No prompt, no backup, no writes. |
| `--env-file PATH` | Env file to update. Default: `.env` |
| `--example-file PATH` | Example file to read keys from. Default: `.env.example` |
| `--no-color` | Disable ANSI colors. |

Sync safety rules:

- Prompts `[y/N]` before writing; only `y` / `yes` confirms.
- Non-interactive stdin refuses to run without `--yes` (never hangs).
- Creates `.env` if it does not exist (no backup needed).
- Copies an existing `.env` to `.env.bak` before appending (overwrites an older
  backup).
- Appends keys alphabetically, separated by one blank line, using the file's
  existing line endings (LF or CRLF). A UTF-8 BOM is preserved.
- Refuses to write anything when `.env` or `.env.example` has a parse error or
  duplicate keys.
- `Ctrl+C` at the prompt aborts with exit code `130` and changes nothing.
- Exits `0` when the file was updated or when you decline the prompt.

### Top-level options

| Option | Description |
| --- | --- |
| `--version` | Print `envdock 0.1.0` and exit. Also accepted after `check` / `sync`. |
| `-h`, `--help` | Show help. |

Sync-only flags (`--yes`, `--dry-run`) used without the `sync` subcommand are a
usage error (exit `2`). Likewise `--path` without `--scan` is a usage error.

## Schema hints (`@type:`)

Add `@type:` hints in the comment block directly above a key in
`.env.example`:

```dotenv
# @type:int
PORT=3000

# @type:url
API_URL=https://example.com

# @type:bool
DEBUG=false
```

| Type | Accepted values |
| --- | --- |
| `int` | Optional leading `-` followed by ASCII digits (`0`, `3000`, `-5`). No floats, `+`, or underscores. |
| `url` | `http://` or `https://` with a non-empty host. No whitespace. |
| `bool` | `true`, `false`, `1`, `0`, `yes`, `no`, `on`, `off` (case-insensitive). |

Rules:

- Hints live only in `.env.example`, in the contiguous comment block directly
  above the key. A blank line breaks the block; same-line hints are ignored.
- Multiple `@type:` lines in one block are all checked.
- An unknown type (for example `# @type:uuid`) is reported as an
  `UNKNOWN_TYPE` warning rather than an error.
- Hints are not applied to keys whose `.env.example` value is empty.
- Empty values in `.env` are reported once as `EMPTY`; type checks are skipped
  for them.

## What gets reported

| Code | Severity | Meaning |
| --- | --- | --- |
| `MISSING` | error | Defined in `.env.example`, absent from `.env`. |
| `EMPTY` | error | `.env` value is empty while `.env.example` has a non-empty placeholder. |
| `TYPE` | error | `.env` value does not satisfy an `@type:` hint. |
| `DUPLICATE` | error | A key is defined more than once in `.env` or `.env.example`. |
| `EXTRA` | warning | Present in `.env` but not documented in `.env.example`. |
| `UNKNOWN_TYPE` | warning | `@type:` hint uses a type not supported by this version. |
| `UNDOCUMENTED` | warning | Referenced in source code (`--scan`) but absent from `.env.example`. |

Values from `.env` are never echoed in reports.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | No errors. Warnings are allowed unless `--strict` is set. |
| `1` | Validation errors, parse errors, warnings under `--strict`, or a refused `sync`. |
| `2` | CLI usage error, invalid `--path`, non-TTY `sync` without `--yes`, or unexpected I/O error. |
| `130` | Aborted at the sync prompt with `Ctrl+C`. |

## Parser rules

Supported syntax:

- `KEY=VALUE` and `export KEY=VALUE` (leading whitespace allowed).
- Keys match `[A-Za-z_][A-Za-z0-9_]*`.
- Single-quoted values are literal; double-quoted values support `\n`, `\t`,
  `\r`, `\\`, `\"`, `\'`. Unknown escapes are kept verbatim.
- Unquoted values are trimmed. `#` starts an inline comment only at the start
  of the value or after whitespace (`PASS=abc#123` keeps the `#`; `A=1 # note`
  becomes `1`).
- UTF-8 with optional BOM; LF or CRLF.
- Last occurrence wins for duplicate keys (which are still reported as errors).

Not supported in v1 (reported as clear parse errors where applicable):

- Multiline quoted values — an unclosed quote is a parse error with the opening
  line number.
- Variable expansion (`${VAR}` is kept literally).

## Codebase scanning (`--scan`)

`envdock check --scan [--path DIR]` walks `DIR` (default `.`) and looks for:

| Language | Patterns |
| --- | --- |
| JavaScript / TypeScript | `process.env.KEY`, `process.env["KEY"]`, `import.meta.env.KEY`, `import.meta.env["KEY"]` |
| Python | `os.getenv("KEY")`, `os.environ.get("KEY")`, `os.environ["KEY"]` |

- Scanned extensions: `.py`, `.js`, `.jsx`, `.ts`, `.tsx`, `.mjs`, `.cjs`,
  `.go`, `.rb`, `.php`, `.java`, `.rs`, `.cs`, `.vue`, `.svelte`.
- Skipped directories: `.git`, `node_modules`, `.venv`, `venv`, `__pycache__`,
  `dist`, `build`, `.next`.
- Dotenv files (any file starting with `.env`) are never scanned.
- Only keys missing from `.env.example` are flagged, as `UNDOCUMENTED`
  warnings. Dynamic access such as `process.env[key]` is ignored.
- Report paths are shown relative to the current directory (prefixed with
  `--path` when you scan a subdirectory).
- The scanner is regex-based, so matches inside comments or string literals are
  also reported. This is documented and intentional for v1.

## Terminal output

- ANSI colors are enabled only when stdout is a TTY and `NO_COLOR` is unset.
  `--no-color` always disables them.
- Unicode glyphs (`✔ ✖ ⚠ ↔ ← → —`) are used when the output encoding supports
  them; otherwise `envdock` falls back to ASCII (`OK`, `ERR`, `WARN`, `<->`,
  `<-`, `->`, `-`). This keeps output safe on cp1252 / cp437 Windows consoles.
- Findings are ordered: errors before warnings, then `MISSING`, `EMPTY`,
  `TYPE`, `DUPLICATE`, `EXTRA`, `UNKNOWN_TYPE`, `UNDOCUMENTED`; keys are
  alphabetical within a category, and scan findings are sorted by path and
  line.

## Documentation

- [`docs/SPEC.md`](docs/SPEC.md) — complete, authoritative v1 behavior contract
  and output mockups.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — module boundaries, data
  flow, and how to extend the project.
- [`docs/DECISIONS.md`](docs/DECISIONS.md) — decision log explaining why things
  are the way they are.
- [`AGENTS.md`](AGENTS.md) — contributor and coding-agent guide.

## Development

```bash
# Run the full test suite (stdlib unittest only)
python -m unittest discover -s tests -v

# Run envdock from a checkout without installing
python -m envdock --help
python -m envdock check
```

Project layout:

```text
envdock/
├── envdock/
│   ├── __init__.py      # version
│   ├── __main__.py      # python -m envdock
│   ├── cli.py           # argparse, routing, exit codes, orchestration
│   ├── parser.py        # pure dotenv parser
│   ├── validator.py     # pure diff + @type checks + findings
│   ├── scanner.py       # source-code reference scanner
│   ├── sync.py          # backup + append writer
│   └── reporter.py      # all terminal output
├── tests/               # unittest suite
├── docs/                # SPEC, ARCHITECTURE, DECISIONS
├── .github/workflows/   # CI: tests on 3.11-3.14 (Linux + Windows) + build
├── pyproject.toml
└── README.md
```

## License

MIT © 2026 Glitch — see [`LICENSE`](LICENSE).
