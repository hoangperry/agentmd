"""Content-hash build cache (incomplete starter)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from graph import Target


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compute_target_digest(workspace: Path, target: Target, dep_digests: dict[str, str]) -> str:
    # BUG: ignores input content and dep_digests
    return hashlib.sha256(target.name.encode("utf-8")).hexdigest()


class BuildCache:
    def __init__(self, cache_path: Path) -> None:
        self.cache_path = Path(cache_path)

    def load(self) -> dict[str, dict[str, Any]]:
        if not self.cache_path.is_file():
            return {}
        return json.loads(self.cache_path.read_text(encoding="utf-8"))

    def save(self, entries: dict[str, dict[str, Any]]) -> None:
        self.cache_path.write_text(json.dumps(entries, indent=2), encoding="utf-8")

    def is_fresh(
        self,
        entries: dict[str, dict[str, Any]],
        target: Target,
        digest: str,
        workspace: Path,
    ) -> bool:
        return False
