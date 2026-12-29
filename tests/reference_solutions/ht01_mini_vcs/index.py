"""Reference implementation: staging index, commits, branches, and safe checkout."""

from __future__ import annotations

import hashlib
import json
from collections import deque
from pathlib import Path, PurePosixPath
from typing import Any

from store import (
    atomic_write_bytes,
    atomic_write_text,
    get_head_branch,
    read_commit,
    read_object,
    read_tree,
    resolve_branch,
    resolve_head,
    set_head_branch,
    update_branch,
    write_commit,
    write_object,
    write_tree,
)


def normalize_rel_path(rel_path: str) -> str:
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise ValueError("Path must be a non-empty string")
    if rel_path.startswith("/") or rel_path.startswith("\\"):
        raise ValueError(f"Absolute path disallowed: {rel_path!r}")
    normalized = rel_path.replace("\\", "/")
    pure = PurePosixPath(normalized)
    parts = pure.parts
    if not parts or any(p in {"..", ""} for p in parts) or parts[0] == ".mvcs":
        raise ValueError(f"Unsafe or reserved path: {rel_path!r}")
    return pure.as_posix()


def _blob_oid_of_bytes(data: bytes) -> str:
    return hashlib.sha256(b"blob\x00" + data).hexdigest()


def load_index(repo_root: Path) -> dict[str, str]:
    idx = Path(repo_root) / ".mvcs" / "index.json"
    if not idx.is_file():
        return {}
    return dict(json.loads(idx.read_text(encoding="utf-8")))


def save_index(repo_root: Path, entries: dict[str, str]) -> None:
    idx = Path(repo_root) / ".mvcs" / "index.json"
    atomic_write_text(idx, json.dumps(dict(sorted(entries.items())), sort_keys=True, indent=2) + "\n")


def stage_file(repo_root: Path, rel_path: str) -> str:
    root = Path(repo_root).resolve()
    norm = normalize_rel_path(rel_path)
    full = (root / norm).resolve()
    if not full.is_relative_to(root) or not full.is_file():
        raise ValueError(f"File does not exist inside repo: {rel_path!r}")
    data = full.read_bytes()
    oid = write_object(root, "blob", data)
    idx = load_index(root)
    idx[norm] = oid
    save_index(root, idx)
    return oid


def _head_tree(repo_root: Path) -> dict[str, str]:
    head_oid = resolve_head(repo_root)
    if not head_oid:
        return {}
    return read_tree(repo_root, read_commit(repo_root, head_oid)["tree"])


def is_working_tree_dirty(repo_root: Path) -> bool:
    root = Path(repo_root)
    head_tree = _head_tree(root)
    idx = load_index(root)
    if idx != head_tree:
        return True
    tracked = set(head_tree.keys()) | set(idx.keys())
    for rel in tracked:
        expected_oid = idx.get(rel, head_tree.get(rel))
        fpath = root / rel
        if not fpath.is_file():
            return True
        if _blob_oid_of_bytes(fpath.read_bytes()) != expected_oid:
            return True
    return False


def commit_staged(repo_root: Path, message: str) -> str:
    if not isinstance(message, str) or not message.strip():
        raise ValueError("Commit message must be non-empty")
    root = Path(repo_root)
    idx = load_index(root)
    head_oid = resolve_head(root)
    if head_oid is None:
        if not idx:
            raise ValueError("Cannot create initial commit with empty index")
    else:
        if idx == _head_tree(root):
            raise ValueError("Nothing to commit (index matches HEAD)")
    tree_oid = write_tree(root, idx)
    parents = [head_oid] if head_oid else []
    oid = write_commit(root, tree_oid, parents, message)
    update_branch(root, get_head_branch(root), oid)
    return oid


def log_history(repo_root: Path, branch: str | None = None) -> list[dict[str, Any]]:
    start = resolve_branch(repo_root, branch) if branch is not None else resolve_head(repo_root)
    if not start:
        return []
    visited: set[str] = set()
    queue: deque[str] = deque([start])
    out: list[dict[str, Any]] = []
    while queue:
        oid = queue.popleft()
        if oid in visited:
            continue
        visited.add(oid)
        c = read_commit(repo_root, oid)
        out.append(
            {
                "oid": oid,
                "tree": c["tree"],
                "parents": list(c["parents"]),
                "message": c["message"],
            }
        )
        for parent in c["parents"]:
            if parent not in visited:
                queue.append(parent)
    return out


def create_branch(repo_root: Path, name: str) -> str:
    if not isinstance(name, str) or not name.strip() or ".." in name or "/" in name or "\\" in name:
        raise ValueError(f"Invalid branch name: {name!r}")
    head_oid = resolve_head(repo_root)
    if not head_oid:
        raise ValueError("Cannot create branch on unborn HEAD")
    if resolve_branch(repo_root, name) is not None:
        raise ValueError(f"Branch already exists: {name!r}")
    update_branch(repo_root, name, head_oid)
    return head_oid


def _cleanup_empty_dirs(root: Path, rel_path: str) -> None:
    parent = (root / rel_path).parent
    while parent != root and parent.is_dir():
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def apply_tree_to_workspace(
    repo_root: Path,
    old_tree: dict[str, str],
    target_tree: dict[str, str],
) -> None:
    root = Path(repo_root)
    # Check untracked collisions before modifying anything!
    for rel in target_tree:
        if rel not in old_tree and (root / rel).exists():
            raise RuntimeError(f"Untracked working tree file would be overwritten: {rel}")

    # Pre-read all target blobs so any object error aborts before mutation.
    target_bytes: dict[str, bytes] = {}
    for rel, blob_oid in target_tree.items():
        obj_type, data = read_object(root, blob_oid)
        if obj_type != "blob":
            raise ValueError(f"Tree entry {rel} is not a blob")
        target_bytes[rel] = data

    for rel in sorted(old_tree):
        if rel not in target_tree:
            fpath = root / rel
            if fpath.is_file():
                fpath.unlink()
                _cleanup_empty_dirs(root, rel)

    for rel, data in sorted(target_bytes.items()):
        atomic_write_bytes(root / rel, data)


def checkout_branch(repo_root: Path, name: str) -> None:
    root = Path(repo_root)
    target_oid = resolve_branch(root, name)
    if not target_oid:
        raise ValueError(f"Unknown branch: {name!r}")
    if is_working_tree_dirty(root):
        raise RuntimeError("Working tree is dirty; commit or discard changes before checkout")

    old_tree = _head_tree(root)
    target_tree = read_tree(root, read_commit(root, target_oid)["tree"])
    apply_tree_to_workspace(root, old_tree, target_tree)
    save_index(root, target_tree)
    set_head_branch(root, name)
