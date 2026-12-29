"""SemVer version and constraint parser (incomplete starter)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, order=True)
class Version:
    major: int
    minor: int
    patch: int

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"


def parse_version(raw: str) -> Version:
    parts = raw.strip().split(".")
    if len(parts) != 3:
        raise ValueError(f"Invalid version: {raw!r}")
    return Version(int(parts[0]), int(parts[1]), int(parts[2]))


class Constraint:
    def __init__(self, raw: str) -> None:
        self.raw = raw

    def matches(self, v: Version) -> bool:
        # BUG: only exact string match
        return str(v) == self.raw.strip()


def parse_constraint(spec: str) -> Constraint:
    return Constraint(spec)
