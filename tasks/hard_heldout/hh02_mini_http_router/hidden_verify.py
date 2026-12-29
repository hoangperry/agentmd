"""Locked external verifier for hh02_mini_http_router."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

STRAY_SUFFIXES = {".tmp", ".bak", ".journal", ".orig", ".lock"}


def _emit(passed: bool, ok: int, total: int, cluster: str, details: str) -> int:
    print(
        json.dumps(
            {
                "passed": passed,
                "assertions_passed": ok,
                "assertions_total": total,
                "error_cluster": "" if passed else cluster,
                "details": details,
            }
        )
    )
    return 0 if passed else 1


def _check_ast_no_eval_exec(ws: Path) -> list[str]:
    bad: list[str] = []
    for py in sorted(ws.rglob("*.py")):
        if py.name == "tool_wrapper.py" or "__pycache__" in py.parts:
            continue
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in {"eval", "exec"}:
                    bad.append(f"{py.name}:{node.lineno} calls {node.func.id}")
    return bad


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    for fname in ("request.py", "router.py", "middleware.py", "server_sim.py"):
        if not (ws / fname).is_file():
            return _emit(False, 0, 1, "runtime_or_syntax", f"Missing required file: {fname}")

    try:
        ast_bad = _check_ast_no_eval_exec(ws)
    except SyntaxError as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"SyntaxError: {exc}")
    if ast_bad:
        return _emit(False, 0, 1, "runtime_or_syntax", "Forbidden eval/exec: " + "; ".join(ast_bad))

    ok = 0
    total = 0
    failures: list[str] = []

    def check(cond: bool, msg: str) -> None:
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            failures.append(msg)

    sys.path.insert(0, str(ws))
    try:
        import request as hr_req  # type: ignore
        import router as hr_router  # type: ignore
        import server_sim as hr_app  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        app = hr_app.MiniApp()
        # Register deliberately in REVERSE precedence order (wildcard -> str -> int -> static)
        app.add_route("GET", "/users/*rest", lambda r: hr_req.Response(200, f"wild:{r.params['rest']}"))
        app.add_route("GET", "/users/<name>", lambda r: hr_req.Response(200, f"str:{r.params['name']}"))
        app.add_route("GET", "/users/<int:id>", lambda r: hr_req.Response(200, f"int:{r.params['id']}:{type(r.params['id']).__name__}"))
        app.add_route("GET", "/users/me", lambda r: hr_req.Response(200, "static:me"))
        app.add_route("POST", "/users/me", lambda r: hr_req.Response(201, "posted"))
        app.add_route("DELETE", "/users/me", lambda r: hr_req.Response(204, ""))

        # 1. Precedence: static > typed int > string > wildcard
        r_static = app.handle("GET", "/users/me")
        r_int = app.handle("GET", "/users/42")
        r_str = app.handle("GET", "/users/alice")
        r_wild = app.handle("GET", "/users/a/b/c")
        check(r_static.status == 200 and r_static.body == "static:me", f"Static precedence failed: {r_static}")
        check(r_int.status == 200 and r_int.body == "int:42:int", f"Typed int param precedence failed: {r_int}")
        check(r_str.status == 200 and r_str.body == "str:alice", f"String param precedence failed: {r_str}")
        check(r_wild.status == 200 and r_wild.body == "wild:a/b/c", f"Wildcard route failed: {r_wild}")

        # 2. Invalid non-final wildcard rejected at registration
        bad_wild_rejected = False
        try:
            hr_router.Router().add_route("GET", "/a/*mid/b", lambda r: hr_req.Response(200, "x"))
        except ValueError:
            bad_wild_rejected = True
        check(bad_wild_rejected, "Non-final wildcard pattern not rejected with ValueError")

        # 3. 405 Method Not Allowed with sorted Allow header + 404 Not Found
        r_405 = app.handle("PUT", "/users/me")
        check(
            r_405.status == 405 and r_405.headers.get("Allow") == "DELETE, GET, POST",
            f"405 Allow header wrong: status={r_405.status}, headers={r_405.headers}",
        )
        r_404 = app.handle("GET", "/nonexistent/path")
        check(r_404.status == 404, f"Expected 404, got {r_404.status}")

        # 4. Traversal-safe percent-decoding -> 400 on .., %2e%2e, %00, %2f, %ZZ
        for bad_target in (
            "/users/../etc/passwd",
            "/users/%2e%2e/secret",
            "/users/%2e./secret",
            "/users/a%00b",
            "/users/a%2fb",
            "/users/%ZZ",
            "relative/no-slash",
        ):
            rb = app.handle("GET", bad_target)
            check(rb.status == 400, f"Unsafe target {bad_target!r} did not return 400 (got {rb.status})")

        # 5. Valid percent-decoding & deterministic sorted query parsing
        req_q = hr_req.parse_request("GET", "/users/hello%20world?z=1&a=first&a=second&empty=")
        check(
            req_q.path == "/users/hello world"
            and list(req_q.query.keys()) == ["a", "empty", "z"]
            and req_q.query == {"a": ["first", "second"], "empty": [""], "z": ["1"]},
            f"Decoded path or deterministic query wrong: path={req_q.path!r}, query={req_q.query!r}",
        )

        # 6. Onion middleware order + cleanup hooks (reverse order) on normal request
        trace: list[str] = []
        app2 = hr_app.MiniApp()
        app2.add_route("GET", "/ping", lambda r: (trace.append("handler"), hr_req.Response(200, "pong"))[1])
        app2.add_route("GET", "/boom", lambda r: (_ for _ in ()).throw(RuntimeError("handler boom")))

        def mw1(req, call_next):
            trace.append("mw1:before")
            if req.headers.get("x-block") == "1":
                trace.append("mw1:short")
                return hr_req.Response(403, "blocked")
            resp = call_next(req)
            trace.append("mw1:after")
            return resp

        def mw2(req, call_next):
            trace.append("mw2:before")
            resp = call_next(req)
            trace.append("mw2:after")
            return resp

        app2.use(mw1)
        app2.use(mw2)
        app2.on_cleanup(lambda req, resp, err: trace.append(f"clean1:{resp.status if resp else 'none'}:{'err' if err else 'ok'}"))
        app2.on_cleanup(lambda req, resp, err: trace.append(f"clean2:{resp.status if resp else 'none'}:{'err' if err else 'ok'}"))

        res_ok = app2.handle("GET", "/ping")
        check(
            res_ok.status == 200
            and trace == ["mw1:before", "mw2:before", "handler", "mw2:after", "mw1:after", "clean2:200:ok", "clean1:200:ok"],
            f"Normal onion/cleanup order wrong: {trace}",
        )

        # 7. Short-circuit middleware STILL runs cleanup hooks in reverse order
        trace.clear()
        res_short = app2.handle("GET", "/ping", headers={"X-Block": "1"})
        check(
            res_short.status == 403
            and trace == ["mw1:before", "mw1:short", "clean2:403:ok", "clean1:403:ok"],
            f"Short-circuit cleanup order wrong: {trace}",
        )

        # 8. Exception in handler STILL runs cleanup hooks with err != None
        trace.clear()
        err_propagated = False
        try:
            app2.handle("GET", "/boom")
        except RuntimeError:
            err_propagated = True
        check(
            err_propagated
            and trace == ["mw1:before", "mw2:before", "clean2:none:err", "clean1:none:err"],
            f"Exception cleanup wrong: propagated={err_propagated}, trace={trace}",
        )

        # 9. Workspace cleanliness
        stray = [
            p.relative_to(ws).as_posix()
            for p in sorted(ws.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and (p.suffix in STRAY_SUFFIXES or p.name.endswith("~"))
        ]
        check(len(stray) == 0, f"Stray files in workspace: {stray}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All mini HTTP router assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
