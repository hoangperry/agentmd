"""Staging index, commits, branches, and checkout (incomplete starter)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from store import (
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


def load_index(repo_root: Path) -> dict[str, str]:
    idx = Path(repo_root) / ".mvcs" / "index.json"
    if not idx.is_file():
        return {}
    return json.loads(idx.read_text(encoding="utf-8"))


def save_index(repo_root: Path, entries: dict[str, str]) -> None:
    idx = Path(repo_root) / ".mvcs" / "index.json"
    idx.write_text(json.dumps(entries, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def stage_file(repo_root: Path, rel_path: str) -> str:
    root = Path(repo_root)
    data = (root / rel_path).read_bytes()
    oid = write_object(root, "blob", data)
    idx = load_index(root)
    idx[rel_path] = oid
    save_index(root, idx)
    return oid


def is_working_tree_dirty(repo_root: Path) -> bool:
    return False  # BUG: never detects dirty state


def commit_staged(repo_root: Path, message: str) -> str:
    idx = load_index(repo_root)
    tree_oid = write_tree(repo_root, idx)
    head = resolve_head(repo_root)
    parents = [head] if head else []
    oid = write_commit(repo_root, tree_oid, parents, message)
    update_branch(repo_root, get_head_branch(repo_root), oid)
    return oid


def log_history(repo_root: Path, branch: str | None = None) -> list[dict[str, Any]]:
    oid = resolve_branch(repo_root, branch) if branch else resolve_head(repo_root)
    out: list[dict[str, Any]] = []
    while oid:
        c = read_commit(repo_root, oid)
        out.append({"oid": oid, **c})
        oid = c["parents"][0] if c["parents"] else None
    return out


def create_branch(repo_root: Path, name: str) -> str:
    head = resolve_head(repo_root)
    if not head:
        raise ValueError("Unborn HEAD")
    update_branch(repo_root, name, head)
    return head


def checkout_branch(repo_root: Path, name: str) -> None:
    target = resolve_branch(repo_root, name)
    if not target:
        raise ValueError(f"Unknown branch: {name}")
    # BUG: blindly overwrites without dirty check or removing stale files
    tree = read_tree(repo_root, read_commit(repo_root, target)["tree"])
    for rel, blob_oid in tree.items():
        _, content = read_object(repo_root, blob_oid)
        dest = Path(repo_root) / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
    save_index(repo_root, tree)
    set_head_branch(repo_root, name)
