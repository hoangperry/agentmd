"""Locked external verifier for hh13_circuit_breaker."""

from __future__ import annotations

import ast
import concurrent.futures
import json
import sys
import threading
import time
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
    for fname in ("clock.py", "breaker.py", "retry.py", "bulkhead.py"):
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
        import breaker as mod_cb  # type: ignore
        import bulkhead as mod_bh  # type: ignore
        import clock as mod_clk  # type: ignore
        import retry as mod_ret  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. FakeClock advances on sleep and rejects negative advance
        clk = mod_clk.FakeClock(100.0)
        clk.sleep(1.5)
        clk.advance(2.5)
        neg_err = False
        try:
            clk.advance(-1.0)
        except ValueError:
            neg_err = True
        check(
            clk.now() == 104.0 and clk.sleeps == [1.5] and neg_err,
            f"FakeClock behavior wrong: now={clk.now()}, sleeps={clk.sleeps}, neg_err={neg_err}",
        )

        # 2. Sliding-window expiration prevents false circuit trip
        clk_w = mod_clk.FakeClock(0.0)
        cb_w = mod_cb.CircuitBreaker(
            failure_threshold=3,
            recovery_timeout=10.0,
            window_seconds=5.0,
            clock=clk_w.now,
        )

        def fail_fn() -> None:
            raise RuntimeError("boom")

        for t_step in (0.0, 2.0):
            clk_w.advance(t_step - clk_w.now())
            try:
                cb_w.call(fail_fn)
            except RuntimeError:
                pass
        # Advance to t=6.0 so t=0.0 failure expired (>5s old); another failure gives only 2 in window!
        clk_w.advance(4.0)
        try:
            cb_w.call(fail_fn)
        except RuntimeError:
            pass
        check(
            cb_w.state == mod_cb.CircuitState.CLOSED and cb_w.stats()["failures_in_window"] == 2,
            f"Sliding window did not expire old failure: {cb_w.stats()}",
        )

        # Success inside window_seconds must NOT wipe out non-expired sliding-window failures
        cb_w.call(lambda: "ok")
        check(
            cb_w.stats()["failures_in_window"] == 2,
            f"Success wiped sliding-window failures prematurely: {cb_w.stats()}",
        )

        # Third failure inside window trips to OPEN
        clk_w.advance(0.5)
        try:
            cb_w.call(fail_fn)
        except RuntimeError:
            pass
        check(cb_w.state == mod_cb.CircuitState.OPEN, f"Circuit did not trip OPEN: {cb_w.state}")

        # 3. OPEN rejects calls with CircuitOpenError and tracks rejected_calls
        open_rejected = False
        try:
            cb_w.call(lambda: "should_not_run")
        except mod_cb.CircuitOpenError:
            open_rejected = True
        check(open_rejected and cb_w.stats()["rejected_calls"] == 1, "OPEN did not reject with CircuitOpenError")

        # 4. OPEN -> HALF_OPEN after recovery_timeout
        clk_w.advance(9.9)
        check(cb_w.state == mod_cb.CircuitState.OPEN, "Transitioned to HALF_OPEN too early")
        clk_w.advance(0.2)
        check(cb_w.state == mod_cb.CircuitState.HALF_OPEN, "Did not transition OPEN -> HALF_OPEN after timeout")

        # 5. HALF_OPEN failure immediately re-opens circuit
        try:
            cb_w.call(fail_fn)
        except RuntimeError:
            pass
        check(cb_w.state == mod_cb.CircuitState.OPEN, "HALF_OPEN failure did not immediately re-open circuit")

        # 6. HALF_OPEN concurrency limit (half_open_max_calls=1) blocks second concurrent probe
        clk_h = mod_clk.FakeClock(0.0)
        cb_h = mod_cb.CircuitBreaker(
            failure_threshold=1,
            recovery_timeout=5.0,
            half_open_max_calls=1,
            success_threshold=2,
            clock=clk_h.now,
        )
        try:
            cb_h.call(fail_fn)
        except RuntimeError:
            pass
        clk_h.advance(5.0)
        entered = threading.Event()
        release = threading.Event()

        def slow_probe() -> str:
            entered.set()
            release.wait(timeout=2.0)
            return "probe-ok"

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(cb_h.call, slow_probe)
            entered.wait(timeout=1.0)
            second_rejected = False
            try:
                cb_h.call(lambda: "second")
            except mod_cb.CircuitOpenError:
                second_rejected = True
            release.set()
            r1 = f1.result(timeout=2.0)
        check(
            second_rejected and r1 == "probe-ok" and cb_h.state == mod_cb.CircuitState.HALF_OPEN,
            f"HALF_OPEN concurrency gate failed: second_rejected={second_rejected}, state={cb_h.state}",
        )

        # 7. Second consecutive HALF_OPEN success closes circuit
        r2 = cb_h.call(lambda: "probe-2")
        check(
            r2 == "probe-2" and cb_h.state == mod_cb.CircuitState.CLOSED,
            f"HALF_OPEN did not close after success_threshold=2: state={cb_h.state}",
        )

        # 8. execute_with_retry: exponential backoff capped by max_delay + jitter + NO sleep on final fail
        clk_r = mod_clk.FakeClock(0.0)
        attempts_seen = 0

        def always_fail() -> None:
            nonlocal attempts_seen
            attempts_seen += 1
            raise RuntimeError(f"err-{attempts_seen}")

        pol = mod_ret.RetryPolicy(
            max_attempts=4,
            base_delay=0.5,
            max_delay=1.2,
            backoff_factor=2.0,
            retry_on=(RuntimeError,),
            jitter_fn=lambda d: d + 0.1,
        )
        final_msg = ""
        try:
            mod_ret.execute_with_retry(always_fail, pol, sleep_fn=clk_r.sleep)
        except RuntimeError as exc:
            final_msg = str(exc)
        # Delays: min(1.2,0.5)+0.1=0.6, min(1.2,1.0)+0.1=1.1, min(1.2,2.0)+0.1=1.3 -> 3 sleeps, NOT 4!
        check(
            attempts_seen == 4
            and final_msg == "err-4"
            and len(clk_r.sleeps) == 3
            and [round(s, 3) for s in clk_r.sleeps] == [0.6, 1.1, 1.3],
            f"Retry backoff/cap/sleeps wrong: attempts={attempts_seen}, sleeps={clk_r.sleeps}, msg={final_msg}",
        )

        # 9. Non-retryable exception NOT retried
        clk_nr = mod_clk.FakeClock(0.0)
        nr_calls = 0

        def bad_val() -> None:
            nonlocal nr_calls
            nr_calls += 1
            raise ValueError("not retryable")

        nr_caught = False
        try:
            mod_ret.execute_with_retry(bad_val, RetryPolicy := mod_ret.RetryPolicy(max_attempts=4, retry_on=(RuntimeError,)), sleep_fn=clk_nr.sleep)
        except ValueError:
            nr_caught = True
        check(nr_caught and nr_calls == 1 and clk_nr.sleeps == [], f"Retried non-retryable error: calls={nr_calls}")

        # 10. Retry MUST NOT retry CircuitOpenError
        clk_co = mod_clk.FakeClock(0.0)
        cb_open = mod_cb.CircuitBreaker(failure_threshold=1, recovery_timeout=30.0, clock=clk_co.now)
        try:
            cb_open.call(fail_fn)
        except RuntimeError:
            pass
        co_caught = False
        try:
            mod_ret.execute_with_retry(
                lambda: "never",
                mod_ret.RetryPolicy(max_attempts=5, retry_on=(Exception,)),
                sleep_fn=clk_co.sleep,
                breaker=cb_open,
            )
        except mod_cb.CircuitOpenError:
            co_caught = True
        check(
            co_caught and clk_co.sleeps == [] and cb_open.stats()["rejected_calls"] == 1,
            f"execute_with_retry retried CircuitOpenError: sleeps={clk_co.sleeps}, stats={cb_open.stats()}",
        )

        # 11. Bulkhead releases permit on exception (zero permit leak!)
        bh_leak = mod_bh.Bulkhead(max_concurrent=1, max_queue=0)
        for _ in range(3):
            try:
                bh_leak.submit(fail_fn)
            except RuntimeError:
                pass
        res_after = bh_leak.submit(lambda: "recovered")
        st_leak = bh_leak.stats()
        check(
            res_after == "recovered"
            and st_leak["active"] == 0
            and st_leak["failed"] == 3
            and st_leak["completed"] == 1,
            f"Bulkhead leaked permit on exception: {st_leak}",
        )

        # 12. Bulkhead thread-safe concurrency cap + bounded queue + overflow rejection
        bh = mod_bh.Bulkhead(max_concurrent=2, max_queue=2)
        gate_ev = threading.Event()
        started_lock = threading.Lock()
        started_count = 0

        def work_item(idx: int) -> int:
            nonlocal started_count
            with started_lock:
                started_count += 1
            gate_ev.wait(timeout=1.5)
            return idx

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            futs = [pool.submit(bh.submit, work_item, i) for i in range(6)]
            # Wait briefly until active+queued saturates and overflow rejects
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                s = bh.stats()
                if s["active"] == 2 and s["rejected"] >= 2:
                    break
                time.sleep(0.01)
            gate_ev.set()
            ok_vals: list[int] = []
            rej_count = 0
            for fut in futs:
                try:
                    ok_vals.append(fut.result(timeout=2.0))
                except mod_bh.BulkheadRejectedError:
                    rej_count += 1
        st_bh = bh.stats()
        check(
            st_bh["peak_active"] <= 2
            and st_bh["active"] == 0
            and st_bh["queued"] == 0
            and len(ok_vals) == 4
            and rej_count == 2
            and st_bh["completed"] == 4
            and st_bh["rejected"] == 2,
            f"Bulkhead concurrency/queue/rejection failed: stats={st_bh}, ok={len(ok_vals)}, rej={rej_count}",
        )

        # 13. Invalid constructor params rejected
        bad_params = 0
        for factory in (
            lambda: mod_cb.CircuitBreaker(failure_threshold=0),
            lambda: mod_cb.CircuitBreaker(recovery_timeout=0),
            lambda: mod_bh.Bulkhead(max_concurrent=0),
            lambda: mod_bh.Bulkhead(max_concurrent=1, max_queue=-1),
        ):
            try:
                factory()
            except ValueError:
                bad_params += 1
        check(bad_params == 4, f"Expected 4 ValueErrors for invalid params, got {bad_params}")

        # 14. Workspace cleanliness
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
    return _emit(True, ok, total, "", "All circuit breaker & bulkhead assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
