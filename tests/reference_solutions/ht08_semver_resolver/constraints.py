"""Reference implementation: strict SemVer 2.0 version and compound range constraint parser."""

from __future__ import annotations

import re
from dataclasses import dataclass

_VER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_CLAUSE_RE = re.compile(r"^(\^|~|>=|<=|!=|==|>|<)?\s*(.+)$")


@dataclass(frozen=True, order=True)
class Version:
    major: int
    minor: int
    patch: int

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"


def parse_version(raw: str) -> Version:
    if not isinstance(raw, str):
        raise ValueError(f"Version must be a string: {raw!r}")
    m = _VER_RE.match(raw.strip())
    if not m:
        raise ValueError(f"Invalid SemVer version: {raw!r}")
    return Version(int(m.group(1)), int(m.group(2)), int(m.group(3)))


@dataclass(frozen=True)
class _Atom:
    op: str  # "==", "!=", ">", ">=", "<", "<="
    ver: Version

    def matches(self, v: Version) -> bool:
        if self.op == "==":
            return v == self.ver
        if self.op == "!=":
            return v != self.ver
        if self.op == ">":
            return v > self.ver
        if self.op == ">=":
            return v >= self.ver
        if self.op == "<":
            return v < self.ver
        if self.op == "<=":
            return v <= self.ver
        raise ValueError(f"Unknown operator: {self.op!r}")


class Constraint:
    def __init__(self, raw: str, atoms: tuple[_Atom, ...]) -> None:
        self.raw = raw
        self.atoms = atoms

    def matches(self, v: Version) -> bool:
        return all(atom.matches(v) for atom in self.atoms)


def _expand_caret(v: Version) -> tuple[_Atom, _Atom]:
    if v.major > 0:
        upper = Version(v.major + 1, 0, 0)
    elif v.minor > 0:
        upper = Version(0, v.minor + 1, 0)
    else:
        upper = Version(0, 0, v.patch + 1)
    return (_Atom(">=", v), _Atom("<", upper))


def _expand_tilde(v: Version) -> tuple[_Atom, _Atom]:
    upper = Version(v.major, v.minor + 1, 0)
    return (_Atom(">=", v), _Atom("<", upper))


def parse_constraint(spec: str) -> Constraint:
    if not isinstance(spec, str) or not spec.strip():
        raise ValueError(f"Constraint must be a non-empty string: {spec!r}")
    raw = spec.strip()
    if raw == "*":
        return Constraint(raw, ())

    atoms: list[_Atom] = []
    for part in raw.split(","):
        clause = part.strip()
        if not clause:
            raise ValueError(f"Empty clause in constraint: {spec!r}")
        if clause == "*":
            continue
        m = _CLAUSE_RE.match(clause)
        if not m:
            raise ValueError(f"Malformed constraint clause: {clause!r}")
        op = m.group(1) or "=="
        ver = parse_version(m.group(2))
        if op == "^":
            atoms.extend(_expand_caret(ver))
        elif op == "~":
            atoms.extend(_expand_tilde(ver))
        else:
            atoms.append(_Atom(op, ver))
    return Constraint(raw, tuple(atoms))
