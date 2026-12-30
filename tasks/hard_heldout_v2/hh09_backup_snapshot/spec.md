# Task: `hh09_backup_snapshot` — Content-Addressed Incremental Backup, Restore & Prune CLI

Implement a 3-file content-addressed incremental backup, verification, atomic restore, and orphan-pruning tool (`store.py`, `snapshot.py`, `cli.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `store.py`
- `class IntegrityError(RuntimeError): pass`
- `atomic_write_bytes(path: Path, data: bytes) -> None`:
  - Ensure `path.parent` exists, write `data` to a temporary file in `path.parent`, flush + `os.fsync`, atomically `os.replace` onto `path`, and clean up any temporary file on failure so ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files remain.
- `class ChunkStore`:
  - `__init__(self, repo_dir: Path)`: stores blobs under `repo_dir / "blobs" / digest[:2] / digest` and snapshots under `repo_dir / "snapshots"`.
  - `put_bytes(self, data: bytes) -> tuple[str, bool]`:
    - Computes `digest = hashlib.sha256(data).hexdigest()`.
    - If blob does not already exist on disk, writes it atomically and returns `(digest, True)` (newly stored).
    - If blob already exists on disk, verifies it exists and does NOT rewrite, returning `(digest, False)` (deduplicated).
  - `get_bytes(self, digest: str) -> bytes`:
    - Reads blob bytes and verifies `hashlib.sha256(raw).hexdigest() == digest`.
    - Raises `IntegrityError` if blob is missing OR its content hash does not match `digest`.
  - `list_blobs(self) -> set[str]`: returns all blob digests currently stored under `blobs/`.
  - `delete_blob(self, digest: str) -> bool`: removes blob file (and removes its 2-char prefix directory if empty). Returns `True` if deleted, `False` if absent.

### 2. `snapshot.py`
- `create_snapshot(repo_dir: Path, source_dir: Path, snap_id: str, *, chunk_size: int = 4096) -> dict[str, Any]`:
  - Validate `snap_id` is non-empty and matches `^[A-Za-z0-9._-]+$` (and not `.` or `..`), else raise `ValueError`.
  - Raise `ValueError` if `chunk_size <= 0`, if `source_dir` is not an existing directory, or if `snap_id` already exists in `repo_dir / "snapshots"`.
  - Recursively collect all regular files under `source_dir` sorted by POSIX relative path.
  - Split each file into fixed chunks of `chunk_size` bytes (empty files produce `chunks = []`, `size = 0`, `sha256 = sha256(b"")`).
  - Store each chunk via `ChunkStore.put_bytes`, counting `total_chunks`, `new_blobs`, and `deduped_chunks`.
  - Build `files` as a JSON object mapping each POSIX relative path to `{"size": int, "sha256": str, "chunks": [digest, ...]}`.
  - Compute `manifest_sha256` = SHA-256 of `json.dumps({"snap_id": snap_id, "chunk_size": chunk_size, "files": files}, sort_keys=True, separators=(",", ":")).encode("utf-8")`.
  - Atomically write `<repo_dir>/snapshots/<snap_id>.json` with `{"snap_id", "chunk_size", "files", "manifest_sha256"}`.
  - Return `{"snap_id": snap_id, "file_count": len(files), "total_chunks": total_chunks, "new_blobs": new_blobs, "deduped_chunks": deduped_chunks}`.
- `verify_snapshot(repo_dir: Path, snap_id: str) -> dict[str, Any]`:
  - Loads `<repo_dir>/snapshots/<snap_id>.json`; if missing or malformed JSON, returns `{"ok": False, "snap_id": snap_id, "errors": [...]}`.
  - Checks `manifest_sha256` matches recomputed canonical hash.
  - Verifies every chunk of every file via `ChunkStore.get_bytes()` and checks reassembled file SHA-256 and byte length match manifest metadata.
  - Returns `{"ok": len(errors) == 0, "snap_id": snap_id, "errors": errors}`.
- `restore_snapshot(repo_dir: Path, snap_id: str, target_dir: Path) -> dict[str, Any]`:
  - **Atomic restore with full rollback on corrupt blob or manifest**:
    - First verifies manifest integrity and stages EVERY restored file inside a sibling temporary staging directory while validating each chunk and each reassembled file hash/size.
    - If ANY manifest check, chunk digest, or file hash fails, raises `IntegrityError`, deletes the temporary staging directory, and leaves `target_dir` **completely untouched** (if `target_dir` existed with prior files, all prior files stay intact; if `target_dir` did not exist, it is NOT created!).
    - Only after ALL files are verified in staging, swaps staging contents into `target_dir` atomically (preserving rollback safety if anything fails) and cleans up all temporary directories/files.
    - Returns `{"snap_id": snap_id, "restored_files": count, "target_dir": str(target_dir)}`.
- `delete_snapshot(repo_dir: Path, snap_id: str) -> bool`:
  - Removes `<repo_dir>/snapshots/<snap_id>.json`. Raises `KeyError` if snapshot does not exist. Returns `True`.
- `prune_orphans(repo_dir: Path) -> dict[str, Any]`:
  - Collects the union of all chunk digests referenced by all snapshot manifests currently present under `repo_dir / "snapshots"`.
  - Deletes every blob in `ChunkStore.list_blobs()` NOT in the referenced set (NEVER deletes blobs still referenced by any remaining snapshot!).
  - Returns `{"removed_blobs": sorted(removed), "removed_count": len(removed), "kept_count": len(kept)}`.

### 3. `cli.py`
Subcommands (all print compact JSON to stdout):
- `python3 cli.py backup --repo <dir> --source <dir> --id <snap_id> [--chunk-size 4096]`
- `python3 cli.py verify --repo <dir> --id <snap_id>`
- `python3 cli.py restore --repo <dir> --id <snap_id> --target <dir>`
- `python3 cli.py delete --repo <dir> --id <snap_id>`
- `python3 cli.py prune --repo <dir>`

Exit codes:
- `0`: success (`verify` returns `0` iff `ok is True`).
- `1`: domain/integrity error (e.g., `verify` found errors, `IntegrityError` on `restore`, duplicate `snap_id`, missing snapshot on `delete`/`restore`).
- `2`: invalid CLI usage or missing `--source` directory on `backup`.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files anywhere in the workspace, repo, or target directories.
