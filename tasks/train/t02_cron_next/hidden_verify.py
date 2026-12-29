"""Locked external verifier for t02_cron_next."""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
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
    target = ws / "cron_next.py"
    if not target.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "cron_next.py not found")

    src = target.read_text(encoding="utf-8")
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"SyntaxError: {exc}")

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec"}:
            return _emit(False, 0, 1, "runtime_or_syntax", f"Forbidden call: {node.func.id}")

    spec = importlib.util.spec_from_file_location("cron_next", target)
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
        # 1. DOM + DOW OR semantics: 15th of month OR Monday (2026-01-01 is Thu -> next Mon is Jan 5)
        r1 = mod.next_run("0 9 15 * 1", "2026-01-01T00:00:00Z")
        check(r1 == "2026-01-05T09:00:00Z", f"DOM/DOW OR failed: got {r1}")

        # 2. DOM + DOW OR when DOM comes first (Jan 15 is Thu, after Tue Jan 13 -> Jan 15)
        r2 = mod.next_run("0 9 15 * 1", "2026-01-13T00:00:00Z")
        check(r2 == "2026-01-15T09:00:00Z", f"DOM/DOW OR (DOM first) failed: got {r2}")

        # 3. DOW 7 == Sunday (2026-01-04 is Sunday)
        r3 = mod.next_run("0 12 * * 7", "2026-01-01T00:00:00Z")
        check(r3 == "2026-01-04T12:00:00Z", f"DOW=7 Sunday failed: got {r3}")

        # 4. Range with step: 10-20/3 in minutes -> 10,13,16,19
        r4 = mod.next_run("10-20/3 5-7/2 * * *", "2026-01-01T05:13:00Z")
        check(r4 == "2026-01-01T05:16:00Z", f"Range/step failed: got {r4}")

        # 5. Leap year Feb 29 multi-year jump
        r5 = mod.next_run("0 0 29 2 *", "2025-03-01T00:00:00Z")
        check(r5 == "2028-02-29T00:00:00Z", f"Leap year Feb 29 failed: got {r5}")

        # 6. Century non-leap year 2100 skipped -> 2104-02-29
        r6 = mod.next_run("0 0 29 2 *", "2096-03-01T00:00:00Z")
        check(r6 == "2104-02-29T00:00:00Z", f"Century non-leap skip failed: got {r6}")

        # 7. Seconds present in after_iso still jumps to strictly next minute
        r7 = mod.next_run("* * * * *", "2026-06-15T12:00:45Z")
        check(r7 == "2026-06-15T12:01:00Z", f"Seconds handling failed: got {r7}")

        # 8. Invalid expressions raise ValueError
        bad_exprs = [
            "0 0 * *",
            "60 * * * *",
            "* 24 * * *",
            "*/0 * * * *",
            "10-5 * * * *",
            "0 0 31 2 *",
            "0 0 31 4 *",
            "0 0 * * 8",
        ]
        bad_rejected = 0
        for expr in bad_exprs:
            try:
                mod.next_run(expr, "2026-01-01T00:00:00Z")
            except ValueError:
                bad_rejected += 1
        check(bad_rejected == len(bad_exprs), f"Only rejected {bad_rejected}/{len(bad_exprs)} invalid cron exprs")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        return _emit(False, ok, total, "spec_edge_case", "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All cron_next assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
