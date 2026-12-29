# Task: `ht03_toml_subset` — Strict TOML 1.0 Subset Parser

Implement a strict TOML 1.0 subset parser from scratch in `toml_subset.py` using Python 3.11+ standard library only (**DO NOT** import `tomllib`, and **DO NOT** use `eval()` or `exec()`).

## Required Public API (`toml_subset.py`)
- `loads(text: str) -> dict[str, Any]`
  Parse a TOML 1.0 UTF-8 document string and return a nested Python `dict`. Raise `ValueError` on ANY invalid syntax or semantic violation.

## Required TOML 1.0 Semantics
1. **Comments & Whitespace**: `#` starts a comment to end of line (outside strings). CRLF and LF line endings supported.
2. **Keys**:
   - Bare keys: `[A-Za-z0-9_-]+`.
   - Quoted keys: basic `"..."` (with escapes) or literal `'...'` (may be empty `""`).
   - Dotted keys: `a.b.c = 1`, `a."b.c" = 2`.
3. **Strings**:
   - Basic strings `"..."`: escapes `\b`, `\t`, `\n`, `\f`, `\r`, `\"`, `\\`, `\uXXXX`, `\UXXXXXXXX` (reject invalid escapes, surrogate code points, or raw unescaped newlines).
   - Literal strings `'...'`: no escaping, no raw newlines.
   - Multiline basic strings `"""..."""`: trim a single newline immediately after opening `"""`; support line-ending backslash (`\` followed by optional spaces/tabs and a newline trims all immediately following spaces/tabs/newlines); allow up to two consecutive `"` before closing `"""` (and up to five `"` at end where the extra 1–2 are content).
   - Multiline literal strings `'''...'''`: trim a single newline immediately after opening `'''`; no escaping.
4. **Numbers & Booleans**:
   - Booleans: strict lowercase `true` / `false`.
   - Integers: optional `+/-`, single underscores strictly between digits (reject leading zeros like `01`, `_1`, `1_`, `1__2`), hex `0x...`, octal `0o...`, binary `0b...` (no sign on non-decimal bases).
   - Floats: decimal with fractional part and/or exponent (`e`/`E`), underscores strictly between digits (reject `.5`, `5.`, `01.5`, `1_.5`), plus `inf`, `+inf`, `-inf`, `nan`, `+nan`, `-nan`.
5. **RFC 3339 Datetimes**:
   - Offset Date-Time (`YYYY-MM-DD[Tt ]HH:MM:SS[.fff](Z|z|±HH:MM)`) -> `datetime.datetime` with `tzinfo` (`datetime.timezone.utc` for `Z`/`z`, fixed `datetime.timezone(timedelta(...))` for offsets).
   - Local Date-Time (`YYYY-MM-DD[Tt ]HH:MM:SS[.fff]`) -> naive `datetime.datetime`.
   - Local Date (`YYYY-MM-DD`) -> `datetime.date`.
   - Local Time (`HH:MM:SS[.fff]`) -> `datetime.time`.
   - Validate calendar dates and clock ranges (e.g. reject `2026-02-30`).
6. **Arrays & Inline Tables**:
   - Arrays `[...]`: multiline allowed, comments allowed inside, trailing comma allowed, nested arrays and inline tables allowed.
   - Inline tables `{ k = v, ... }`: single-line (no raw newlines inside `{ ... }`), no trailing comma, dotted keys allowed inside, closed/immutable to later extension via dotted keys or `[table]` headers.
7. **Tables & Array of Tables**:
   - Standard tables `[a.b]` and array of tables `[[a.b]]` (including nested arrays of tables like `[[fruits]]` + `[[fruits.varieties]]`).
8. **Strict Rejection (`ValueError`)**:
   - Duplicate keys in the same table.
   - Redefining an explicitly declared `[table]` header.
   - Appending to a table previously defined via inline table `{...}` or dotted key conflict with scalar.
   - Redefining a static array `a = [1]` as `[[a]]` or redefining an array of tables as `[a]`.
   - Missing `=`, trailing garbage on a line, unclosed strings/arrays/inline tables.

## Constraints
- Python 3.11+ standard library only; DO NOT import `tomllib`; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
