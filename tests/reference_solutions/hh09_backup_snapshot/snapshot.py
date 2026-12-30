"""Snapshot backup, verification, atomic restore with rollback, and orphan GC."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from store import ChunkStore, IntegrityError, atomic_write_bytes

_SNAP_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _validate_snap_id(snap_id: str) -> str:
    if not snap_id or snap_id in {".", ".."} or not _SNAP_ID_RE.fullmatch(snap_id):
        raise ValueError(f"Invalid snap_id: {snap_id!r}")
    return snap_id


def _manifest_digest(snap_id: str, chunk_size: int, files: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"snap_id": snap_id, "chunk_size": chunk_size, "files": files},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _load_manifest(repo_dir: Path, snap_id: str) -> dict[str, Any]:
    _validate_snap_id(snap_id)
    m_path = Path(repo_dir) / "snapshots" / f"{snap_id}.json"
    if not m_path.is_file():
        raise IntegrityError(f"Snapshot manifest not found: {snap_id}")
    try:
        data = json.loads(m_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise IntegrityError(f"Malformed manifest JSON for {snap_id}: {exc}") from exc
    if not isinstance(data, dict):
        raise IntegrityError(f"Manifest must be a JSON object: {snap_id}")
    return data


def create_snapshot(
    repo_dir: Path,
    source_dir: Path,
    snap_id: str,
    *,
    chunk_size: int = 4096,
) -> dict[str, Any]:
    _validate_snap_id(snap_id)
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    src = Path(source_dir)
    if not src.is_dir():
        raise ValueError(f"Source directory does not exist: {src}")

    store = ChunkStore(Path(repo_dir))
    m_path = store.snapshots_dir / f"{snap_id}.json"
    if m_path.exists():
        raise ValueError(f"Snapshot already exists: {snap_id}")

    files_meta: dict[str, dict[str, Any]] = {}
    total_chunks = 0
    new_blobs = 0
    deduped_chunks = 0

    all_files = sorted(
        (p for p in src.rglob("*") if p.is_file() and not p.is_symlink()),
        key=lambda p: p.relative_to(src).as_posix(),
    )
    for file_path in all_files:
        rel = file_path.relative_to(src).as_posix()
        raw = file_path.read_bytes()
        file_sha = hashlib.sha256(raw).hexdigest()
        chunks: list[str] = []
        for offset in range(0, len(raw), chunk_size):
            part = raw[offset : offset + chunk_size]
            digest, is_new = store.put_bytes(part)
            chunks.append(digest)
            total_chunks += 1
            if is_new:
                new_blobs += 1
            else:
                deduped_chunks += 1
        files_meta[rel] = {
            "size": len(raw),
            "sha256": file_sha,
            "chunks": chunks,
        }

    manifest = {
        "snap_id": snap_id,
        "chunk_size": chunk_size,
        "files": files_meta,
        "manifest_sha256": _manifest_digest(snap_id, chunk_size, files_meta),
    }
    atomic_write_bytes(
        m_path,
        (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )
    return {
        "snap_id": snap_id,
        "file_count": len(files_meta),
        "total_chunks": total_chunks,
        "new_blobs": new_blobs,
        "deduped_chunks": deduped_chunks,
    }


def verify_snapshot(repo_dir: Path, snap_id: str) -> dict[str, Any]:
    errors: list[str] = []
    try:
        manifest = _load_manifest(repo_dir, snap_id)
    except (IntegrityError, ValueError) as exc:
        return {"ok": False, "snap_id": snap_id, "errors": [str(exc)]}

    files = manifest.get("files")
    chunk_size = manifest.get("chunk_size")
    if not isinstance(files, dict) or not isinstance(chunk_size, int):
        return {"ok": False, "snap_id": snap_id, "errors": ["Invalid manifest structure"]}

    expected_m_sha = _manifest_digest(
        str(manifest.get("snap_id", "")),
        chunk_size,
        files,
    )
    if manifest.get("manifest_sha256") != expected_m_sha:
        errors.append("Manifest SHA-256 mismatch")

    store = ChunkStore(Path(repo_dir))
    for rel, meta in sorted(files.items()):
        chunks = meta.get("chunks", [])
        buf = bytearray()
        file_ok = True
        for digest in chunks:
            try:
                buf.extend(store.get_bytes(digest))
            except IntegrityError as exc:
                errors.append(f"{rel}: {exc}")
                file_ok = False
        if file_ok:
            if len(buf) != meta.get("size"):
                errors.append(f"{rel}: size mismatch ({len(buf)} != {meta.get('size')})")
            if hashlib.sha256(buf).hexdigest() != meta.get("sha256"):
                errors.append(f"{rel}: reassembled SHA-256 mismatch")

    return {"ok": len(errors) == 0, "snap_id": snap_id, "errors": errors}


def restore_snapshot(repo_dir: Path, snap_id: str, target_dir: Path) -> dict[str, Any]:
    manifest = _load_manifest(repo_dir, snap_id)
    files = manifest.get("files")
    chunk_size = manifest.get("chunk_size")
    if not isinstance(files, dict) or not isinstance(chunk_size, int):
        raise IntegrityError("Invalid manifest structure")
    if manifest.get("manifest_sha256") != _manifest_digest(
        str(manifest.get("snap_id", "")), chunk_size, files
    ):
        raise IntegrityError(f"Manifest integrity check failed for {snap_id}")

    store = ChunkStore(Path(repo_dir))
    target = Path(target_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=".restore_stage_", dir=str(target.parent)))
    backup_dir: Path | None = None

    try:
        # Stage and verify 100% of files before touching target_dir
        for rel, meta in sorted(files.items()):
            rel_path = Path(rel)
            if rel_path.is_absolute() or ".." in rel_path.parts:
                raise IntegrityError(f"Unsafe relative path in manifest: {rel}")
            buf = bytearray()
            for digest in meta.get("chunks", []):
                buf.extend(store.get_bytes(digest))
            if len(buf) != meta.get("size") or hashlib.sha256(buf).hexdigest() != meta.get("sha256"):
                raise IntegrityError(f"File integrity mismatch during restore: {rel}")
            dest_file = stage_dir / rel_path
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            dest_file.write_bytes(bytes(buf))

        # Swap staged tree into target cleanly with rollback if swap fails
        if target.exists():
            backup_dir = Path(tempfile.mkdtemp(prefix=".restore_prev_", dir=str(target.parent)))
            backup_dir.rmdir()
            os.replace(target, backup_dir)
        try:
            os.replace(stage_dir, target)
        except Exception:
            if backup_dir is not None and backup_dir.exists() and not target.exists():
                os.replace(backup_dir, target)
            raise
        if backup_dir is not None and backup_dir.exists():
            shutil.rmtree(backup_dir)
        return {
            "snap_id": snap_id,
            "restored_files": len(files),
            "target_dir": str(target),
        }
    finally:
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)


def delete_snapshot(repo_dir: Path, snap_id: str) -> bool:
    _validate_snap_id(snap_id)
    m_path = Path(repo_dir) / "snapshots" / f"{snap_id}.json"
    if not m_path.is_file():
        raise KeyError(f"Snapshot not found: {snap_id}")
    m_path.unlink()
    return True


def prune_orphans(repo_dir: Path) -> dict[str, Any]:
    store = ChunkStore(Path(repo_dir))
    referenced: set[str] = set()
    if store.snapshots_dir.is_dir():
        for m_path in sorted(store.snapshots_dir.glob("*.json")):
            data = json.loads(m_path.read_text(encoding="utf-8"))
            files = data.get("files") if isinstance(data, dict) else {}
            if isinstance(files, dict):
                for meta in files.values():
                    for digest in meta.get("chunks", []):
                        referenced.add(str(digest))

    all_blobs = store.list_blobs()
    removed: list[str] = []
    kept = 0
    for digest in sorted(all_blobs):
        if digest in referenced:
            kept += 1
        else:
            if store.delete_blob(digest):
                removed.append(digest)
    return {
        "removed_blobs": removed,
        "removed_count": len(removed),
        "kept_count": kept,
    }
