# Task: `t08_diff_applier` — Multi-Hunk Unified Diff Applier

Fix and harden the buggy unified diff applier in `diff_applier.py` while preserving its public API using Python 3.11+ standard library only.

## Required Public API (`diff_applier.py`)

1. `apply_unified_diff(original_text: str, diff_text: str) -> str`:
   - Parses standard unified diff hunks (`@@ -old_start[,old_count] +new_start[,new_count] @@`), ignoring optional `--- ` / `+++ ` file header lines.
   - Correctly tracks **cumulative line offset drift** across multiple hunks when earlier hunks insert or delete lines.
   - Strictly verifies EVERY context (`' '`) and deletion (`'-'`) line against `original_text` (including line counts matching hunk header `old_count` and `new_count`).
   - Raises `ValueError` on:
     - Context or deletion line mismatch.
     - Malformed hunk headers, out-of-range hunk start, overlapping hunks, or zero hunks when `diff_text` is non-empty and invalid.
     - Hunk body counts disagreeing with declared header counts.
   - Handles `\ No newline at end of file` markers accurately:
     - Preserves whether the original file had a trailing newline, and updates trailing newline status when the final added/deleted line carries `\ No newline at end of file`.
   - Handles creating content from an empty file (`@@ -0,0 +1,N @@`) and deleting all content to empty (`@@ -1,N +0,0 @@`).

2. `apply_diff_to_file(file_path: str | Path, diff_text: str) -> None`:
   - Reads `file_path`, applies `apply_unified_diff`, and writes the result **atomically** (temp file in same directory + `os.replace`).
   - If `apply_unified_diff` raises `ValueError`, MUST NOT mutate `file_path` (remains byte-identical) and MUST leave ZERO `.tmp`/`.bak`/`.orig`/`.journal` files behind!

## Constraints
- Python 3.11+ standard library only, no `eval`/`exec`.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
