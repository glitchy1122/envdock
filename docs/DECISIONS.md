# envdock Decision Log

Short records of why things are the way they are. When changing behavior,
update the relevant entry (or add a new one) together with
[`SPEC.md`](SPEC.md).

---

### D1 — Name: `envdock` everywhere

**Decision:** PyPI package, CLI command, Python import package, and GitHub
repository are all `envdock`.

**Why:** `envguard`, `envcheck`, `envlint`, `envsync` and `dotenvguard` were
already taken on PyPI when this project started; `envdock` was free. One name
everywhere keeps install, help text, docs, and imports unambiguous.

**Note:** Re-check `https://pypi.org/pypi/envdock/json` before publishing.

---

### D2 — Python 3.11+ standard library only

**Decision:** Runtime code uses only the Python standard library. No runtime
dependencies in `pyproject.toml`. Tests use `unittest`.

**Why:** Tiny install, no dependency conflicts, instant startup, trivial
`pipx`/`uvx` distribution, and predictable behavior across platforms. A test
(`tests/test_meta.py`) enforces that `envdock/` imports only stdlib modules.

---

### D3 — Subcommands with implicit `check`

**Decision:** Two subcommands, `check` (default) and `sync`. Bare flags such as
`envdock --scan` or `envdock --strict` are treated as `envdock check ...`.

**Why:** Subcommands read better in a README and scale cleanly, while the
implicit default makes the common case (`envdock` in a project directory) as
short as possible.

**Consequence:** Sync-only flags used without `sync` produce a dedicated usage
error (`--yes is only valid with 'envdock sync'`) instead of generic
"unrecognized argument" noise. Subcommands must be the first token.

---

### D4 — Flat package layout, plus `sync.py`

**Decision:** `envdock/` contains `cli.py`, `parser.py`, `validator.py`,
`scanner.py`, `sync.py`, `reporter.py`, `__init__.py`, `__main__.py`.

**Why:** Matches the original five-module blueprint and extracts byte-level
sync file writing into its own pure-I/O module so it can be tested without a
terminal or prompt.

---

### D5 — Strict dotenv grammar

**Decision:** Lines are blank, `#` comment, or `KEY=VALUE` / `export KEY=VALUE`
with keys matching `[A-Za-z_][A-Za-z0-9_]*`. Invalid lines are collected as
parse errors with line numbers; parsing continues afterwards so every problem
is reported in one run.

**Why:** Predictable, easy to explain, avoids silently guessing at malformed
files. Reports all errors instead of forcing repeated runs.

---

### D6 — Quotes and inline comments

**Decision:** Quotes are special only at the start of a value. Single quotes
are literal; double quotes unescape `\n \t \r \\ \" \'` and keep unknown
escapes verbatim. After a closing quote only whitespace and an optional `#`
comment are allowed. An inline `#` comment in an unquoted value requires a
preceding whitespace (or value start).

**Why:** `PASS=abc#123` and URLs with `#fragment` must survive; trailing junk
after quotes (`KEY="abc"junk`) is almost certainly a mistake and gets a clear
error.

---

### D7 — No multiline values in v1

**Decision:** A quote that opens a value and does not close on the same line is
a parse error on that line ("Unclosed quote - multiline values are not
supported in v1.").

**Why:** Multiline values add parser complexity and ambiguity for little value
in env files. Failing explicitly with a line number is safer than silently
misparsing continuation lines.

---

### D8 — No variable expansion

**Decision:** `${VAR}` is kept literally.

**Why:** `envdock` validates and syncs text; it is not a dotenv loader.
Expansion semantics vary across loaders and would create false validation
results.

---

### D9 — Duplicate keys are errors; last value wins

**Decision:** Duplicate keys in either file produce `DUPLICATE` error findings.
For all value checks (and `sync` presence checks) the last occurrence of a key
wins, including its `@type:` hint block.

**Why:** Duplicates are usually copy/paste mistakes and should fail validation.
"Last wins" matches common shell/dotenv loader behavior and is easy to reason
about.

---

### D10 — `@type:` hints live in contiguous example comment blocks

**Decision:** Hints are parsed only from the contiguous comment block directly
above a key in `.env.example`. A blank line breaks the block; same-line hints
are ignored. Multiple hints in a block are all applied.

**Why:** Keeps documentation next to the key, supports explanatory comments in
the same block, and avoids ambiguity.

---

### D11 — Only `int`, `url`, `bool` in v1; unknown types warn

**Decision:** Three known types; any other `@type:` token is an
`UNKNOWN_TYPE` warning rather than an error. `UNKNOWN_TYPE` warnings are
emitted for keys present in both files even when the example value is empty.

**Why:** Small, well-tested core. Warnings keep `.env.example` files
forward-compatible with future versions instead of hard-failing on newer hints.

---

### D12 — Empty values and skipped checks

**Decision:** Empty means `value.strip() == ""`. An empty `.env` value is an
`EMPTY` error only when `.env.example` has a non-empty placeholder. Type
checks run only when both example and actual values are non-empty; an empty
actual value yields only `EMPTY`.

**Why:** Example files often legitimately leave optional values blank. Avoids
double-reporting the same key as both `EMPTY` and `TYPE`.

---

### D13 — Never echo `.env` values in reports

**Decision:** `TYPE` messages read `expected <type>, got an invalid value`.
No values from `.env` are printed anywhere.

**Why:** Secret safety. A report pasted into an issue or CI log should never
leak tokens, passwords, or credentialed URLs.

---

### D14 — Severity and exit codes

**Decision:**

- Errors: `MISSING`, `EMPTY`, `TYPE`, `DUPLICATE`, parse errors.
- Warnings: `EXTRA`, `UNKNOWN_TYPE`, `UNDOCUMENTED`.
- `--strict` promotes **all** warnings to exit `1`.
- Exit `0` = no errors (warnings allowed unless strict).
- Exit `1` = validation/parse errors, strict warnings, missing files, invalid
  UTF-8, refused sync.
- Exit `2` = CLI usage errors, invalid `--path`, non-TTY `sync` without
  `--yes`, unexpected OS/I/O errors.
- Exit `130` = `Ctrl+C` at the sync prompt.

**Why:** One simple rule for CI: exit `0` means "safe to continue". Strict mode
gives teams a "no warnings allowed" switch.

---

### D15 — Sync is append-only, placeholders are literally `KEY=`

**Decision:**

- Append missing example keys sorted alphabetically as `KEY=` (never copy
  example values).
- Separate the new block from existing content with exactly one blank line,
  adding bytes only at the end (never rewriting existing content).
- Preserve UTF-8 BOM and existing LF/CRLF line endings. New files: UTF-8, LF,
  no BOM.
- If `.env` exists: back up to `<env-file>.bak`, overwriting an older backup.
- If `.env` is missing: create it, no backup.
- A directory at the backup path raises an error instead of copying inside it.

**Why:** Placeholders force the user to fill in real values deliberately.
Append-only + backup makes data loss practically impossible; overwriting a
single `.bak` keeps the directory clean and predictable.

---

### D16 — Sync interaction and refusals

**Decision:**

- Refuse (exit `1`, no writes, no backup) when `.env` or `.env.example` has a
  parse error or duplicate keys.
- Prompt `[y/N]`; only `y`/`yes` confirms. Decline or EOF → exit `0`,
  `Aborted — no changes made.`
- `Ctrl+C` → exit `130`, no changes.
- Non-TTY stdin without `--yes` → exit `2` with an error on stderr (never
  hang).
- `--dry-run` overrides `--yes`: preview only, no prompt/backup/writes.
- `--yes` skips the prompt but still requires both files to be well-formed.
- Sync exits `0` after a successful write even if other validation issues
  remain (e.g. empty or mistyped values).

**Why:** Never mutate a file the parser cannot fully understand, never hang in
CI, and give scripts an explicit opt-in (`--yes`).

---

### D17 — Regex scanner with fixed tables

**Decision:** Regex-based per-line scanning for seven access patterns across a
fixed extension list; skip a fixed set of directories and any `.env*` files.
Dynamic indexing is ignored. Each reference produces its own `UNDOCUMENTED`
warning when its key is absent from `.env.example`. Display paths are prefixed
so they are relative to the current directory.

**Why:** One small dependency-free implementation covers the common JS/TS and
Python cases. Regex also matches comments/strings, which is accepted and
documented rather than pulling in per-language parsers.

---

### D18 — One reporter; color/glyph auto-detection with ASCII fallback

**Decision:** All output goes through `Reporter`. Color requires a TTY,
non-empty `NO_COLOR` absent, and no `--no-color`. Unicode glyphs are used only
when the stdout encoding can encode all glyphs (`✔ ✖ ⚠ ↔ ← → —`), otherwise
ASCII (`OK`, `ERR`, `WARN`, `<->`, `<-`, `->`, `-`).

**Why:** The development machine's Windows console reports `cp1252`, which
cannot encode the planned symbols. Detecting encoding and falling back keeps
output crash-free everywhere while preserving a polished UI on modern
terminals.

---

### D19 — Output streams

**Decision:** Reports, sync screens and friendly error blocks (missing file,
parse error, invalid UTF-8) go to stdout. Usage errors and unexpected I/O
errors go to stderr as `envdock: error: ...`.

**Why:** Separates "the result of checking your files" from "the command could
not run as asked", which is the conventional CLI split.

---

### D20 — No JSON output in v1

**Decision:** Human-readable text only.

**Why:** Keep v1 small; JSON can be added later behind a flag without breaking
existing output.

---

### D21 — Testing approach

**Decision:** Stdlib `unittest`. `cli.main` accepts injectable `stdin`,
`stdout`, `stderr`, `env`. CLI tests run inside temp directories. Reporter
tests use fake streams with controllable `isatty()`/`encoding`. Meta tests
guard version sync, entry point, Python floor, and stdlib-only imports.

**Why:** No dev dependencies, deterministic tests on Windows and Linux, and
direct coverage of TTY/encoding edge cases that are hard to reproduce with
real consoles in CI.

---

### D22 — Packaging, license, and CI

**Decision:** MIT license (copyright Glitch), setuptools build backend
(`setuptools>=77` for PEP 639 metadata), no dependencies, console script
`envdock = envdock.cli:main`, Python `>=3.11`. CI runs tests on Ubuntu and
Windows across Python 3.11–3.14 plus a build/install smoke job. `.gitattributes`
forces LF; `.gitignore` excludes real `.env*` files (except `.env.example`),
`*.bak`, caches and build output.

**Why:** Standard, GitHub-ready packaging that matches the zero-dependency
promise and verifies the 3.11 floor even though development happens on 3.14.

---

### D23 — Documentation as the contract

**Decision:** `docs/SPEC.md` is authoritative, `docs/ARCHITECTURE.md` explains
structure and extension steps, `docs/DECISIONS.md` records rationale, and
`AGENTS.md` + `.opencode/skills/envdock-dev/SKILL.md` give any contributor or
coding agent the same starting context.

**Why:** Future features will be requested without code-level guidance; docs
and the skill let any contributor make changes that stay consistent with the
locked contract.

---

### D24 — Repository hygiene and authorship

**Decision:** Commits are authored and committed under the repository owner's
identity only. No co-author trailers or tool attributions are added to commit
messages or files. Real `.env` files and backups are never committed.

**Why:** Keeps the public contributor list and history clean and prevents
accidental secret leaks.

---

### D25 — PyPI publishing via Trusted Publishing (OIDC)

**Decision:** `.github/workflows/publish.yml` builds sdist/wheel, smoke tests
the wheel, and publishes to PyPI on every published GitHub release (and manual
`workflow_dispatch`) using `pypa/gh-action-pypi-publish` with `id-token: write`
and the `pypi` GitHub environment. No API tokens are stored in the repository or
secrets.

**Why:** Short-lived OIDC credentials avoid long-lived tokens and manual uploads.
PyPI requires a one-time pending trusted publisher registration by the owner
(owner `glitchy1122`, repository `envdock`, workflow `publish.yml`, environment
`pypi`) before the first automated publish. v0.1.0 was tagged and released
before this workflow existed, so it was not auto-published.
