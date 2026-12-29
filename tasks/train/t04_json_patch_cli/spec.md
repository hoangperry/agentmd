# Task: `t04_json_patch_cli` — RFC 6902 JSON Patch CLI & Library

Implement an atomic, rollback-safe RFC 6902 JSON Patch library and CLI in `json_patch_cli.py` using Python 3.11+ standard library only.

## Required Public API & CLI (`json_patch_cli.py`)

1. `apply_patch(doc, ops: list[dict])`:
   - Applies a list of RFC 6902 operations to a **deep copy** of `doc` and returns the patched document (NEVER mutating `doc` on either success or failure).
   - Supported operations: `add`, `remove`, `replace`, `move`, `test`.
   - **JSON Pointer (RFC 6901):**
     - Root pointer is `""`. Non-empty pointers MUST start with `"/"`.
     - Unescape tokens in exact RFC 6901 order: `"~1"` -> `"/"`, then `"~0"` -> `"~"` (so `"~01"` unescapes to `"~1"`, NOT `"/"`!).
     - For arrays:
       - Only non-negative canonical decimal indices (`"0"`, `"1"`, `"10"`, ...) are valid; reject leading zeros (`"01"`) and negative indices (`"-1"`).
       - `"-"` is valid ONLY as the final token of `add` (appends to array).
       - For `add` at index `i`: `0 <= i <= len(arr)` (inserts at `i`).
       - For `remove`/`replace`/`test` at index `i`: `0 <= i < len(arr)`.
   - **`replace`:** Target location MUST already exist (cannot create a new object key).
   - **`move`:** Must reject moving a path into itself or a proper child of itself (e.g. `from="/a"`, `path="/a/b"`).
   - **`test`:** Deep JSON equality that **strictly distinguishes booleans from numbers** (`True != 1`, `False != 0`, `1 == 1.0` is acceptable, nested dicts/lists compared recursively).
   - Raises `ValueError` on any invalid op, missing target, failed `test`, or invalid pointer.

2. CLI: `python3 json_patch_cli.py <doc_path> <patch_path> [--in-place]`
   - Without `--in-place`: prints patched JSON to stdout and exits `0`.
   - With `--in-place`: writes patched JSON atomically via temp file in same directory + `os.replace`, leaving ZERO stray `.tmp`/`.bak`/`.journal` files.
   - If ANY op fails (including a `test` failure after earlier ops), prints an error to stderr, leaves `<doc_path>` completely untouched (byte-identical), leaves zero stray temp files, and exits `1`.

## Constraints
- Python 3.11+ standard library only, no `eval`/`exec`.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
