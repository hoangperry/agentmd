"""Locked external verifier for t06_rate_limiter."""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from pathlib import Path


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


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    target = ws / "rate_limiter.py"
    if not target.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "rate_limiter.py not found")

    spec = importlib.util.spec_from_file_location("rate_limiter", target)
    if spec is None or spec.loader is None:
        return _emit(False, 0, 1, "runtime_or_syntax", "Failed to load module")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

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

    try:
        RL = mod.RateLimiter

        # 1. Invalid constructor params raise ValueError
        bad_ctors = [
            dict(rate_per_sec=0, capacity=1),
            dict(rate_per_sec=-1, capacity=1),
            dict(rate_per_sec=1, capacity=0),
            dict(rate_per_sec=1, capacity=1, max_keys=0),
            dict(rate_per_sec=1, capacity=1, idle_ttl_sec=0),
        ]
        bad_ok = 0
        for kw in bad_ctors:
            try:
                RL(**kw)
            except ValueError:
                bad_ok += 1
        check(bad_ok == len(bad_ctors), f"Constructor only rejected {bad_ok}/{len(bad_ctors)} invalid configs")

        # 2. retry_after accuracy and non-consumption
        t = [10.0]
        rl = RL(rate_per_sec=2.0, capacity=3, max_keys=3, idle_ttl_sec=5.0, clock=lambda: t[0])
        check(rl.retry_after("a", 1.0) == 0.0, "Fresh key retry_after should be 0.0")
        check(rl.allow("a", 3.0) is True, "Burst of full capacity failed")
        ra = rl.retry_after("a", 1.0)
        check(abs(ra - 0.5) < 1e-6, f"Expected retry_after=0.5, got {ra}")
        check(rl.allow("a", 1.0) is False, "Empty bucket allowed request")

        # 3. cost > capacity returns False without consuming tokens; cost <= 0 raises ValueError
        t[0] = 20.0
        check(rl.allow("b", 4.0) is False, "cost > capacity should return False")
        check(rl.allow("b", 3.0) is True, "cost > capacity should not have consumed tokens")
        raised_cost = False
        try:
            rl.allow("b", 0.0)
        except ValueError:
            raised_cost = True
        check(raised_cost, "cost <= 0 did not raise ValueError")

        # 4. Backward clock jitter does not subtract tokens
        t[0] = 30.0
        rl2 = RL(rate_per_sec=1.0, capacity=2, clock=lambda: t[0])
        check(rl2.allow("k", 1.0) is True, "Initial allow failed")
        t[0] = 29.0
        check(rl2.allow("k", 1.0) is True, "Backward clock step broke token bucket")

        # 5. Idle TTL eviction
        t[0] = 100.0
        rl3 = RL(rate_per_sec=1.0, capacity=2, max_keys=5, idle_ttl_sec=10.0, clock=lambda: t[0])
        rl3.allow("old1")
        rl3.allow("old2")
        t[0] = 111.0
        check(rl3.active_keys() == 0, f"Expected 0 active keys after TTL, got {rl3.active_keys()}")

        # 6. Bounded max_keys LRU eviction
        t[0] = 200.0
        rl4 = RL(rate_per_sec=1.0, capacity=2, max_keys=2, idle_ttl_sec=60.0, clock=lambda: t[0])
        rl4.allow("k1", 2.0)  # k1 empty
        rl4.allow("k2", 2.0)  # k2 empty
        rl4.allow("k1", 1.0)  # touch k1 (denied, still MRU)
        rl4.allow("k3", 1.0)  # should evict k2, keeping max_keys == 2
        check(rl4.active_keys() == 2, f"max_keys violated: {rl4.active_keys()}")
        # k2 was evicted so it should get a fresh full bucket!
        check(rl4.allow("k2", 2.0) is True, "LRU key k2 was not evicted")

        # 7. Thread safety under heavy concurrent burst (exact capacity enforced)
        fixed_t = [500.0]
        rl_conc = RL(rate_per_sec=1.0, capacity=25, clock=lambda: fixed_t[0])
        barrier = threading.Barrier(10)
        granted = [0]
        g_lock = threading.Lock()

        def worker() -> None:
            barrier.wait()
            local = 0
            for _ in range(10):
                if rl_conc.allow("shared", 1.0):
                    local += 1
            with g_lock:
                granted[0] += local

        threads = [threading.Thread(target=worker) for _ in range(10)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        check(granted[0] == 25, f"Concurrent burst allowed {granted[0]} instead of exact 25")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        return _emit(False, ok, total, "spec_edge_case", "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All rate_limiter assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
