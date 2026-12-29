"""Locked external verifier for h08_cache_lru_ttl."""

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
    target = ws / "cache_lru_ttl.py"
    if not target.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "cache_lru_ttl.py not found")

    spec = importlib.util.spec_from_file_location("cache_lru_ttl", target)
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
        Cache = mod.LRUTTLCache

        # 1. Caching None value must HIT and return None (not default!)
        t = [10.0]
        c = Cache(capacity=2, default_ttl=5.0, clock=lambda: t[0])
        c.set("n", None)
        sentinel = object()
        got = c.get("n", sentinel)
        check(got is None, "Cached None value returned default instead of None")
        check(c.stats()["hits"] == 1 and c.stats()["misses"] == 0, f"Cached None did not count as hit: {c.stats()}")

        # 2. Access-order refresh prevents evicting recently-read key
        c.set("a", 1)  # keys: n, a
        c.get("n")  # refresh n -> a is LRU
        c.set("b", 2)  # evicts a!
        check(c.get("a", "gone") == "gone", "LRU key 'a' was not evicted after 'n' was accessed")
        check(c.get("n", "gone") is None, "Refreshed key 'n' was wrongly evicted")
        check(c.stats()["evictions"] == 1, f"Expected 1 live eviction, got {c.stats()['evictions']}")

        # 3. Exact TTL boundary (>= expires_at) & expired entries purged before live eviction
        t[0] = 20.0
        c2 = Cache(capacity=2, default_ttl=5.0, clock=lambda: t[0])
        c2.set("old", 100, ttl=2.0)  # expires at 22.0
        c2.set("fresh", 200, ttl=10.0)  # expires at 30.0
        t[0] = 22.0  # 'old' expired at exact boundary
        check(c2.size() == 1, f"size() included expired key: {c2.size()}")
        c2.set("new", 300)  # should NOT evict 'fresh' because 'old' was expired!
        check(c2.get("fresh") == 200 and c2.get("new") == 300, "Expired entry caused live entry eviction")
        check(c2.stats()["evictions"] == 0, f"Expired purge wrongly counted as capacity eviction: {c2.stats()}")

        # 4. capacity == 0 works cleanly without crashing
        c0 = Cache(capacity=0)
        c0.set("x", 1)
        check(c0.size() == 0 and c0.get("x", "miss") == "miss", "capacity=0 failed")
        check(c0.stats()["misses"] == 1, "capacity=0 miss stats wrong")

        # 5. Invalid capacity / ttl raise ValueError
        bad_ok = 0
        for fn_call in [
            lambda: Cache(capacity=-1),
            lambda: Cache(capacity=1, default_ttl=0),
            lambda: c2.set("z", 1, ttl=-5),
        ]:
            try:
                fn_call()
            except ValueError:
                bad_ok += 1
        check(bad_ok == 3, f"Only rejected {bad_ok}/3 invalid capacity/ttl calls")

        # 6. Thread safety under concurrent gets/sets
        tc = Cache(capacity=50, default_ttl=60.0)
        tc.set("hot", 42)
        barrier = threading.Barrier(8)

        def worker(tid: int) -> None:
            barrier.wait()
            for i in range(100):
                tc.get("hot")
                tc.set(f"k-{tid}-{i}", i)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        st = tc.stats()
        check(tc.size() <= 50, f"Concurrent cache exceeded capacity: {tc.size()}")
        check(st["hits"] + st["misses"] == 800, f"Lost stats under concurrency: {st}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        return _emit(False, ok, total, "spec_edge_case", "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All cache_lru_ttl assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
