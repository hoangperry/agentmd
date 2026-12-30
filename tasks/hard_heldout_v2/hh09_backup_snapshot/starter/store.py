"""Content-addressed chunk store (starter stub)."""

from __future__ import annotations

import hashlib
from pathlib import Path


class IntegrityError(RuntimeError):
    """Raised when a blob or manifest fails integrity verification."""


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # BUG: non-atomic write
    path.write_bytes(data)


class ChunkStore:
    def __init__(self, repo_dir: Path) -> None:
        self.repo_dir = Path(repo_dir)
        self.blobs_dir = self.repo_dir / "blobs"
        self.snapshots_dir = self.repo_dir / "snapshots"

    def put_bytes(self, data: bytes) -> tuple[str, bool]:
        digest = hashlib.sha256(data).hexdigest()
        blob_path = self.blobs_dir / digest[:2] / digest
        atomic_write_bytes(blob_path, data)
        return digest, True

    def get_bytes(self, digest: str) -> bytes:
        blob_path = self.blobs_dir / digest[:2] / digest
        if not blob_path.is_file():
            raise IntegrityError(f"Missing blob {digest}")
        # BUG: does not verify digest on read
        return blob_path.read_bytes()

    def list_blobs(self) -> set[str]:
        return set()

    def delete_blob(self, digest: str) -> bool:
        return False
