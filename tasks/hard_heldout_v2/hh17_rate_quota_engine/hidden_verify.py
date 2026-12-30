"""Locked external verifier for hh17_rate_quota_engine."""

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
    for fname in ("clock.py", "limiter.py", "quota.py"):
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
        import clock as mod_clk  # type: ignore
        import limiter as mod_lim  # type: ignore
        import quota as mod_q  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. TokenBucket exact fractional refill + exact retry_after + no consumption on deny
        clk = mod_clk.MonotonicClock(0.0)
        tb = mod_lim.TokenBucket(capacity=5.0, refill_rate=2.0, clock=clk.now)
        d1 = tb.try_acquire(4.0)
        d2 = tb.try_acquire(3.0)  # needs 3, has 1 -> missing 2 / rate 2.0 = 1.0s
        check(
            d1.allowed and abs(d1.remaining - 1.0) < 1e-9
            and not d2.allowed and abs(d2.retry_after - 1.0) < 1e-9
            and abs(tb.peek() - 1.0) < 1e-9,
            f"TokenBucket deny/retry_after wrong: d1={d1}, d2={d2}, peek={tb.peek()}",
        )

        # 2. TokenBucket refills cleanly after exact retry_after and caps at capacity
        clk.advance(1.0)
        d3 = tb.try_acquire(3.0)
        clk.advance(100.0)
        check(
            d3.allowed and abs(d3.remaining - 0.0) < 1e-9 and abs(tb.peek() - 5.0) < 1e-9,
            f"TokenBucket refill/cap wrong: d3={d3}, peek={tb.peek()}",
        )

        # 3. TokenBucket rejects cost > capacity with ValueError
        over_cap = False
        try:
            tb.try_acquire(6.0)
        except ValueError:
            over_cap = True
        check(over_cap, "TokenBucket cost > capacity did not raise ValueError")

        # 4. SlidingWindowLog exact retry_after for multi-cost expiry
        clk_sw = mod_clk.MonotonicClock(0.0)
        sw = mod_lim.SlidingWindowLog(limit=5, window_seconds=10.0, clock=clk_sw.now)
        sw.try_acquire(2)  # t=0, cost 2 (expires at t=10)
        clk_sw.advance(3.0)
        sw.try_acquire(2)  # t=3, cost 2 (expires at t=13)
        clk_sw.advance(1.0)  # now t=4, used=4, requesting cost=3 -> needs to free 2 units -> wait until t=10 (retry_after=6.0)
        d_sw1 = sw.try_acquire(3)
        check(
            not d_sw1.allowed and abs(d_sw1.retry_after - 6.0) < 1e-9,
            f"SlidingWindowLog multi-cost retry_after (1st expiry) wrong: {d_sw1}",
        )
        # Requesting cost=4 at t=4 -> needs to free 3 units -> must wait until BOTH t=0 (2) and t=3 (2) expire => t=13 (retry_after=9.0)!
        d_sw2 = sw.try_acquire(4)
        check(
            not d_sw2.allowed and abs(d_sw2.retry_after - 9.0) < 1e-9,
            f"SlidingWindowLog multi-cost retry_after (2nd expiry) wrong: {d_sw2}",
        )
        # Advance to exact boundary t=10.0 -> t=0 entry expired -> cost=3 now allowed!
        clk_sw.advance(6.0)
        d_sw3 = sw.try_acquire(3)
        check(d_sw3.allowed and abs(d_sw3.remaining - 0.0) < 1e-9, f"SlidingWindowLog expiry at boundary failed: {d_sw3}")

        # 5. CarryoverPeriodQuota rolls unused budget up to max_carryover across 1 and multiple periods
        clk_c = mod_clk.MonotonicClock(0.0)
        cq = mod_lim.CarryoverPeriodQuota(limit=10, period_seconds=60.0, max_carryover=5, clock=clk_c.now)
        cq.try_acquire(7)  # 3 left in period 0
        clk_c.advance(60.0)  # period 1 starts with 10 + min(5, 3) = 13!
        d_c1 = cq.try_acquire(13)
        check(d_c1.allowed and abs(d_c1.remaining - 0.0) < 1e-9, f"1-period carryover wrong: {d_c1}")
        # Denied in period 1 at t=75 -> retry_after = 120 - 75 = 45s
        clk_c.advance(15.0)
        d_c2 = cq.try_acquire(1)
        check(not d_c2.allowed and abs(d_c2.retry_after - 45.0) < 1e-9, f"Carryover retry_after wrong: {d_c2}")
        # Advance 3 empty periods -> carryover caps at max_carryover=5 -> available = 15 (NOT 30!)
        clk_c.advance(180.0)
        d_c3 = cq.try_acquire(15)
        check(d_c3.allowed and abs(d_c3.remaining - 0.0) < 1e-9, f"Multi-period carryover cap failed: {d_c3}")

        # 6. HierarchicalQuotaEngine: all-or-nothing atomicity (tenant denial does NOT consume user bucket!)
        clk_h = mod_clk.MonotonicClock(0.0)
        eng = mod_q.HierarchicalQuotaEngine(
            clock=clk_h.now,
            global_policy=mod_q.ScopePolicy(bucket=(10.0, 1.0)),
            default_tenant_policy=mod_q.ScopePolicy(bucket=(2.0, 0.5)),
            default_user_policy=mod_q.ScopePolicy(bucket=(5.0, 1.0)),
        )
        # User1 exhausts tenant A's 2 tokens
        check(eng.check("tA", "u1", cost=2).allowed, "Initial tA/u1 check failed")
        # User2 in tenant A has 5 full user tokens, but tenant A has 0 -> DENIED by tenant:tA with retry_after=2.0
        snap_before = eng.snapshot("tA", "u2")
        d_denied = eng.check("tA", "u2", cost=1)
        snap_after = eng.snapshot("tA", "u2")
        check(
            not d_denied.allowed
            and d_denied.denied_by == "tenant:tA"
            and abs(d_denied.retry_after - 2.0) < 1e-9
            and snap_before == snap_after,
            f"All-or-nothing atomicity violated on tenant denial: dec={d_denied}, before={snap_before}, after={snap_after}",
        )

        # 7. Multi-tenant fairness: tenant B is completely unaffected by tenant A saturation!
        d_tb = eng.check("tB", "u9", cost=2)
        check(d_tb.allowed, f"Tenant B unfairly blocked by tenant A saturation: {d_tb}")

        # 8. Global denial takes precedence and returns MAX retry_after across all denying scopes
        clk_g = mod_clk.MonotonicClock(0.0)
        eng_g = mod_q.HierarchicalQuotaEngine(
            clock=clk_g.now,
            global_policy=mod_q.ScopePolicy(bucket=(2.0, 0.25)),  # refill 1 takes 4.0s
            default_tenant_policy=mod_q.ScopePolicy(bucket=(2.0, 1.0)),  # refill 1 takes 1.0s
            default_user_policy=mod_q.ScopePolicy(bucket=(2.0, 2.0)),  # refill 1 takes 0.5s
        )
        eng_g.check("t1", "u1", cost=2)
        d_max = eng_g.check("t1", "u1", cost=1)
        check(
            not d_max.allowed
            and d_max.denied_by == "global"
            and abs(d_max.retry_after - 4.0) < 1e-9,
            f"Max retry_after / global denied_by wrong: {d_max}",
        )

        # 9. Custom tenant/user overrides work independently of defaults
        eng.set_tenant_policy("vip", mod_q.ScopePolicy(carryover=(5, 10.0, 3)))
        eng.set_user_policy("vip", "alice", mod_q.ScopePolicy(window=(4, 10.0)))
        check(
            eng.check("vip", "alice", cost=4).allowed
            and not eng.check("vip", "alice", cost=1).allowed
            and eng.check("vip", "alice", cost=1).denied_by == "user:vip/alice",
            "Custom tenant/user override policy failed",
        )

        # 10. Exact remaining returned on allowed hierarchical check is min across scopes
        clk_m = mod_clk.MonotonicClock(0.0)
        eng_m = mod_q.HierarchicalQuotaEngine(
            clock=clk_m.now,
            global_policy=mod_q.ScopePolicy(bucket=(10.0, 1.0)),
            default_tenant_policy=mod_q.ScopePolicy(bucket=(4.0, 1.0)),
            default_user_policy=mod_q.ScopePolicy(bucket=(8.0, 1.0)),
        )
        d_min = eng_m.check("t1", "u1", cost=1)
        check(d_min.allowed and abs(d_min.remaining - 3.0) < 1e-9, f"Allowed remaining should be min=3.0: {d_min}")

        # 11. Invalid constructor params rejected
        bad_cnt = 0
        for factory in (
            lambda: mod_lim.TokenBucket(0, 1.0, clock=clk.now),
            lambda: mod_lim.TokenBucket(1.0, 0, clock=clk.now),
            lambda: mod_lim.SlidingWindowLog(0, 10.0, clock=clk.now),
            lambda: mod_lim.CarryoverPeriodQuota(5, 0.0, clock=clk.now),
            lambda: mod_lim.CarryoverPeriodQuota(5, 10.0, max_carryover=-1, clock=clk.now),
        ):
            try:
                factory()
            except ValueError:
                bad_cnt += 1
        check(bad_cnt == 5, f"Expected 5 ValueErrors on invalid limiter params, got {bad_cnt}")

        # 12. Workspace cleanliness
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
    return _emit(True, ok, total, "", "All hierarchical rate & quota assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
