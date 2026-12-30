"""Locked external verifier for hh15_cron_tz_scheduler."""

from __future__ import annotations

import ast
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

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
    for fname in ("parser.py", "scheduler.py"):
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
        import parser as mod_p  # type: ignore
        import scheduler as mod_s  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        ny = ZoneInfo("America/New_York")

        # 1. Parser handles month/DOW aliases, 7==0 Sunday, steps, and wildcard flags
        sp = mod_p.parse_cron("5-20/5 0,12 1,15 JAN-MAR 7,MON-WED")
        check(
            sp.minutes == frozenset({5, 10, 15, 20})
            and sp.hours == frozenset({0, 12})
            and sp.days == frozenset({1, 15})
            and sp.months == frozenset({1, 2, 3})
            and sp.weekdays == frozenset({0, 1, 2, 3})
            and sp.dom_wildcard is False
            and sp.dow_wildcard is False,
            f"Parsed CronSpec wrong: {sp}",
        )

        # 2. Parser rejects invalid field count, step<=0, inverted range, out-of-range
        bad_exprs = [
            "* * * *",
            "60 * * * *",
            "*/0 * * * *",
            "10-5 * * * *",
            "0 0 0 * *",
            "0 0 * 13 *",
            "0 0 * * 8",
        ]
        bad_caught = 0
        for expr in bad_exprs:
            try:
                mod_p.parse_cron(expr)
            except mod_p.CronSyntaxError:
                bad_caught += 1
        check(bad_caught == len(bad_exprs), f"Parser caught {bad_caught}/{len(bad_exprs)} invalid expressions")

        # 3. Naive datetime, negative count, bad tz_name, bad gap_policy rejected with ValueError
        val_errs = 0
        for call in (
            lambda: mod_s.next_runs("* * * * *", datetime(2025, 1, 1, 0, 0), 1),
            lambda: mod_s.next_runs("* * * * *", datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc), -1),
            lambda: mod_s.next_runs("* * * * *", datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc), 1, tz_name="Mars/Olympus"),
            lambda: mod_s.next_runs("* * * * *", datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc), 1, gap_policy="invalid"),
        ):
            try:
                call()
            except ValueError:
                val_errs += 1
        check(val_errs == 4, f"Expected 4 ValueErrors on invalid args, got {val_errs}")

        # 4. count == 0 returns []
        check(
            mod_s.next_runs("* * * * *", datetime(2025, 1, 1, tzinfo=timezone.utc), 0) == [],
            "count=0 did not return empty list",
        )

        # 5. Strictly greater than start (exact match on start is NOT returned)
        s0 = datetime(2025, 5, 1, 10, 0, tzinfo=timezone.utc)
        r_strict = mod_s.next_runs("0 10 * * *", s0, 2, tz_name="UTC")
        check(
            r_strict == [
                datetime(2025, 5, 2, 10, 0, tzinfo=timezone.utc),
                datetime(2025, 5, 3, 10, 0, tzinfo=timezone.utc),
            ],
            f"Strict-after start failed: {r_strict}",
        )

        # 6. DST Spring-Forward Gap (America/New_York 2024-03-10 02:30 does not exist): gap_policy="skip"
        s_gap = datetime(2024, 3, 9, 12, 0, tzinfo=ny)
        r_skip = mod_s.next_runs("30 2 * * *", s_gap, 2, tz_name="America/New_York", gap_policy="skip")
        check(
            len(r_skip) == 2
            and r_skip[0] == datetime(2024, 3, 11, 2, 30, tzinfo=ny)
            and r_skip[1] == datetime(2024, 3, 12, 2, 30, tzinfo=ny),
            f"DST spring-forward skip failed: {r_skip}",
        )

        # 7. DST Spring-Forward Gap: gap_policy="shift_forward" shifts 02:30 -> 03:00 EDT
        r_shift = mod_s.next_runs("30 2 * * *", s_gap, 2, tz_name="America/New_York", gap_policy="shift_forward")
        check(
            len(r_shift) == 2
            and r_shift[0] == datetime(2024, 3, 10, 3, 0, tzinfo=ny)
            and r_shift[0].utcoffset().total_seconds() == -4 * 3600
            and r_shift[1] == datetime(2024, 3, 11, 2, 30, tzinfo=ny),
            f"DST spring-forward shift_forward failed: {r_shift}",
        )

        # 8. DST Spring-Forward shift_forward deduplicates multiple gap times (02:15, 02:45, 03:00 -> single 03:00)
        r_dedup = mod_s.next_runs("0,15,45 2,3 * * *", datetime(2024, 3, 10, 1, 50, tzinfo=ny), 3, tz_name="America/New_York", gap_policy="shift_forward")
        check(
            r_dedup == [
                datetime(2024, 3, 10, 3, 0, tzinfo=ny),
                datetime(2024, 3, 10, 3, 15, tzinfo=ny),
                datetime(2024, 3, 10, 3, 45, tzinfo=ny),
            ],
            f"DST shift_forward deduplication failed: {r_dedup}",
        )

        # 9. DST Fall-Back Ambiguous Fold (America/New_York 2024-11-03 01:30): fires ONCE on fold=0 (EDT), NO double-fire!
        s_fold = datetime(2024, 11, 3, 0, 0, tzinfo=ny)
        r_fold = mod_s.next_runs("30 1 * * *", s_fold, 2, tz_name="America/New_York")
        check(
            len(r_fold) == 2
            and r_fold[0] == datetime(2024, 11, 3, 1, 30, fold=0, tzinfo=ny)
            and r_fold[0].fold == 0
            and r_fold[0].utcoffset().total_seconds() == -4 * 3600
            and r_fold[1] == datetime(2024, 11, 4, 1, 30, tzinfo=ny),
            f"DST fall-back fold single-fire failed: {[(d.isoformat(), d.fold) for d in r_fold]}",
        )

        # 10. Fall-back starting AFTER fold=0 (01:30 EDT) MUST NOT fire on fold=1 (01:30 EST)
        s_after_f0 = datetime(2024, 11, 3, 1, 40, fold=0, tzinfo=ny)
        r_no_f1 = mod_s.next_runs("30 1 * * *", s_after_f0, 1, tz_name="America/New_York")
        check(
            r_no_f1 == [datetime(2024, 11, 4, 1, 30, tzinfo=ny)],
            f"Fall-back fired erroneously on fold=1: {[(d.isoformat(), d.fold) for d in r_no_f1]}",
        )

        # 11. POSIX DOM + DOW OR semantics when both restricted (15th OR Monday in Jan 2025)
        # Jan 2025: Mondays are 6, 13, 20, 27; 15th is Wed -> 6, 13, 15, 20
        r_or = mod_s.next_runs("0 9 15 1 MON", datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc), 4, tz_name="UTC")
        check(
            [d.day for d in r_or] == [6, 13, 15, 20],
            f"POSIX DOM/DOW OR rule failed: {[d.isoformat() for d in r_or]}",
        )

        # 12. DOM wildcard '*' + DOW restricted uses AND (only Mondays!)
        r_and = mod_s.next_runs("0 9 * 1 MON", datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc), 3, tz_name="UTC")
        check(
            [d.day for d in r_and] == [6, 13, 20],
            f"DOM='*' + DOW restricted failed: {[d.isoformat() for d in r_and]}",
        )

        # 13. Non-wildcard step on DOM ('*/15') + DOW restricted STILL uses OR rule per POSIX
        # */15 -> days 1, 16, 31; MON -> 6, 13, 20, 27 -> first 4 after Jan 1 00:00: 1(09:00), 6, 13, 16
        r_step_or = mod_s.next_runs("0 9 */15 1 MON", datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc), 4, tz_name="UTC")
        check(
            [d.day for d in r_step_or] == [1, 6, 13, 16],
            f"DOM step + DOW OR rule failed: {[d.isoformat() for d in r_step_or]}",
        )

        # 14. Leap-year Feb 29 jumps cleanly from 2024 -> 2028 -> 2032
        r_leap = mod_s.next_runs("0 0 29 2 *", datetime(2024, 3, 1, 0, 0, tzinfo=timezone.utc), 2, tz_name="UTC")
        check(
            r_leap == [
                datetime(2028, 2, 29, 0, 0, tzinfo=timezone.utc),
                datetime(2032, 2, 29, 0, 0, tzinfo=timezone.utc),
            ],
            f"Leap-year Feb 29 failed: {r_leap}",
        )

        # 15. Month-end 31st skips 30-day months (Apr -> May -> Jul)
        r_m31 = mod_s.next_runs("0 8 31 * *", datetime(2025, 3, 31, 9, 0, tzinfo=timezone.utc), 3, tz_name="UTC")
        check(
            [(d.month, d.day) for d in r_m31] == [(5, 31), (7, 31), (8, 31)],
            f"Month-end 31st boundary failed: {r_m31}",
        )

        # 16. Strictly ascending UTC timestamps across hourly fold transition
        r_hourly = mod_s.next_runs("0 * * * *", datetime(2024, 11, 2, 23, 30, tzinfo=ny), 5, tz_name="America/New_York")
        epochs = [d.timestamp() for d in r_hourly]
        check(
            len(r_hourly) == 5
            and all(epochs[i] < epochs[i + 1] for i in range(4))
            and [(d.hour, d.fold) for d in r_hourly] == [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0)],
            f"Hourly fall-back sequence wrong: {[(d.isoformat(), d.fold) for d in r_hourly]}",
        )

        # 17. Workspace cleanliness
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
    return _emit(True, ok, total, "", "All cron TZ scheduler assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
