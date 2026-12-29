"""Reference implementation: MiniApp HTTP request simulator."""

from __future__ import annotations

from collections.abc import Callable

from middleware import CleanupHook, Middleware, MiddlewareStack
from request import BadRequestError, Request, Response, parse_request
from router import Router


class MiniApp:
    def __init__(self) -> None:
        self.router = Router()
        self.stack = MiddlewareStack()

    def add_route(
        self,
        method: str,
        pattern: str,
        handler: Callable[[Request], Response],
    ) -> None:
        self.router.add_route(method, pattern, handler)

    def use(self, mw: Middleware) -> None:
        self.stack.use(mw)

    def on_cleanup(self, hook: CleanupHook) -> None:
        self.stack.on_cleanup(hook)

    def handle(
        self,
        method: str,
        raw_target: str,
        headers: dict[str, str] | None = None,
        body: bytes = b"",
    ) -> Response:
        try:
            req = parse_request(method, raw_target, headers=headers, body=body)
        except BadRequestError:
            return Response(400, "Bad Request")

        def dispatch(r: Request) -> Response:
            handler, params, allowed = self.router.match(r.method, r.path)
            if handler is not None:
                r.params = params
                return handler(r)
            if allowed:
                return Response(405, "Method Not Allowed", {"Allow": ", ".join(allowed)})
            return Response(404, "Not Found")

        return self.stack.execute(req, dispatch)
