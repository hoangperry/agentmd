# Task: `hh02_mini_http_router` — HTTP Router & Middleware Engine

Implement a 4-file HTTP router and middleware simulator (`request.py`, `router.py`, `middleware.py`, `server_sim.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `request.py`
- `class BadRequestError(ValueError): pass`
- `@dataclass class Request`:
  - `method: str` (normalized uppercase)
  - `raw_target: str`
  - `path: str` (percent-decoded normalized path starting with `"/"`)
  - `query: dict[str, list[str]]` (sorted keys, preserving repeated parameters and blank values)
  - `headers: dict[str, str]` (lowercase header keys)
  - `body: bytes = b""`
  - `params: dict[str, Any] = field(default_factory=dict)`
- `@dataclass class Response`:
  - `status: int`
  - `body: str = ""`
  - `headers: dict[str, str] = field(default_factory=dict)`
- `parse_request(method: str, raw_target: str, headers: dict[str, str] | None = None, body: bytes = b"") -> Request`:
  - Must require `raw_target` starting with `"/"` (else `BadRequestError`).
  - Split path and query string at the first `"?"`.
  - **Traversal-safe percent-decoding on path**:
    - Validate every `%XX` escape has two valid hex digits (else `BadRequestError`).
    - Reject `%00` / NUL byte (`\x00`), backslash (`\` or `%5c`/`%5C`), and encoded path separators `%2f`/`%2F` with `BadRequestError`.
    - Split raw path into segments on `"/"`, percent-decode each segment as strict UTF-8 (invalid UTF-8 -> `BadRequestError`), and reject ANY segment equal to `".."` or `"."` (including `%2e%2e`, `.%2e`, `%2e.`, `%2e`) with `BadRequestError`!
    - Collapse trailing slash on non-root paths or preserve normalized single-slash-separated path (e.g., `"/users/42"`, `"/"` for root; reject empty interior double-slash or normalize consistently — specifically preserve `""` only for root `"/"`, collapse trailing slash on non-root e.g. `"/users/"` -> `"/users"`).
  - **Deterministic query parsing**:
    - Parse `k=v&k2=v2` with `keep_blank_values=True`, decoding `%XX` and `+` as space, rejecting invalid `%XX` or `%00`, preserving repeated keys in order, and returning a `dict` with keys inserted in sorted alphabetical order.

### 2. `router.py`
- `class Router`:
  - `add_route(method: str, pattern: str, handler: Callable[[Request], Response]) -> None`:
    - `method` normalized uppercase.
    - Supported segment types in `pattern` (starting with `"/"`):
      1. **Static literal** (e.g. `users`, `me`) — highest precedence (rank `0`)
      2. **Typed integer param** `<int:name>` (matches `^-?\d+$`, parsed as Python `int`) — rank `1`
      3. **String param** `<name>` (matches single non-empty segment) — rank `2`
      4. **Wildcard** `*name` (MUST be the final segment; matches 1 or more remaining segments joined by `"/"`) — rank `3`
    - Raise `ValueError` for invalid patterns (e.g., wildcard not in final position, missing leading `/`).
  - `match(method: str, path: str) -> tuple[Callable[[Request], Response] | None, dict[str, Any], list[str]]`:
    - Return `(handler, params, allowed_methods)`.
    - When multiple routes match `path` for the same method, select the strictly highest-precedence route comparing segment ranks left-to-right (`static (0) < typed (1) < string (2) < wildcard (3)`), independent of registration order!
    - When `path` matches at least one route for other HTTP methods but NOT `method`, return `(None, {}, sorted_unique_methods)` (so `server_sim` returns `405 Method Not Allowed` with sorted `Allow` header).
    - When no route matches `path`, return `(None, {}, [])`.

### 3. `middleware.py`
- Middleware signature: `Callable[[Request, Callable[[Request], Response]], Response]`.
- Cleanup hook signature: `Callable[[Request, Response | None, Exception | None], None]`.
- `class MiddlewareStack`:
  - `use(mw) -> None`: register middleware in onion order (first registered = outermost).
  - `on_cleanup(hook) -> None`: register cleanup/finally hook.
  - `execute(req: Request, core_handler: Callable[[Request], Response]) -> Response`:
    - Executes middlewares in onion order: `mw1_before -> mw2_before -> core_handler -> mw2_after -> mw1_after`.
    - Supports middleware short-circuiting (returning a `Response` without calling `call_next`).
    - GUARANTEES all registered cleanup hooks run in **reverse registration order** inside `finally` — whether the request succeeded normally, short-circuited in middleware, or raised an exception!

### 4. `server_sim.py`
- `class MiniApp`:
  - Wraps a `Router` and `MiddlewareStack`.
  - `add_route(method: str, pattern: str, handler: Callable[[Request], Response]) -> None`
  - `use(mw) -> None`
  - `on_cleanup(hook) -> None`
  - `handle(method: str, raw_target: str, headers: dict[str, str] | None = None, body: bytes = b"") -> Response`:
    - Parse request via `parse_request(...)`; on `BadRequestError`, return `Response(400, "Bad Request")`.
    - Execute `MiddlewareStack.execute(req, dispatch)` where `dispatch(req)` matches on `Router`:
      - Matched route: sets `req.params = params`, returns `handler(req)`.
      - Method not allowed (`allowed` non-empty): returns `Response(405, "Method Not Allowed", {"Allow": ", ".join(allowed)})`.
      - Not found: returns `Response(404, "Not Found")`.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
