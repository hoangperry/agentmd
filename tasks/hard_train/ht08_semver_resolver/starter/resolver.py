"""Backtracking SemVer dependency resolver (incomplete starter)."""

from __future__ import annotations


class ResolutionError(ValueError):
    def __init__(self, package: str, constraints: list[tuple[str, str]], message: str = "") -> None:
        self.package = package
        self.constraints = constraints
        super().__init__(message or f"Cannot resolve {package}: {constraints}")


def resolve(
    root_deps: dict[str, str],
    registry: dict[str, dict[str, dict[str, str]]],
) -> dict[str, str]:
    raise NotImplementedError("resolve not implemented")
