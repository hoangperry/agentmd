"""Deterministic lockfile generator and verifier (incomplete starter)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def generate_lockfile(
    resolved: dict[str, str],
    registry: dict[str, dict[str, dict[str, str]]],
) -> dict[str, Any]:
    raise NotImplementedError("generate_lockfile not implemented")


def verify_lockfile(
    lockdata: dict[str, Any],
    root_deps: dict[str, str],
    registry: dict[str, dict[str, dict[str, str]]],
) -> bool:
    raise NotImplementedError("verify_lockfile not implemented")


def write_lockfile(path: Path, lockdata: dict[str, Any]) -> None:
    raise NotImplementedError("write_lockfile not implemented")
