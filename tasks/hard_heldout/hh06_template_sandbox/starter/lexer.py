"""Template lexer (incomplete starter)."""

from __future__ import annotations

from dataclasses import dataclass


class TemplateSyntaxError(ValueError):
    pass


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    pos: int


def tokenize(template: str) -> list[Token]:
    # BUG: minimal stub that only emits a single TEXT token
    return [Token("TEXT", template, 0)]
