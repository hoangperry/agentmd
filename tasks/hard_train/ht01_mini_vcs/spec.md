# Task: `ht01_mini_vcs` — Content-Addressed Mini-VCS

Implement a 4-file content-addressed mini version control system (`store.py`, `index.py`, `merge.py`, `cli.py`) using Python 3.11+ standard library only.

## Repository Layout
A repository rooted at `repo_root` stores metadata under `<repo_root>/.mvcs/`:
- `objects/<sha256>`: content-addressed objects whose raw bytes are `f"{obj_type}\x00".encode("utf-8") + data` where `obj_type` is `"blob"`, `"tree"`, or `"commit"`, and `<sha256>` is the lowercase hex SHA-256 of those exact raw bytes.
- `refs/heads/<branch>`: UTF-8 file containing `<commit_oid>\n`.
- `HEAD`: UTF-8 file containing `ref: refs/heads/<branch>\n` (initial branch is `main`).
- `index.json`: UTF-8 JSON object mapping normalized POSIX relative paths (`"dir/file.txt"`) to blob SHA-256 hex strings.

All writes to objects, `index.json`, refs, `HEAD`, and checked-out files MUST be atomic (write temp file in same directory + `os.replace`, cleaning up temp files on failure) and leave ZERO stray `.tmp`, `.bak`, `.journal`, `.orig`, or `.lock` files anywhere in the repo or workspace.

## Required Module APIs

### 1. `store.py`
- `init_repo(repo_root: Path) -> Path`: initialize `.mvcs/` (idempotent if already initialized); return `.mvcs` path.
- `write_object(repo_root: Path, obj_type: str, data: bytes) -> str`: validate `obj_type in {"blob", "tree", "commit"}`, store atomically, return hex SHA-256.
- `read_object(repo_root: Path, oid: str) -> tuple[str, bytes]`: read object and verify its SHA-256 matches `oid`; raise `ValueError` if missing, malformed, or corrupted.
- `write_tree(repo_root: Path, entries: dict[str, str]) -> str`: serialize sorted `{posix_rel_path: blob_oid}` as canonical UTF-8 JSON (`sort_keys=True`) and store as `"tree"` object.
- `read_tree(repo_root: Path, tree_oid: str) -> dict[str, str]`: read and validate `"tree"` object.
- `write_commit(repo_root: Path, tree_oid: str, parents: list[str], message: str) -> str`: store canonical UTF-8 JSON `{"tree": tree_oid, "parents": list(parents), "message": message}` as `"commit"` object.
- `read_commit(repo_root: Path, commit_oid: str) -> dict[str, Any]`: read and validate `"commit"` object.
- `get_head_branch(repo_root: Path) -> str`: return active branch name from `HEAD`.
- `resolve_branch(repo_root: Path, branch: str) -> str | None`: return commit OID or `None` if branch ref does not exist.
- `resolve_head(repo_root: Path) -> str | None`: return current HEAD commit OID or `None` if unborn.
- `update_branch(repo_root: Path, branch: str, commit_oid: str) -> None`: atomically write branch ref.
- `set_head_branch(repo_root: Path, branch: str) -> None`: atomically set `HEAD` to `ref: refs/heads/<branch>\n`.

### 2. `index.py`
- `load_index(repo_root: Path) -> dict[str, str]` and `save_index(repo_root: Path, entries: dict[str, str]) -> None`.
- `stage_file(repo_root: Path, rel_path: str) -> str`: normalize to POSIX relative path (reject absolute paths, `..`, or `.mvcs` paths with `ValueError`), read file bytes, store blob object, update `index.json` atomically, return blob OID.
- `is_working_tree_dirty(repo_root: Path) -> bool`: return `True` if:
  1. Index differs from HEAD tree (staged uncommitted changes), OR
  2. Any file in index or HEAD tree is missing or has different bytes on disk than its recorded blob OID.
- `commit_staged(repo_root: Path, message: str) -> str`: require non-empty `message` (else `ValueError`), require non-empty index on initial commit or tree change vs HEAD (else `ValueError`), create tree & commit with `[head_oid]` (or `[]` if unborn), update current branch atomically, return commit OID.
- `log_history(repo_root: Path, branch: str | None = None) -> list[dict[str, Any]]`: traverse commit ancestry from `branch` (or current HEAD) newest-first (following parents without duplicates; primary parent first), returning dicts `{"oid", "tree", "parents", "message"}`.
- `create_branch(repo_root: Path, name: str) -> str`: create new branch at HEAD commit; raise `ValueError` if HEAD is unborn, name is invalid, or branch already exists.
- `checkout_branch(repo_root: Path, name: str) -> None`:
  - Raise `ValueError` if branch does not exist.
  - Refuse with `RuntimeError` if `is_working_tree_dirty(repo_root)` is `True` OR if an untracked file in the working tree would be overwritten by target tree — MUST NOT partially overwrite any file, index, or `HEAD`!
  - Otherwise cleanly update working tree (delete files tracked in old HEAD not in target tree, write target tree files, update `index.json`, update `HEAD`).

### 3. `merge.py`
- `find_merge_base(repo_root: Path, oid_a: str, oid_b: str) -> str | None`: nearest common ancestor in commit DAG.
- `merge_lines_3way(base: str, ours: str, theirs: str, ours_label: str = "HEAD", theirs_label: str = "MERGE_HEAD") -> tuple[str, bool]`:
  - Return `(merged_text, has_conflict)`.
  - If `ours == theirs` -> `(ours, False)`; if `ours == base` -> `(theirs, False)`; if `theirs == base` -> `(ours, False)`.
  - Non-overlapping edits on distinct lines MUST merge cleanly with `has_conflict=False`.
  - Overlapping conflicting edits MUST emit exact conflict markers:
    ```
    <<<<<<< <ours_label>
    ...ours lines...
    =======
    ...theirs lines...
    >>>>>>> <theirs_label>
    ```
    and return `has_conflict=True`.
- `merge_branch(repo_root: Path, branch_name: str) -> dict[str, Any]`:
  - Refuse with `RuntimeError` if working tree is dirty.
  - Raise `ValueError` if target branch does not exist or HEAD is unborn.
  - Already up-to-date (`base == theirs`): return `{"status": "up_to_date", "commit": ours_oid, "conflicts": []}`.
  - Fast-forward (`base == ours`): update working tree, index, and current branch ref to `theirs_oid`; return `{"status": "fast_forward", "commit": theirs_oid, "conflicts": []}`.
  - Clean 3-way merge: apply merged files, update index, create 2-parent merge commit `[ours_oid, theirs_oid]`; return `{"status": "merged", "commit": new_oid, "conflicts": []}`.
  - Conflicted 3-way merge: write conflict markers (with `ours_label=current_branch`, `theirs_label=branch_name`) to working tree for conflicting paths, apply non-conflicting paths, do NOT advance branch ref; return `{"status": "conflict", "commit": None, "conflicts": sorted_conflict_paths}`.

### 4. `cli.py`
`python3 cli.py --repo <dir> <subcommand> ...`:
- `init`
- `add <rel_path>`
- `commit -m <message>` (prints commit OID)
- `branch <name>`
- `checkout <name>`
- `merge <name>` (prints JSON result; exit `0` unless status is `"conflict"` or error -> exit `1`)
- `log` (prints JSON list of commit dicts)

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Zero stray `.tmp`, `.bak`, `.journal`, `.orig`, or `.lock` files.
