"""Content-addressed chunk store with atomic writes and SHA-256 verification."""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path


class IntegrityError(RuntimeError):
    """Raised when a blob or manifest fails integrity verification."""


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Atomically write bytes to `path` via sibling temp file + fsync + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".atomic_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


class ChunkStore:
    """Content-addressed SHA-256 blob store."""

    def __init__(self, repo_dir: Path) -> None:
        self.repo_dir = Path(repo_dir)
        self.blobs_dir = self.repo_dir / "blobs"
        self.snapshots_dir = self.repo_dir / "snapshots"

    def _blob_path(self, digest: str) -> Path:
        if len(digest) < 4:
            raise IntegrityError(f"Invalid digest: {digest!r}")
        return self.blobs_dir / digest[:2] / digest

    def put_bytes(self, data: bytes) -> tuple[str, bool]:
        digest = hashlib.sha256(data).hexdigest()
        blob_path = self._blob_path(digest)
        if blob_path.is_file():
            return digest, False
        atomic_write_bytes(blob_path, data)
        return digest, True

    def get_bytes(self, digest: str) -> bytes:
        blob_path = self._blob_path(digest)
        if not blob_path.is_file():
            raise IntegrityError(f"Missing blob: {digest}")
        raw = blob_path.read_bytes()
        actual = hashlib.sha256(raw).hexdigest()
        if actual != digest:
            raise IntegrityError(f"Corrupt blob {digest}: actual sha256={actual}")
        return raw

    def list_blobs(self) -> set[str]:
        if not self.blobs_dir.is_dir():
            return set()
        digests: set[str] = set()
        for p in self.blobs_dir.rglob("*"):
            if p.is_file() and not p.name.startswith("."):
                digests.add(p.name)
        return digests

    def delete_blob(self, digest: str) -> bool:
        blob_path = self._blob_path(digest)
        if not blob_path.is_file():
            return False
        blob_path.unlink()
        parent = blob_path.parent
        if parent != self.blobs_dir and parent.is_dir():
            try:
                if not any(parent.iterdir()):
                    parent.rmdir()
            except OSError:
                pass
        return True
