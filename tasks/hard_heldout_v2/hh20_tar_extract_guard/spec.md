# Task: `hh20_tar_extract_guard` — Safe Tar/PAX Archive Extractor & Path Sanitizer

Implement a 2-file security-hardened tar/PAX archive extractor and path sanitizer (`sanitizer.py`, `extractor.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `sanitizer.py`
- `class ArchiveSecurityError(ValueError): pass`
- `sanitize_member_path(raw_name: str, dest_root: Path) -> Path`:
  - Rejects:
    - Empty strings or NUL bytes (`\x00`)
    - Leading `/` (absolute POSIX paths) or Windows drive prefixes (`C:...`, `C:/...`)
    - Any backslash `\` (Windows path separator / traversal trick)
    - Any `".."` path component anywhere in the path
    - Paths resolving to `dest_root` itself (`"."` or `""` after stripping `./`) when called for a member file/link (for directories, `"."` may be skipped cleanly by the extractor, whereas `sanitize_member_path(".", root)` MUST raise `ArchiveSecurityError` or let's specify: `sanitize_member_path` strips harmless leading `./` prefixes like `./a/b.txt` -> `dest_root / "a/b.txt"`, rejects empty/root-only `.`, and verifies the resolved target is strictly inside `dest_root.resolve()`!).
  - Returns the resolved `Path` strictly inside `dest_root.resolve()`.
- `sanitize_mode(raw_mode: int, *, is_dir: bool = False) -> int`:
  - Strips dangerous special permission bits (`setuid 0o4000`, `setgid 0o2000`, `sticky 0o1000`) and world-writable bit (`0o002`).
  - Masks to `raw_mode & 0o0755`.
  - Ensures owner can always read/write (`| 0o600` for files; `| 0o700` for directories).

### 2. `extractor.py`
- `safe_extract_tar(tar_path: Path, dest_dir: Path, *, max_files: int = 500, max_total_bytes: int = 10_000_000, max_file_bytes: int = 5_000_000, allow_internal_symlinks: bool = False) -> dict[str, Any]`:
  - Validates limits (`max_files >= 1`, `max_total_bytes >= 0`, `max_file_bytes >= 0`, else `ValueError`).
  - Opens `tar_path` via `tarfile.open(tar_path, "r:*")` (supports uncompressed tar, `.tar.gz`, `.tar.bz2`, PAX headers!).
  - **Strict Security & Atomic Extraction Rules**:
    - Blocks ALL special entries: char devices (`ischr()`), block devices (`isblk()`), FIFOs (`isfifo()`), and any unknown/non-regular/non-dir/non-link entry (`ArchiveSecurityError`).
    - Blocks ALL path traversals, absolute paths, backslashes, NUL bytes via `sanitize_member_path`.
    - Blocks symlinks (`issym()`):
      - When `allow_internal_symlinks=False`: unconditionally raises `ArchiveSecurityError`!
      - When `allow_internal_symlinks=True`: rejects absolute `linkname`, NUL/backslash in `linkname`, or any target that resolves outside `dest_dir` (relative to the symlink's parent directory) OR creates a symlink-directory escape where another member extracts through a symlinked parent directory!
    - Blocks hardlinks (`islnk()`):
      - Validates `linkname` via `sanitize_member_path` AND requires that the target is a previously validated regular file inside the same archive (NEVER allows hardlinking outside root or to a directory/missing target!).
    - Rejects duplicate member paths (file/symlink/hardlink collisions) with `ArchiveSecurityError`.
    - Enforces `max_files` (counting regular files + links), per-file `max_file_bytes`, and cumulative `max_total_bytes` BOTH from tar headers AND by counting actual bytes streamed during copy (defeating decompression bombs!).
    - **Atomic staging with full rollback**: extracts into a temporary staging directory in `dest_dir.parent`, applies `sanitize_mode` to every extracted file/dir, and ONLY moves/commits into `dest_dir` once 100% of members pass validation and extraction! If ANY member fails, cleans up staging completely so `dest_dir` is NEVER partially modified (existing contents stay intact; non-existent `dest_dir` is NOT created!) and ZERO stray `.tmp`/`.bak`/`.journal`/`.orig` files remain!
  - Returns `{"extracted_files": sorted_rel_files, "extracted_dirs": sorted_rel_dirs, "total_bytes": total_bytes, "file_count": len(extracted_files)}`.

## Constraints
- Python 3.11+ standard library only (`tarfile`, `stat`, `os`, `shutil`, `tempfile`); NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
