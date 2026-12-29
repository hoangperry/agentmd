"""Reference implementation: content-addressed atomic object store for mini-VCS."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

VALID_OBJECT_TYPES = frozenset({"blob", "tree", "commit"})


def atomic_write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".mvcs_atomic_", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def atomic_write_text(target: Path, text: str) -> None:
    atomic_write_bytes(target, text.encode("utf-8"))


def init_repo(repo_root: Path) -> Path:
    mvcs = Path(repo_root) / ".mvcs"
    (mvcs / "objects").mkdir(parents=True, exist_ok=True)
    (mvcs / "refs" / "heads").mkdir(parents=True, exist_ok=True)
    head = mvcs / "HEAD"
    if not head.exists():
        atomic_write_text(head, "ref: refs/heads/main\n")
    idx = mvcs / "index.json"
    if not idx.exists():
        atomic_write_text(idx, "{}\n")
    return mvcs


def write_object(repo_root: Path, obj_type: str, data: bytes) -> str:
    if obj_type not in VALID_OBJECT_TYPES:
        raise ValueError(f"Invalid object type: {obj_type!r}")
    payload = f"{obj_type}\x00".encode("utf-8") + data
    oid = hashlib.sha256(payload).hexdigest()
    obj_path = Path(repo_root) / ".mvcs" / "objects" / oid
    if not obj_path.is_file():
        atomic_write_bytes(obj_path, payload)
    return oid


def read_object(repo_root: Path, oid: str) -> tuple[str, bytes]:
    if not isinstance(oid, str) or len(oid) != 64:
        raise ValueError(f"Invalid object id: {oid!r}")
    obj_path = Path(repo_root) / ".mvcs" / "objects" / oid
    if not obj_path.is_file():
        raise ValueError(f"Object not found: {oid}")
    raw = obj_path.read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    if actual != oid:
        raise ValueError(f"Corrupted object {oid}: checksum mismatch ({actual})")
    if b"\x00" not in raw:
        raise ValueError(f"Malformed object {oid}: missing header separator")
    header, data = raw.split(b"\x00", 1)
    obj_type = header.decode("utf-8")
    if obj_type not in VALID_OBJECT_TYPES:
        raise ValueError(f"Unknown object type in {oid}: {obj_type!r}")
    return obj_type, data


def write_tree(repo_root: Path, entries: dict[str, str]) -> str:
    canonical = json.dumps(dict(sorted(entries.items())), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return write_object(repo_root, "tree", canonical)


def read_tree(repo_root: Path, tree_oid: str) -> dict[str, str]:
    obj_type, data = read_object(repo_root, tree_oid)
    if obj_type != "tree":
        raise ValueError(f"Expected tree object, got {obj_type}")
    parsed = json.loads(data.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("Malformed tree payload")
    return {str(k): str(v) for k, v in parsed.items()}


def write_commit(repo_root: Path, tree_oid: str, parents: list[str], message: str) -> str:
    body = {"tree": tree_oid, "parents": list(parents), "message": message}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return write_object(repo_root, "commit", canonical)


def read_commit(repo_root: Path, commit_oid: str) -> dict[str, Any]:
    obj_type, data = read_object(repo_root, commit_oid)
    if obj_type != "commit":
        raise ValueError(f"Expected commit object, got {obj_type}")
    parsed = json.loads(data.decode("utf-8"))
    if not isinstance(parsed, dict) or "tree" not in parsed or "parents" not in parsed:
        raise ValueError("Malformed commit payload")
    return parsed


def _validate_branch_name(branch: str) -> str:
    if not isinstance(branch, str) or not branch.strip() or ".." in branch or branch.startswith("/") or "\\" in branch:
        raise ValueError(f"Invalid branch name: {branch!r}")
    return branch.strip()


def get_head_branch(repo_root: Path) -> str:
    head = Path(repo_root) / ".mvcs" / "HEAD"
    if not head.is_file():
        raise ValueError("Repository not initialized: missing HEAD")
    text = head.read_text(encoding="utf-8").strip()
    prefix = "ref: refs/heads/"
    if not text.startswith(prefix):
        raise ValueError(f"Malformed HEAD: {text!r}")
    return text[len(prefix):]


def resolve_branch(repo_root: Path, branch: str) -> str | None:
    _validate_branch_name(branch)
    ref = Path(repo_root) / ".mvcs" / "refs" / "heads" / branch
    if not ref.is_file():
        return None
    val = ref.read_text(encoding="utf-8").strip()
    return val or None


def resolve_head(repo_root: Path) -> str | None:
    return resolve_branch(repo_root, get_head_branch(repo_root))


def update_branch(repo_root: Path, branch: str, commit_oid: str) -> None:
    _validate_branch_name(branch)
    ref = Path(repo_root) / ".mvcs" / "refs" / "heads" / branch
    atomic_write_text(ref, commit_oid + "\n")


def set_head_branch(repo_root: Path, branch: str) -> None:
    _validate_branch_name(branch)
    atomic_write_text(Path(repo_root) / ".mvcs" / "HEAD", f"ref: refs/heads/{branch}\n")
