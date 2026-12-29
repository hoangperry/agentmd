"""Reference implementation: onion middleware stack with guaranteed cleanup hooks."""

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

    def execute(
        self,
        req: Request,
        core_handler: Callable[[Request], Response],
    ) -> Response:
        def build_chain(idx: int) -> Callable[[Request], Response]:
            if idx >= len(self._middlewares):
                return core_handler
            mw = self._middlewares[idx]
            nxt = build_chain(idx + 1)
            return lambda r: mw(r, nxt)

        chain = build_chain(0)
        resp: Response | None = None
        caught: Exception | None = None
        try:
            resp = chain(req)
            return resp
        except Exception as exc:
            caught = exc
            raise
        finally:
            for hook in reversed(self._cleanups):
                hook(req, resp, caught)
