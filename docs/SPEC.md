# envdock v1 Specification

This document is the authoritative behavior contract for `envdock` 0.1.x.
Code and tests must match it. To change behavior, update this file and
[`DECISIONS.md`](DECISIONS.md) first, then code and tests (see
[`AGENTS.md`](../AGENTS.md)).

## 1. Scope

`envdock` is a zero-dependency Python 3.11+ CLI that:

1. Parses `.env` and `.env.example` strictly.
2. Compares them and validates `@type:` schema hints.
3. Optionally scans source code for env var references missing from
   `.env.example`.
4. Safely appends missing keys from `.env.example` to `.env` as `KEY=`
   placeholders.

### Non-goals for v1

- Multiline quoted values (an unclosed quote is a parse error).
- Variable expansion (`${VAR}` stays literal).
- JSON / machine-readable output.
- Scanning languages or frameworks beyond the fixed pattern table.
- Any third-party runtime dependency. The `envdock` package imports only the
  Python standard library.

## 2. CLI synopsis

```text
envdock [check] [--scan] [--strict] [--path DIR]
                 [--env-file PATH] [--example-file PATH] [--no-color]

envdock check   [--scan] [--strict] [--path DIR]
                 [--env-file PATH] [--example-file PATH] [--no-color]

envdock sync    [--yes] [--dry-run]
                 [--env-file PATH] [--example-file PATH] [--no-color]

envdock --version
envdock --help | check --help | sync --help
```

### Argument normalization

- Empty argv → `check`.
- First token is `check`, `sync`, `-h`, `--help` or `--version` → parse as is.
- Anything else → treat as implicit `check` (prepend `check`).
  - `envdock --scan` → `check --scan`.
  - `envdock --strict` → `check --strict`.
- If the implicit `check` arguments contain `--yes` or `--dry-run`, fail with
  exit `2` and stderr: `envdock: error: <flag> is only valid with 'envdock sync'`.
- Sync-only flags on `check` and check-only flags (`--scan`, `--strict`,
  `--path`) on `sync` are argparse errors: exit `2`.
- Subcommands must come first; `envdock --no-color sync` is not supported.

### Options

**check**

| Flag | Default | Meaning |
| --- | --- | --- |
| `--scan` | off | Run the source scanner. |
| `--strict` | off | Promote any warning to exit `1`. |
| `--path DIR` | `.` (when `--scan`) | Scan root. **Requires `--scan`**; without it → exit `2`, stderr `--path requires --scan`. Must exist and be a directory; otherwise exit `2`. |
| `--env-file PATH` | `.env` | Env file to validate. |
| `--example-file PATH` | `.env.example` | Example file to compare against. |
| `--no-color` | off | Disable ANSI colors. |

**sync**

| Flag | Default | Meaning |
| --- | --- | --- |
| `--yes` | off | Skip the confirmation prompt. Required when stdin is not a TTY. |
| `--dry-run` | off | Preview only. Wins over `--yes`: no prompt, no backup, no writes. |
| `--env-file PATH` | `.env` | Env file to create/update. |
| `--example-file PATH` | `.env.example` | Source of keys. |
| `--no-color` | off | Disable ANSI colors. |

**Root and subcommands:** `--version` prints `envdock 0.1.0` (works at root,
after `check` and after `sync`). `-h` / `--help` prints the relevant help.

Display names (`env_display`, `example_display`) are always the exact path
strings the user passed (defaults `.env`, `.env.example`). They appear in
headers and messages. Finding messages use the canonical words `.env` and
`.env.example` even when custom paths are used.

## 3. File handling

- Read files as bytes, then decode as UTF-8 with an optional BOM stripped
  (`utf-8-sig`).
- Missing `.env` (in `check`) or missing `.env.example` (any command): friendly
  error block, exit `1`.
- Invalid UTF-8: friendly error block (`<display> is not valid UTF-8.`), exit
  `1`.
- Other OS errors (permission denied, path is a directory, etc.) and failed
  writes: `envdock: error: ...` on stderr, exit `2`.
- New files written by `sync` are UTF-8 without BOM with LF line endings.
- Existing `.env` files written by `sync` keep their original bytes, BOM,
  and line endings; content is only appended.

### Missing-file messages

Missing `.env` in `check`:

```text
envdock  error
  .env not found in <resolved parent directory>
  Hint: run `envdock sync` to create it from .env.example, or pass --env-file.
```

Missing `.env.example`:

```text
envdock  error
  .env.example not found in <resolved parent directory>
  Hint: create it to document the variables your project uses.
```

## 4. Parser (`parser.py`)

`parse_text(text) -> ParsedEnv` is pure. It never raises for malformed content;
it collects problems in `ParsedEnv.errors` and continues on the next line after
a bad line.

### Line types

For each 1-based line number:

1. **Blank line** (whitespace only): ignored; clears the pending comment block.
2. **Comment line** (first non-whitespace char is `#`): appended to the pending
   contiguous comment block (used for `@type:` hints); no entry produced.
3. **Assignment line**: must match
   `^\s*(?:(?P<export>export)\s+)?(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*=(?P<raw>.*)$`
   - Optional `export` keyword followed by whitespace; `export=1` is the key
     `export`, not an export prefix.
   - Whitespace around `=` is allowed.
   - Otherwise → parse error line: `Invalid line - expected KEY=VALUE.` with
     hint `Keys must start with a letter or underscore and contain only
     letters, digits and underscores.`
4. The pending comment block is consumed by the assignment (or cleared by a
   blank line); every assignment resets it.

Text starting with a BOM character is accepted (stripped) even when calling
`parse_text` directly.

### Values

Let `raw` be the text after `=`.

**Quoted** — when `raw.strip()` starts with `'` or `"`:

- Find the closing quote on the same line.
  - Double-quoted: `\"` does not close; any `\x` is skipped as a pair.
  - Single-quoted: the next `'` closes (no escapes).
- No closing quote → parse error on that line:
  - message: `Unclosed quote - multiline values are not supported in v1.`
  - hint: `Close the quote on the same line.`
- After the closing quote, the rest (left-stripped) must be empty or start
  with `#` (a comment). Anything else → parse error:
  - message: `Unexpected characters after the closing quote.`
  - hint: `Only a comment may follow a closing quote.`
- Decoding:
  - Single-quoted body is literal (backslashes are not escapes).
  - Double-quoted body processes `\n`, `\t`, `\r`, `\\`, `\"`, `\'`. Any
    other `\x` stays as the two characters `\x`.
- Quotes are only special at the start of a value; `A=ab"cd` is the literal
  value `ab"cd`.

**Unquoted** — otherwise:

- An inline comment starts at a `#` that is at index 0 of `raw` or immediately
  preceded by whitespace; everything from that `#` onward is removed.
- `abc#123` keeps the `#`; `abc # note` → `abc`; `# note` → empty.
- The result is whitespace-trimmed.
- `A=` and `A=   ` produce the empty string.

### Empty values

A value is **empty** when `value.strip() == ""`. This covers `KEY=`,
whitespace-only unquoted values, `""`, `''`, and quoted whitespace-only values
such as `"   "`.

### Entries, duplicates, hints

`ParsedEnv` contains:

- `entries: list[EnvEntry]` — every valid assignment in file order with `key`,
  `value`, 1-based `line`, `exported`.
- `errors: list[ParseError]` — syntax errors (`line`, `message`, `hint`).
- `duplicates: list[DuplicateKey]` — every repeated key: `key`,
  `first_line` (first occurrence), `duplicate_line` (this occurrence). A key
  appearing three times yields two `DuplicateKey` records, both pointing at
  the first line.
- `hints: dict[str, tuple[str, ...]]` — `@type:` tokens from the comment block
  attached to each key. The last assignment of a key wins, including its hint
  tuple (a later duplicate without hints replaces earlier hints with `()`).
- `to_map() -> dict[str, EnvEntry]` — last occurrence wins for each key.

### `@type:` hint extraction

- Scan every line of the key's contiguous comment block for
  `@type:\s*([A-Za-z0-9_-]+)`.
- Tokens are stored in order of appearance, de-duplicated within the block.
- A hint applies only to the immediately following assignment (comments and
  further comment lines in between are fine; a blank line, a bad line or
  another assignment breaks the block).
- Same-line hints (`PORT=3000 # @type:int`) are ignored.
- Hints from `.env` are parsed generically but only `.env.example` hints are
  validated against.

## 5. Validation (`validator.py`)

`validate(actual: ParsedEnv, example: ParsedEnv) -> list[Finding]` is pure.
Errors are only produced for parsed files; parse errors abort the run before
validation (see §8).

### Finding model

```python
@dataclass(frozen=True)
class Finding:
    code: str          # MISSING / EMPTY / TYPE / DUPLICATE / EXTRA / UNKNOWN_TYPE / UNDOCUMENTED
    severity: str      # "error" or "warning"
    key: str
    message: str = ""
    line: int | None = None
    path: str | None = None      # scan findings only
    snippet: str | None = None   # scan findings only
```

Values from the env file are **never** echoed in finding messages.

### Findings

| Code | Severity | Condition | Message |
| --- | --- | --- | --- |
| `MISSING` | error | Key in example map, absent from actual map. | `defined in .env.example, missing from .env` |
| `EMPTY` | error | Key in both; example value not empty, actual value empty. | `value is empty (example has a placeholder)` |
| `TYPE` | error | Known hint; example value not empty; actual value not empty; value fails the type rule. | `expected <type>, got an invalid value` |
| `DUPLICATE` | error | One per duplicate in actual (message `line <dup> duplicates line <first>`) and per duplicate in example (same text plus ` in .env.example`). | — |
| `EXTRA` | warning | Key in actual map, absent from example map. | `in .env, not documented in .env.example` |
| `UNKNOWN_TYPE` | warning | Hint token on a key present in both maps is not a known type. Emitted even if the example value is empty. | `unknown @type:<name> hint in .env.example` |
| `UNDOCUMENTED` | warning | Scan reference whose key is absent from the example map. One finding per occurrence. | (rendered from `path`, `line`, `snippet`) |

Additional rules:

- Missing keys get only `MISSING` (no type/unknown warnings).
- Empty actual values with a non-empty example get only `EMPTY` (no `TYPE`).
- Hints are not value-checked when the example value is empty.
- Type checks use the last occurrence of each key (even when duplicates exist).
- Duplicate keys are errors in either file.

### Type rules (`KNOWN_TYPES = {"int", "url", "bool"}`)

- `int`: regex `-?[0-9]+` full match. ASCII digits only; optional leading `-`;
  no `+`, no floats, no underscores, no whitespace.
- `bool`: case-insensitive membership in
  `{true, false, 1, 0, yes, no, on, off}`.
- `url`: no whitespace; `urllib.parse.urlsplit` parses it without error
  (including a malformed port); lower-cased scheme is `http` or `https`;
  `netloc` and `hostname` are non-empty. Credentials in the URL are allowed.
- Unknown type names never validate as valid.

### Ordering

`sort_findings` orders by:

1. Category: `MISSING`, `EMPTY`, `TYPE`, `DUPLICATE`, `EXTRA`, `UNKNOWN_TYPE`,
   `UNDOCUMENTED` (all errors before all warnings).
2. Within a category:
   - `UNDOCUMENTED`: `path`, `line`, `key`, `snippet`.
   - Everything else: `key`, `line`, `message`, `snippet`.

## 6. Scanner (`scanner.py`)

`scan(root) -> list[Reference]` walks `root` read-only.

### Files

- Walk with `os.walk(topdown=True, followlinks=False)`.
- Directory names in `SKIP_DIRS` are pruned at every depth:
  `.git`, `node_modules`, `.venv`, `venv`, `__pycache__`, `dist`, `build`,
  `.next`.
- Files whose name starts with `.env` are skipped (`.env`, `.env.example`,
  `.env.local`, `.env.bak`, `.env.py`, …).
- Only files whose lower-cased suffix is in `SCAN_EXTENSIONS` are read:
  `.py`, `.js`, `.jsx`, `.ts`, `.tsx`, `.mjs`, `.cjs`, `.go`, `.rb`, `.php`,
  `.java`, `.rs`, `.cs`, `.vue`, `.svelte`.
- Bytes are decoded as UTF-8 with `errors="replace"`. Files raising `OSError`
  on read are skipped silently.
- Reference `path` values are POSIX-style paths relative to `root`; results
  are sorted by `(path, line, column, key, pattern)`.

### Patterns (regex per line)

| Access | Regex (conceptual) | Canonical `pattern` snippet |
| --- | --- | --- |
| JS dot | `process.env.KEY` | `process.env.KEY` |
| JS bracket | `process.env["KEY"]` (single or double quotes, inner whitespace ok) | `process.env["KEY"]` |
| ESM dot | `import.meta.env.KEY` | `import.meta.env.KEY` |
| ESM bracket | `import.meta.env["KEY"]` | `import.meta.env["KEY"]` |
| Python getenv | `os.getenv("KEY")` / `os.getenv("KEY", default)` (whitespace tolerated) | `os.getenv("KEY")` |
| Python environ.get | `os.environ.get("KEY")` / with default | `os.environ.get("KEY")` |
| Python environ item | `os.environ["KEY"]` | `os.environ["KEY"]` |

- `KEY` matches `[A-Za-z_][A-Za-z0-9_]*`.
- Left boundaries prevent prefix matches: JS patterns use `(?<![\w$.])`,
  Python patterns use `(?<![\w.])`.
- Dynamic access (`process.env[key]`, `os.environ[name]`, `os.getenv(var)`,
  f-strings) is ignored.
- Known limitation: regex-based scanning also matches patterns in comments and
  string literals.

### From references to findings

`undocumented_findings(references, example)` keeps only references whose key
is not in `example.to_map()` and returns `UNDOCUMENTED` warnings with `path`,
`line`, `snippet=pattern`. Sorted by path, line, key, snippet.

### Display paths in `check --scan`

Scanner paths are relative to the scan root. Before reporting, `cli.py`
prefixes them with the `--path` display value so paths are relative to the
current directory:

- `--scan` / `--path .` → `src/app.ts` unchanged.
- `--path src` → `src/app.ts`.
- `--path ./src` → `src/app.ts`.
- Absolute Windows paths use forward slashes in the prefix
  (`C:/proj/src/app.ts`).

## 7. Sync (`sync.py` + `cli.py` + `reporter.py`)

### Pure helpers (`sync.py`)

- `missing_keys(example, actual) -> list[str]`: keys in `example.to_map()`
  absent from `actual.to_map()` (`actual=None` means all keys), sorted
  alphabetically. Handles duplicates in either file.
- `backup_path_for(env_path)`: `<env_path.name>.bak` in the same directory
  (`.env` → `.env.bak`, `cfg/app.env` → `cfg/app.env.bak`).
- `apply_sync(env_path, keys) -> SyncResult` — never prompts, never prints.
  - **Create** (`env_path` does not exist): write `KEY=` lines joined with LF
    and terminated by LF, UTF-8 without BOM, using exclusive creation. Result:
    `created=True`, `backup_path=None`.
  - **Append** (file exists):
    1. Read raw bytes. Detect and preserve a UTF-8 BOM. Decode the remainder as
       UTF-8 (strict; a decode error raises `UnicodeDecodeError`). The CLI has
       already validated UTF-8 with `utf-8-sig` before calling `apply_sync`.
    2. Line ending: CRLF if `"\r\n"` appears in the text, else LF.
    3. Separator so exactly one blank line precedes the new block without
       changing existing bytes:
       - empty file → `""`;
       - text already ends with two line endings → `""`;
       - text ends with one newline → one newline;
       - text does not end with a newline → two newlines.
    4. Backup path: if it exists as a directory → `IsADirectoryError`; otherwise
       a backup copy of the original bytes is written first (overwriting an
       older `.bak`), using `shutil.copy2`.
    5. Append the separator + `KEY=` lines (in the caller's order, already
       sorted) encoded as UTF-8, opened in `ab` mode. Existing bytes are never
       modified.
    - Result: `created=False`, `backup_path=<backup>`, `appended=tuple(keys)`.

### `envdock sync` flow (`cli._run_sync`)

1. Load and parse `.env.example`. Missing/invalid UTF-8 → friendly error, exit
   `1`. Unexpected OS error → exit `2`.
2. If `.env` exists, load and parse it the same way.
3. Collect refusal blocks: parse errors and duplicates from `.env` (in line
   order), then from `.env.example`. If any exist → print all blocks (blank
   line between blocks), write nothing, exit `1`.
4. Compute `missing = missing_keys(example, env)`. If empty → render
   already-in-sync result, exit `0`.
5. If `--dry-run` → render dry-run preview, no prompt/backup/writes, exit `0`.
6. If not `--yes`:
   - stdin is not a TTY → stderr usage error `stdin is not a TTY; re-run with
     --yes to confirm without prompting`, exit `2` (nothing printed to stdout).
   - Print the prompt screen and write the question to stdout (flushed), then
     read one line from stdin. Only `y` / `yes` (trimmed, case-insensitive)
     confirm. `n`, blank, anything else, or EOF decline.
   - `KeyboardInterrupt` during the read → newline, `Aborted — no changes made.`,
     exit `130`, no writes.
   - Declined → `Aborted — no changes made.`, exit `0`, no backup, no writes.
7. Call `apply_sync`. On `OSError` → stderr `envdock: error: could not update
   <env_display>: <error>`, exit `2`.
8. Render success lines and exit `0`.

Refusal block message for duplicates:
`Duplicate key '<key>' (first defined on line <first_line>).`
located at `<display>:<duplicate_line>`.

## 8. Exit codes

| Code | Meaning |
| --- | --- |
| `0` | `check`: no errors (warnings allowed unless `--strict`). `sync`: file updated, already in sync, or prompt declined. Help/version. |
| `1` | Validation errors (`MISSING`, `EMPTY`, `TYPE`, `DUPLICATE`), parse errors, warnings under `--strict`, missing/invalid-UTF-8 files, or `sync` refused because a file is broken/has duplicates. |
| `2` | CLI usage error (unknown flag, sync-only flag without `sync`, check-only flag on `sync`, `--path` without `--scan`, invalid/missing scan path, non-TTY `sync` without `--yes`), argparse errors, or unexpected OS/I/O errors. |
| `130` | `Ctrl+C` at the sync confirmation prompt. |

Streams: reports (check output, sync screens/results, friendly error blocks)
go to stdout; usage and unexpected I/O errors go to stderr as
`envdock: error: <message>`.

## 9. Terminal UI (`reporter.py`)

### Colors and glyphs

- Color is enabled when stdout reports `isatty() == True`, `NO_COLOR` is unset
  or empty, and `--no-color` was not passed. Otherwise plain text.
- Unicode glyphs are used only when the stdout encoding can encode every glyph
  in `✔ ✖ ⚠ ↔ ← → —`; otherwise the ASCII set is used:

| Meaning | Unicode | ASCII |
| --- | --- | --- |
| success | `✔` | `OK` |
| error | `✖` | `ERR` |
| warning | `⚠` | `WARN` |
| check arrow | `↔` | `<->` |
| sync arrow | `←` | `<-` |
| right arrow (backup line) | `→` | `->` |
| dash | `—` | `-` |

- ANSI palette: bold, dim, red (errors), yellow (warnings), green (success),
  cyan (command in headers). Padding is computed on plain text, then styled.
- All non-ASCII symbols are part of the glyph table; ASCII output is fully
  encodable in cp1252 / cp437.

### `check` header

```text
envdock  check  .env ↔ .env.example
envdock  check --scan  .env ↔ .env.example  (scan: .)
```

Style: `envdock` bold; command bold cyan; arrow dim; `(scan: …)` dim.

### `check` — clean

```text
envdock  check  .env ↔ .env.example

✔ All good — 12 keys checked
```

`keys_checked = len(set(actual_keys) | set(example_keys))`. Success line is
green. Singular: `1 key checked`.

### `check` — findings

```text
envdock  check  .env ↔ .env.example

✖ Errors (4)
  MISSING    DATABASE_URL  defined in .env.example, missing from .env
  EMPTY      API_KEY       value is empty (example has a placeholder)
  TYPE       PORT          expected int, got an invalid value
  DUPLICATE  PORT          line 7 duplicates line 3
⚠ Warnings (1)
  EXTRA      LEGACY_TOKEN  in .env, not documented in .env.example

✖ 4 errors, 1 warning
```

With `--scan`:

```text
envdock  check --scan  .env ↔ .env.example  (scan: .)

✖ Errors (1)
  MISSING       DATABASE_URL  defined in .env.example, missing from .env
⚠ Warnings (3)
  EXTRA         LEGACY_TOKEN  in .env, not documented in .env.example
  UNDOCUMENTED  REDIS_URL     src/cache.py:9  (os.getenv("REDIS_URL"))
  UNDOCUMENTED  STRIPE_KEY    src/payments.ts:14  (process.env.STRIPE_KEY)

✖ 1 error, 3 warnings
```

Layout rules:

- Header line, blank line, then sections.
- Section header: `{glyph} Errors ({n})` / `{glyph} Warnings ({n})`.
  Omitted when count is 0. No blank line between sections.
- Column widths are global across all findings in the report:
  `code_width = max(len(code))`, `key_width = max(len(key))`.
- Row: `  ` + code padded to `code_width` + `  ` + key padded to
  `key_width` + `  ` + detail.
- Detail for `UNDOCUMENTED`: `path:line` + two spaces + `(snippet)` (dim in
  color mode). Detail for everything else is the finding message.
- Blank line before the summary.
- Summary: glyph + pluralized counts, e.g. `✖ 4 errors, 1 warning`,
  `⚠ 1 warning`; red when there are errors, yellow for warnings only.
  With no findings there is no summary, only the success line.
- Section headers and tags: errors red, warnings yellow; keys bold.

### Error blocks

```text
envdock  error  .env:7
  Unclosed quote - multiline values are not supported in v1.
  Hint: Close the quote on the same line.
```

```text
envdock  error
  .env not found in D:\Projects\App
  Hint: run `envdock sync` to create it from .env.example, or pass --env-file.
```

- Header: bold `envdock`, two spaces, bold red `error`, optional two spaces and
  location (`<display>:<line>`).
- Message line indented two spaces; optional hint line
  `  Hint: <hint>` with `Hint:` dim.
- Multiple blocks are separated by one blank line.

### `sync` — already in sync

```text
envdock  sync  .env ← .env.example

✔ .env is already in sync with .env.example — nothing to append
```

### `sync` — dry run

```text
envdock  sync --dry-run  .env ← .env.example

Would append 2 keys to .env:
  + REDIS_URL=
  + SENTRY_DSN=

(dry run — no files changed)
```

When `.env` does not exist:

```text
Would create .env with 2 keys:
  + REDIS_URL=
  + SENTRY_DSN=
```

Singular: `1 key`. Footer is dim.

### `sync` — prompt screen and question

Existing `.env`:

```text
envdock  sync  .env ← .env.example

Missing from .env (2):
  + REDIS_URL=
  + SENTRY_DSN=

Append 2 keys to .env? A backup will be saved to .env.bak [y/N]
```

Question text (no trailing newline, flushed):
`Append {n} {key|keys} to {env_display}? A backup will be saved to {backup_display} [y/N] `
(proper pluralization: `1 key`, `2 keys`).

Missing `.env`:

```text
envdock  sync  .env ← .env.example

.env does not exist; it will be created with 2 keys:
  + REDIS_URL=
  + SENTRY_DSN=

Create .env with 2 keys? [y/N]
```

Question text (no trailing newline, flushed):
`Create {env_display} with {n} {key|keys}? [y/N] ` — for example
`Create .env with 2 keys? [y/N] `

The `+` prefix is green in color mode.

### `sync` — success

```text
✔ Backed up .env → .env.bak
✔ Appended 2 keys to .env
```

Created case (no backup line):

```text
✔ Created .env with 2 keys
```

All success lines are green.

### `sync` — aborted

```text
Aborted — no changes made.
```

Written after a declined prompt, EOF, or `Ctrl+C` (preceded by a newline when
the prompt did not receive one).

### Usage / I/O errors (stderr)

```text
envdock: error: --path requires --scan
envdock: error: stdin is not a TTY; re-run with --yes to confirm without prompting
envdock: error: I/O error: <details>
```

Plain text, no ANSI.

## 10. Edge-case decisions (locked)

| Situation | Behavior |
| --- | --- |
| `--strict` scope | Promotes every warning (`EXTRA`, `UNKNOWN_TYPE`, `UNDOCUMENTED`) to exit `1`. |
| Implicit check with `--yes`/`--dry-run` | Usage error exit `2`, message names the flag. |
| Missing `.env` / `.env.example` | Friendly error block, exit `1`. |
| Other OS / I/O errors | `envdock: error: ...` on stderr, exit `2`. |
| `sync` on broken file (parse error or duplicate keys) | Refuse, print error blocks, no writes, no backup, exit `1`. |
| Definition of empty | `value.strip() == ""`. |
| Quoting | Quotes special only at value start; trailing junk after closing quote is a parse error; comment may follow. |
| Hint attachment | Any `@type:` in the contiguous comment block directly above the key. |
| Unknown `@type:` | Warning, never fatal; still warned when example value is empty. |
| Hints with empty example value | Value type checks skipped; `UNKNOWN_TYPE` lint still applies. |
| Type error message | `expected <type>, got an invalid value` — never echoes the value. |
| Symbols on legacy console | ASCII fallback (`OK`/`ERR`/`WARN`, `<->`, `<-`, `->`, `-`). |
| `--dry-run` with `--yes` | `--dry-run` wins. |
| Prompt declined / EOF | Exit `0`, `Aborted — no changes made.` |
| `Ctrl+C` at prompt | Exit `130`, no changes. |
| Non-TTY stdin without `--yes` | Exit `2`, stderr message, nothing on stdout, no changes. |
| `.env` without trailing newline | Append adds newline(s) so exactly one blank line separates content. |
| `.env` with no newline at all | New line ending defaults to LF. |
| `.env.bak` is a directory | `IsADirectoryError` → exit `2`, `.env` unchanged. |
| `.env` missing during `sync` | Create with LF, UTF-8, no BOM, no backup. |
| `sync` exit code after write | `0` even if other validation issues remain. |
| Scan display paths | Prefixed with `--path` display value, POSIX slashes. |
| Dynamic env access in code | Ignored. |
| Values in reports | Never echoed from `.env`. |
| `NO_COLOR=""` (empty) | Does not disable color. |
| `NO_COLOR` non-empty | Disables color even on a TTY. |

## 11. Tests

`python -m unittest discover -s tests -v` must pass on Windows and Linux with
Python 3.11–3.14. Test modules:

| File | Covers |
| --- | --- |
| `tests/test_parser.py` | grammar, quotes/escapes, comments, errors, duplicates, hints |
| `tests/test_validator.py` | diff, empty rules, type rules, duplicates, ordering, scan findings |
| `tests/test_scanner.py` | every pattern, boundaries, extension/skip filters, paths, ordering |
| `tests/test_sync.py` | missing keys, create/append, CRLF/BOM/no-trailing-newline, backup, failure |
| `tests/test_reporter.py` | color/unicode detection, every report layout, prompts, error streams |
| `tests/test_cli.py` | end-to-end flows, exit codes, flags, scanning, sync prompts, color |
| `tests/test_meta.py` | version sync with `pyproject.toml`, entry point, stdlib-only imports |
