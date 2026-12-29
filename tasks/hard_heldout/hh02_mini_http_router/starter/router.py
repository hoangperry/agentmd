"""HTTP Router (incomplete starter)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from request import Request, Response


class Router:
    def __init__(self) -> None:
        self._routes: list[tuple[str, str, Callable[[Request], Response]]] = []

    def add_route(self, method: str, pattern: str, handler: Callable[[Request], Response]) -> None:
        self._routes.append((method.upper(), pattern, handler))

    def match(self, method: str, path: str) -> tuple[Callable[[Request], Response] | None, dict[str, Any], list[str]]:
        # BUG: only exact static match, no params/wildcards/precedence/405 Allow
        for m, pat, h in self._routes:
            if m == method.upper() and pat == path:
                return h, {}, []
        return None, {}, []
