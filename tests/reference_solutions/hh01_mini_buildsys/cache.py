"""Reference implementation: SHA-256 content-hashed build cache with atomic writes."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from graph import Target


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def compute_target_digest(workspace: Path, target: Target, dep_digests: dict[str, str]) -> str:
    ws = Path(workspace)
    input_hashes: dict[str, str] = {}
    for rel in sorted(target.inputs):
        in_path = ws / rel
        if not in_path.is_file():
            raise FileNotFoundError(f"Missing input file {rel!r} for target {target.name!r}")
        input_hashes[rel] = sha256_file(in_path)

    dep_map = {dep: dep_digests[dep] for dep in sorted(set(target.deps))}
    payload = {
        "name": target.name,
        "command": list(target.command),
        "inputs": input_hashes,
        "outputs": sorted(target.outputs),
        "deps": dep_map,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class BuildCache:
    def __init__(self, cache_path: Path) -> None:
        self.cache_path = Path(cache_path)

    def load(self) -> dict[str, dict[str, Any]]:
        if not self.cache_path.is_file():
            return {}
        data = json.loads(self.cache_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        return data

    def save(self, entries: dict[str, dict[str, Any]]) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        raw = (json.dumps(entries, indent=2, sort_keys=True) + "\n").encode("utf-8")
        fd, tmp_name = tempfile.mkstemp(prefix=".bcache_", dir=str(self.cache_path.parent))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(raw)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, self.cache_path)
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise

    def is_fresh(
        self,
        entries: dict[str, dict[str, Any]],
        target: Target,
        digest: str,
        workspace: Path,
    ) -> bool:
        rec = entries.get(target.name)
        if not isinstance(rec, dict):
            return False
        if rec.get("digest") != digest:
            return False
        cached_outputs = rec.get("outputs")
        if not isinstance(cached_outputs, dict):
            return False
        ws = Path(workspace)
        for rel in target.outputs:
            out_path = ws / rel
            if not out_path.is_file():
                return False
            if cached_outputs.get(rel) != sha256_file(out_path):
                return False
        return True
