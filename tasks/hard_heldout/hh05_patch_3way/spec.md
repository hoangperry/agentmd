# Task: `hh05_patch_3way` — Line-Based 3-Way Merge & Conflict Resolver

Implement a 3-file line-based 3-way merge and conflict resolution tool (`diff3.py`, `merger.py`, `cli.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `diff3.py`
- `@dataclass(frozen=True) class MergeChunk`:
  - `kind: str` (`"ok"` or `"conflict"`)
  - `lines: tuple[str, ...]` (for `"ok"`, the resolved lines; for `"conflict"`, empty or base lines)
  - `ours: tuple[str, ...] = ()` (populated on `"conflict"`)
  - `theirs: tuple[str, ...] = ()` (populated on `"conflict"`)
  - `base: tuple[str, ...] = ()` (populated on `"conflict"`)
- `compute_lcs_ops(base_lines: Sequence[str], target_lines: Sequence[str]) -> list[tuple[str, int, int, int, int]]`:
  - Compute minimal LCS-based line alignment opcodes `(tag, i1, i2, j1, j2)` where `tag in {"equal", "replace", "insert", "delete"}`.
- `diff3_chunks(base_lines: Sequence[str], ours_lines: Sequence[str], theirs_lines: Sequence[str]) -> list[MergeChunk]`:
  - Align `ours` and `theirs` against `base` and produce merged `MergeChunk`s:
    - Unchanged regions -> `MergeChunk("ok", ...)`
    - Non-overlapping simultaneous edits -> auto-merged cleanly into `MergeChunk("ok", ...)`
    - **False-conflict suppression**: when BOTH sides apply the exact same change over an overlapping base region (`ours_chunk == theirs_chunk`), emit `MergeChunk("ok", ours_chunk)` with ZERO conflict!
    - Genuine overlapping differing edits -> emit `MergeChunk("conflict", (), ours=..., theirs=..., base=...)`.

### 2. `merger.py`
- `@dataclass(frozen=True) class MergeResult`:
  - `merged_text: str`
  - `has_conflicts: bool`
  - `conflict_count: int`
  - `chunks: tuple[MergeChunk, ...]`
- `merge_texts(base: str, ours: str, theirs: str, *, ours_label: str = "OURS", theirs_label: str = "THEIRS", strategy: str = "markers") -> MergeResult`:
  - `strategy` in `{"markers", "ours", "theirs"}` (raise `ValueError` otherwise).
  - For `strategy == "markers"`: render conflict chunks with exact markers:
    ```
    <<<<<<< <ours_label>
    ...ours lines...
    =======
    ...theirs lines...
    >>>>>>> <theirs_label>
    ```
    and set `has_conflicts = conflict_count > 0`.
  - For `strategy == "ours"` / `"theirs"`: resolve conflicts automatically using that side's lines while still reporting `conflict_count` (and `has_conflicts = False` since conflicts were resolved cleanly by policy!).
- `merge_files(base_path: Path, ours_path: Path, theirs_path: Path, out_path: Path, *, ours_label: str = "OURS", theirs_label: str = "THEIRS", strategy: str = "markers") -> MergeResult`:
  - Read UTF-8 inputs, run `merge_texts(...)`, and write `merged_text` to `out_path` **atomically** (temp file in `out_path.parent` + flush + `os.fsync` + `os.replace`, cleaning up on error, leaving ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files!).

### 3. `cli.py`
`python3 cli.py --base <file> --ours <file> --theirs <file> --out <file> [--ours-label OURS] [--theirs-label THEIRS] [--strategy markers|ours|theirs]`
- Runs `merge_files(...)`.
- Prints compact JSON `{"has_conflicts": <bool>, "conflict_count": <int>, "out": "<path>"}` to stdout.
- Exits `0` if `not result.has_conflicts`, `1` if `result.has_conflicts` (still having atomically written the conflict-marked file to `--out`), or `2` on invalid args / missing input files!

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
