"""Locked external verifier for ht06_job_queue."""

from __future__ import annotations

import ast
import json
import sys
import tempfile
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
    for fname in ("queue.py", "worker.py", "scheduler.py"):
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
        import queue as jq  # type: ignore
        import scheduler as jsched  # type: ignore
        import worker as jw  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "jobs.sqlite"
            q = jq.JobQueue(db, base_backoff_sec=2.0)

            # 1. Idempotency key deduplication
            j1 = q.enqueue({"n": 1}, idempotency_key="order-42", now=100.0)
            j1_dup = q.enqueue({"n": 999}, idempotency_key="order-42", now=101.0)
            check(j1 == j1_dup, f"Idempotency dedup failed: {j1} != {j1_dup}")
            got1 = q.get_job(j1)
            check(got1 is not None and got1.payload == {"n": 1}, f"Original payload overwritten on dedup: {got1}")

            # 2. Invalid max_attempts rejected
            bad_ma = False
            try:
                q.enqueue({"x": 1}, max_attempts=0, now=100.0)
            except ValueError:
                bad_ma = True
            check(bad_ma, "max_attempts=0 not rejected")

            # 3. Delayed job not acquired early
            j_delay = q.enqueue({"delayed": True}, delay_sec=50.0, now=100.0)
            leased1 = q.acquire("w1", lease_sec=10.0, now=100.0)
            check(leased1 is not None and leased1.job_id == j1 and leased1.attempts == 1 and leased1.lease_token, f"Acquire failed: {leased1}")
            check(q.acquire("w2", lease_sec=10.0, now=120.0) is None, "Delayed job acquired before available_at")

            # 4. Stale/wrong lease_token rejected on ack & fail
            check(q.ack(j1, "wrong-token") is False, "Wrong lease_token accepted by ack()")
            bad_fail = False
            try:
                q.fail(j1, "wrong-token", "err", now=102.0)
            except ValueError:
                bad_fail = True
            check(bad_fail, "Wrong lease_token not rejected by fail()")

            # 5. Lease expiration & reclaim with exponential backoff (attempt 1 -> +2.0s)
            rec_early = jsched.reclaim_and_count(q, now=105.0)
            check(rec_early["reclaimed_count"] == 0, f"Premature lease reclaim: {rec_early}")
            rec_due = jsched.reclaim_and_count(q, now=110.0)
            check(rec_due["reclaimed_ids"] == [j1] and rec_due["reclaimed_count"] == 1, f"Expired lease not reclaimed: {rec_due}")
            j1_after_rec = q.get_job(j1)
            check(
                j1_after_rec is not None
                and j1_after_rec.status == "pending"
                and abs(j1_after_rec.available_at - 112.0) < 1e-6,
                f"Expected backoff to 112.0, got {j1_after_rec}",
            )
            # Old lease token must now fail ack
            check(q.ack(j1, leased1.lease_token) is False, "Stale token after reclaim succeeded on ack")

            # 6. Retry backoff scaling (attempt 2 -> +4.0s) and dead-letter after max_attempts=3
            leased2 = q.acquire("w2", lease_sec=10.0, now=112.0)
            check(leased2 is not None and leased2.attempts == 2, f"Second acquire failed: {leased2}")
            st2 = q.fail(j1, leased2.lease_token, "db_timeout", now=113.0)
            j1_s2 = q.get_job(j1)
            check(
                st2 == "pending" and j1_s2 is not None and abs(j1_s2.available_at - 117.0) < 1e-6 and j1_s2.last_error == "db_timeout",
                f"Attempt 2 backoff wrong: st={st2}, job={j1_s2}",
            )
            check(abs(jsched.compute_backoff(3, 2.0) - 8.0) < 1e-6, "compute_backoff formula wrong")

            leased3 = q.acquire("w3", lease_sec=10.0, now=117.0)
            check(leased3 is not None and leased3.attempts == 3, f"Third acquire failed: {leased3}")
            st3 = q.fail(j1, leased3.lease_token, "fatal_err", now=118.0)
            dead_list = q.list_dead_letters()
            check(
                st3 == "dead" and len(dead_list) == 1 and dead_list[0].job_id == j1 and dead_list[0].last_error == "fatal_err",
                f"Dead-letter transition wrong: st={st3}, dead={dead_list}",
            )

            # 7. run_worker_once handles delayed job when due -> completed
            handled: list[int] = []
            res_once = jw.run_worker_once(q, "w4", lambda job: handled.append(job.job_id), now=155.0)
            j_del_done = q.get_job(j_delay)
            check(
                res_once == "completed" and handled == [j_delay] and j_del_done is not None and j_del_done.status == "completed",
                f"run_worker_once completion failed: res={res_once}, job={j_del_done}",
            )

            # 8. Concurrent multi-worker stress test: 30 jobs across 6 threads -> ZERO double deliveries!
            db2 = Path(td) / "concurrent.sqlite"
            q2 = jq.JobQueue(db2, base_backoff_sec=0.001)
            expected_ids = {q2.enqueue({"idx": i}, max_attempts=2, now=0.0) for i in range(30)}

            seen_lock = threading.Lock()
            delivered: list[int] = []

            def worker_handler(job) -> None:
                time.sleep(0.002)
                with seen_lock:
                    delivered.append(job.job_id)

            summary = jw.run_concurrent_workers(db2, num_workers=6, handler=worker_handler, lease_sec=10.0, base_backoff_sec=0.001)
            check(
                summary["completed"] == 30 and len(delivered) == 30 and set(delivered) == expected_ids,
                f"Concurrent double-delivery or missed job: summary={summary}, unique={len(set(delivered))}/{len(delivered)}",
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
    return _emit(True, ok, total, "", "All SQLite lease job queue assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
