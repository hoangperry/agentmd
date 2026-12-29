"""Locked external verifier for h01_rrule_expander."""

from __future__ import annotations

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
    target = ws / "rrule_expander.py"
    if not target.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "rrule_expander.py not found")

    spec = importlib.util.spec_from_file_location("rrule_expander", target)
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
        # 1. Monthly month-end clamping preserving anchor day 31
        r1 = mod.expand_rrule("FREQ=MONTHLY;COUNT=4", "2025-01-31")
        check(
            r1 == ["2025-01-31", "2025-02-28", "2025-03-31", "2025-04-30"],
            f"Monthly clamp failed: {r1}",
        )

        # 2. Yearly leap-day clamping returning to Feb 29 in 2028
        r2 = mod.expand_rrule("FREQ=YEARLY;COUNT=5", "2024-02-29")
        check(
            r2 == ["2024-02-29", "2025-02-28", "2026-02-28", "2027-02-28", "2028-02-29"],
            f"Yearly leap-day clamp failed: {r2}",
        )

        # 3. WEEKLY with INTERVAL=2 and BYDAY=MO,WE,FR starting mid-week (2026-01-07 is Wed)
        r3 = mod.expand_rrule("RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE,FR;COUNT=5", "2026-01-07")
        check(
            r3 == ["2026-01-07", "2026-01-09", "2026-01-19", "2026-01-21", "2026-01-23"],
            f"Weekly BYDAY+INTERVAL failed: {r3}",
        )

        # 4. UNTIL compact format YYYYMMDD inclusive boundary
        r4 = mod.expand_rrule("FREQ=DAILY;INTERVAL=2;UNTIL=20260107", "2026-01-01")
        check(
            r4 == ["2026-01-01", "2026-01-03", "2026-01-05", "2026-01-07"],
            f"UNTIL compact failed: {r4}",
        )

        # 5. UNTIL before dtstart returns empty list
        r5 = mod.expand_rrule("FREQ=DAILY;UNTIL=2025-12-31", "2026-01-01")
        check(r5 == [], f"UNTIL < dtstart should return [], got {r5}")

        # 6. DAILY with BYDAY filtering
        r6 = mod.expand_rrule("FREQ=DAILY;BYDAY=SA,SU;COUNT=4", "2026-01-01")
        check(
            r6 == ["2026-01-03", "2026-01-04", "2026-01-10", "2026-01-11"],
            f"DAILY BYDAY failed: {r6}",
        )

        # 7. Reject COUNT + UNTIL together & invalid rules
        bad_rules = [
            "FREQ=DAILY;COUNT=2;UNTIL=2026-01-10",
            "FREQ=HOURLY;COUNT=2",
            "FREQ=DAILY;INTERVAL=0;COUNT=2",
            "FREQ=DAILY;COUNT=0",
            "FREQ=WEEKLY;BYDAY=XX;COUNT=2",
            "FREQ=DAILY;UNKNOWN=1",
        ]
        rejected = 0
        for br in bad_rules:
            try:
                mod.expand_rrule(br, "2026-01-01")
            except ValueError:
                rejected += 1
        check(rejected == len(bad_rules), f"Only rejected {rejected}/{len(bad_rules)} invalid RRULEs")

        # 8. Unbounded rule respects max_occurrences
        r8 = mod.expand_rrule("FREQ=DAILY", "2026-01-01", max_occurrences=4)
        check(len(r8) == 4 and r8[-1] == "2026-01-04", f"max_occurrences cap failed: {r8}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        return _emit(False, ok, total, "spec_edge_case", "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All rrule_expander assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
