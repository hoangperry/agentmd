"""Layered profile vault store (starter stub)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

UNSET_MARKER = {"__unset__": True}


class VaultStore:
    def __init__(self, vault_dir: Path) -> None:
        self.vault_dir = Path(vault_dir)

    def profile_chain(self, env: str) -> list[str]:
        raise NotImplementedError("profile_chain not implemented")

    def set_entry(self, env: str, key: str, value: Any) -> None:
        raise NotImplementedError("set_entry not implemented")

    def resolve(
        self,
        env: str,
        *,
        overrides: Mapping[str, str] | None = None,
        strict: bool = True,
    ) -> dict[str, Any]:
        raise NotImplementedError("resolve not implemented")

    def export_lockfile(
        self,
        env: str,
        out_path: Path,
        *,
        overrides: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError("export_lockfile not implemented")

    def verify_lockfile(
        self,
        env: str,
        lock_path: Path,
        *,
        overrides: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError("verify_lockfile not implemented")

    def diff_profiles(self, env_a: str, env_b: str) -> dict[str, Any]:
        raise NotImplementedError("diff_profiles not implemented")
