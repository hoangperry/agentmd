# Task: `h02_ini_roundtrip` — Lossless INI Parser & Roundtrip Serializer

Implement a lossless INI document parser and serializer in `ini_roundtrip.py` using Python 3.11+ standard library only.

## Required Public API (`ini_roundtrip.py`)

`class IniDocument`:
- `@classmethod def loads(cls, text: str) -> IniDocument`
  - Parses sections `[section_name]` and `key = value` pairs while preserving:
    - Exact comment lines (`# ...` and `; ...`) and blank lines in their original positions.
    - Original section order and key order.
    - Exact key case sensitivity (do NOT silently lowercase keys!).
  - Supports double-quoted values (`key = "hello # not comment\nworld"`) with escape sequences `\\`, `\"`, `\n`, `\t`, `\#`, `\;`.
  - Strips inline comments (`#` or `;`) ONLY when outside quotes (and NOT escaped by `\`).
  - Raises `ValueError` on malformed section header (unclosed `[`), unterminated quoted string, or non-comment line without `=` outside/inside section.
- `def dumps(self) -> str`
  - Serializes the document back to INI text, preserving untouched lines, comments, blank lines, section order, and key order.
- `def get(self, section: str, key: str, default: str | None = None) -> str | None`
  - Returns the decoded/unescaped string value, or `default` if absent.
- `def get_int(self, section: str, key: str) -> int`
  - Parses strict base-10 integer (rejects floats or missing keys with `ValueError`/`KeyError` -> raise `ValueError` on bad format and `KeyError` on missing key).
- `def get_bool(self, section: str, key: str) -> bool`
  - Strict boolean parsing (case-insensitive): `true`/`yes`/`on`/`1` -> `True`; `false`/`no`/`off`/`0` -> `False`; raises `ValueError` for anything else and `KeyError` if missing.
- `def set(self, section: str, key: str, value: str) -> None`
  - Updates `key` in place within `section` (preserving surrounding comments and key order), or appends `key` at the end of `section` if new, or appends a new `[section]` block at the end of the document if `section` does not exist.
  - Automatically quotes & escapes `value` whenever it contains `#`, `;`, `\n`, `\t`, `"`, `\`, or leading/trailing whitespace so `IniDocument.loads(doc.dumps()).get(section, key) == value` ALWAYS holds losslessly!

## Constraints
- Python 3.11+ standard library only, no `eval`/`exec`.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
