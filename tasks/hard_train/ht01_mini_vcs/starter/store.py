"""Content-addressed object store for mini-VCS (incomplete starter)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def init_repo(repo_root: Path) -> Path:
    mvcs = Path(repo_root) / ".mvcs"
    (mvcs / "objects").mkdir(parents=True, exist_ok=True)
    (mvcs / "refs" / "heads").mkdir(parents=True, exist_ok=True)
    head = mvcs / "HEAD"
    if not head.exists():
        head.write_text("ref: refs/heads/main\n", encoding="utf-8")
    idx = mvcs / "index.json"
    if not idx.exists():
        idx.write_text("{}\n", encoding="utf-8")
    return mvcs


def write_object(repo_root: Path, obj_type: str, data: bytes) -> str:
    payload = f"{obj_type}\x00".encode("utf-8") + data
    oid = hashlib.sha256(payload).hexdigest()
    obj_path = Path(repo_root) / ".mvcs" / "objects" / oid
    obj_path.write_bytes(payload)
    return oid


def read_object(repo_root: Path, oid: str) -> tuple[str, bytes]:
    obj_path = Path(repo_root) / ".mvcs" / "objects" / oid
    raw = obj_path.read_bytes()
    header, data = raw.split(b"\x00", 1)
    return header.decode("utf-8"), data


def write_tree(repo_root: Path, entries: dict[str, str]) -> str:
    return write_object(repo_root, "tree", json.dumps(entries, sort_keys=True).encode("utf-8"))


def read_tree(repo_root: Path, tree_oid: str) -> dict[str, str]:
    obj_type, data = read_object(repo_root, tree_oid)
    if obj_type != "tree":
        raise ValueError("Not a tree")
    return json.loads(data.decode("utf-8"))


def write_commit(repo_root: Path, tree_oid: str, parents: list[str], message: str) -> str:
    body = {"tree": tree_oid, "parents": list(parents), "message": message}
    return write_object(repo_root, "commit", json.dumps(body, sort_keys=True).encode("utf-8"))


def read_commit(repo_root: Path, commit_oid: str) -> dict[str, Any]:
    obj_type, data = read_object(repo_root, commit_oid)
    if obj_type != "commit":
        raise ValueError("Not a commit")
    return json.loads(data.decode("utf-8"))


def get_head_branch(repo_root: Path) -> str:
    text = (Path(repo_root) / ".mvcs" / "HEAD").read_text(encoding="utf-8").strip()
    return text.removeprefix("ref: refs/heads/")


def resolve_branch(repo_root: Path, branch: str) -> str | None:
    ref = Path(repo_root) / ".mvcs" / "refs" / "heads" / branch
    if not ref.is_file():
        return None
    return ref.read_text(encoding="utf-8").strip() or None


def resolve_head(repo_root: Path) -> str | None:
    return resolve_branch(repo_root, get_head_branch(repo_root))


def update_branch(repo_root: Path, branch: str, commit_oid: str) -> None:
    ref = Path(repo_root) / ".mvcs" / "refs" / "heads" / branch
    ref.parent.mkdir(parents=True, exist_ok=True)
    ref.write_text(commit_oid + "\n", encoding="utf-8")


def set_head_branch(repo_root: Path, branch: str) -> None:
    (Path(repo_root) / ".mvcs" / "HEAD").write_text(f"ref: refs/heads/{branch}\n", encoding="utf-8")
