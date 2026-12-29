# Task: `t05_safe_html_json` — Safe JSON Embedding for HTML `<script>` Tags

Implement safe JSON-in-HTML `<script>` serialization in `safe_html_json.py` using Python 3.11+ standard library only.

## Required Public API (`safe_html_json.py`)

1. `dumps_for_script(obj, *, sort_keys: bool = False) -> str`:
   - Serializes `obj` to **strict RFC 8259 JSON** (must reject `NaN`, `Infinity`, `-Infinity` by passing `allow_nan=False`).
   - MUST neutralize ALL HTML `<script>` breakout and JS line-terminator hazards using valid JSON unicode escapes (NEVER HTML entities like `&lt;` which corrupt string payloads when parsed with `json.loads`!):
     - `<` -> `\u003c` (neutralizes `</script>`, `<!--`, `<script>`, case-insensitively)
     - `>` -> `\u003e` (neutralizes `-->`)
     - `&` -> `\u0026` (prevents entity re-interpretation in XHTML/HTML parsers)
     - `\u2028` (Line Separator) -> `\u2028` escaped as `\\u2028`
     - `\u2029` (Paragraph Separator) -> `\u2029` escaped as `\\u2029`
   - Must preserve non-ASCII Unicode text cleanly (`ensure_ascii=False` except for `\u2028`/`\u2029` and HTML hazard chars) OR escape cleanly so that `json.loads(dumps_for_script(obj)) == obj` ALWAYS holds!
   - Wait: verify `json.loads(output) == obj` for nested dicts, lists, unicode strings, keys containing `</script>`, and values containing `<!--`, `-->`, `\u2028`, `\u2029`.

2. `render_script_tag(obj, *, element_id: str, sort_keys: bool = False) -> str`:
   - Validates `element_id` strictly against `^[A-Za-z][A-Za-z0-9_:-]*$` (raises `ValueError` otherwise to prevent attribute injection!).
   - Returns `<script id="<element_id>" type="application/json"><safe_json></script>`.
   - Output MUST NOT contain literal `</script` (case-insensitive) anywhere inside the JSON payload, nor `<!--`, `-->`, raw U+2028, or raw U+2029.

## Constraints
- Python 3.11+ standard library only, no `eval`/`exec`.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
