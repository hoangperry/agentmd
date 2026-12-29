"""Middleware onion stack (incomplete starter)."""

from __future__ import annotations

from collections.abc import Callable

from request import Request, Response

Middleware = Callable[[Request, Callable[[Request], Response]], Response]
CleanupHook = Callable[[Request, Response | None, Exception | None], None]


class MiddlewareStack:
    def __init__(self) -> None:
        self._middlewares: list[Middleware] = []
        self._cleanups: list[CleanupHook] = []

    def use(self, mw: Middleware) -> None:
        self._middlewares.append(mw)

    def on_cleanup(self, hook: CleanupHook) -> None:
        self._cleanups.append(hook)

    def execute(self, req: Request, core_handler: Callable[[Request], Response]) -> Response:
        # BUG: skips middleware chain and cleanup hooks
        return core_handler(req)
