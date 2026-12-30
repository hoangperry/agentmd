# Task: `hh18_safe_yaml_subset` — Safe YAML-Subset Parser & Canonical Emitter

Implement a 2-file strict safe YAML-subset parser and canonical emitter (`parser.py`, `emitter.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `parser.py`
- `class YamlError(ValueError): pass`
- `class YamlSecurityError(YamlError): pass`
- `safe_load_yaml(text: str, *, max_depth: int = 16, max_nodes: int = 500, max_alias_expansions: int = 64) -> Any`:
  - Parses a safe YAML subset:
    - Block mappings (`key: value`, nested `key:\n  sub: val`) and block sequences (`- item`, nested `- subkey: val`).
    - Inline flow sequences `[a, b, c]` and inline flow mappings `{k1: v1, k2: v2}` (including nested flow collections and alias items).
    - Scalars:
      - `null`, `~`, or empty value -> `None`
      - `true` / `false` (exact lowercase) -> `bool`
      - Base-10 integers (e.g. `0`, `-42`, `100`) -> `int`
      - Base-10 floats (e.g. `3.14`, `-0.5`) -> `float`
      - Single-quoted `'...'` (`''` -> `'`) and double-quoted `"..."` (`\"`, `\\`, `\n`, `\t`, `\r`) -> `str`
      - Unquoted strings (stripping trailing `# comment` outside quotes) -> `str`
    - Block scalars:
      - `|` (literal, preserves newlines with single trailing `\n`), `|-` (literal strip, no trailing `\n`)
      - `>` (folded, joins consecutive non-empty lines with a single space while preserving blank lines as `\n`, single trailing `\n`), `>-` (folded strip, no trailing `\n`)
    - Anchors `&name` and aliases `*name` (supports anchored scalars, mappings, and sequences, producing independent deep copies when dereferenced!). Raises `YamlError` on unknown `*name`.
  - **Strict Syntax & Security Defenses**:
    - Rejects tab indentation (`\t` in leading indentation) with `YamlError`.
    - Rejects duplicate keys in the same mapping with `YamlError`.
    - Rejects ANY YAML tag (`!tag`, `!!python/object:...`, etc.) with `YamlSecurityError`!
    - Enforces `max_depth` nesting limit (raises `YamlSecurityError` if exceeded).
    - Enforces `max_nodes` total created/expanded node budget AND `max_alias_expansions` total alias dereferences (raises `YamlSecurityError` immediately to defeat Billion-Laughs exponential alias expansion bombs BEFORE memory exhaustion!).

### 2. `emitter.py`
- `dump_canonical_yaml(obj: Any, *, indent: int = 2) -> str`:
  - Emits deterministic canonical YAML (sorted mapping keys, consistent `indent`-space indentation, ending with a single `\n`).
  - Properly quotes strings that would otherwise parse as `bool`, `null`/`~`, numbers, empty string, or contain YAML-special syntax (`:`, `#`, leading/trailing spaces, brackets/braces, quotes, leading `-`/`&`/`*`/`!`).
  - Uses literal block scalar (`|` / `|-`) or double-quoted escapes for multiline strings so `safe_load_yaml(dump_canonical_yaml(obj)) == obj` round-trips cleanly!
  - Rejects unsupported types (non-JSON/YAML primitives like sets/functions) with `TypeError`.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
