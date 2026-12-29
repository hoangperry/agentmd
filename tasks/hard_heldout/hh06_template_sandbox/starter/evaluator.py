"""Sandboxed template evaluator (incomplete starter)."""

from __future__ import annotations

from typing import Any


class SandboxSecurityError(PermissionError):
    pass


class RecursionLimitError(RuntimeError):
    pass


def render(
    template: str,
    context: dict[str, Any] | None = None,
    *,
    autoescape: bool = True,
    max_depth: int = 20,
) -> str:
    # BUG: naive replacement without escaping, filters, loops, or sandbox!
    out = template
    for k, v in (context or {}).items():
        out = out.replace("{{ " + k + " }}", str(v))
    return out
