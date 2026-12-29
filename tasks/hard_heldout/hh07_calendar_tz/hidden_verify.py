"""Locked external verifier for hh07_calendar_tz."""

from __future__ import annotations

import ast
import json
import sys
from datetime import date, datetime, timedelta, timezone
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
    for fname in ("tzdb.py", "recurrence.py", "planner.py"):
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
        import planner as mod_pl  # type: ignore
        import recurrence as mod_rec  # type: ignore
        import tzdb as mod_tz  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. DST classification: spring-forward gap (2026-03-08 02:30 NY), fall-back fold (2026-11-01 01:30 NY), normal
        spring_gap = datetime(2026, 3, 8, 2, 30)
        fall_ambig = datetime(2026, 11, 1, 1, 30)
        normal_dt = datetime(2026, 6, 15, 10, 0)
        check(mod_tz.classify_local_time(spring_gap, "America/New_York") == "nonexistent", "Spring-forward gap not classified nonexistent")
        check(mod_tz.classify_local_time(fall_ambig, "America/New_York") == "ambiguous", "Fall-back overlap not classified ambiguous")
        check(mod_tz.classify_local_time(normal_dt, "America/New_York") == "normal", "Normal time not classified normal")

        # 2. Nonexistent resolution: shift_forward -> 03:30 EDT (07:30Z), raise -> NonexistentTimeError
        shifted = mod_tz.resolve_local_time(spring_gap, "America/New_York", nonexistent="shift_forward")
        check(
            shifted.hour == 3 and shifted.minute == 30 and shifted.astimezone(timezone.utc) == datetime(2026, 3, 8, 7, 30, tzinfo=timezone.utc),
            f"Spring-forward shift_forward wrong: {shifted.isoformat()} -> {shifted.astimezone(timezone.utc).isoformat()}",
        )
        nonex_raised = False
        try:
            mod_tz.resolve_local_time(spring_gap, "America/New_York", nonexistent="raise")
        except mod_tz.NonexistentTimeError:
            nonex_raised = True
        check(nonex_raised, "nonexistent='raise' did not raise NonexistentTimeError")

        # 3. Ambiguous resolution: first (fold=0, 05:30Z), second (fold=1, 06:30Z), raise -> AmbiguousTimeError
        amb_first = mod_tz.resolve_local_time(fall_ambig, "America/New_York", ambiguous="first")
        amb_second = mod_tz.resolve_local_time(fall_ambig, "America/New_York", ambiguous="second")
        check(
            amb_first.fold == 0
            and amb_first.astimezone(timezone.utc) == datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc)
            and amb_second.fold == 1
            and amb_second.astimezone(timezone.utc) == datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc),
            f"Ambiguous fold=0/1 resolution wrong: first={amb_first.astimezone(timezone.utc)}, second={amb_second.astimezone(timezone.utc)}",
        )
        amb_raised = False
        try:
            mod_tz.resolve_local_time(fall_ambig, "America/New_York", ambiguous="raise")
        except mod_tz.AmbiguousTimeError:
            amb_raised = True
        check(amb_raised, "ambiguous='raise' did not raise AmbiguousTimeError")

        # 4. Daily wall-clock recurrence across spring-forward DST shifts UTC by -1h while keeping 09:00 local + EXDATE exclusion
        ev_daily = mod_rec.RecurringEvent(
            start_local=datetime(2026, 3, 7, 9, 0),
            duration_minutes=60,
            tz_name="America/New_York",
            freq="DAILY",
            exdates_local=(date(2026, 3, 8),),
        )
        occ_daily = mod_rec.expand_occurrences(
            ev_daily,
            window_start_utc=datetime(2026, 3, 7, 0, 0, tzinfo=timezone.utc),
            window_end_utc=datetime(2026, 3, 10, 0, 0, tzinfo=timezone.utc),
        )
        # Mar 7 09:00 EST = 14:00Z; Mar 8 excluded; Mar 9 09:00 EDT = 13:00Z
        check(
            occ_daily == [
                (datetime(2026, 3, 7, 14, 0, tzinfo=timezone.utc), datetime(2026, 3, 7, 15, 0, tzinfo=timezone.utc)),
                (datetime(2026, 3, 9, 13, 0, tzinfo=timezone.utc), datetime(2026, 3, 9, 14, 0, tzinfo=timezone.utc)),
            ],
            f"Daily DST + EXDATE expansion wrong: {occ_daily}",
        )

        # 5. Nonexistent='skip' omits spring-forward gap occurrence cleanly
        ev_gap = mod_rec.RecurringEvent(
            start_local=datetime(2026, 3, 7, 2, 30),
            duration_minutes=30,
            tz_name="America/New_York",
            freq="DAILY",
        )
        occ_skip = mod_rec.expand_occurrences(
            ev_gap,
            window_start_utc=datetime(2026, 3, 7, 0, 0, tzinfo=timezone.utc),
            window_end_utc=datetime(2026, 3, 10, 0, 0, tzinfo=timezone.utc),
            nonexistent="skip",
        )
        check(
            len(occ_skip) == 2
            and occ_skip[0][0] == datetime(2026, 3, 7, 7, 30, tzinfo=timezone.utc)
            and occ_skip[1][0] == datetime(2026, 3, 9, 6, 30, tzinfo=timezone.utc),
            f"nonexistent='skip' wrong: {occ_skip}",
        )

        # 6. WEEKLY recurrence with byweekday and count
        ev_wk = mod_rec.RecurringEvent(
            start_local=datetime(2026, 3, 9, 10, 0),  # Monday
            duration_minutes=30,
            tz_name="UTC",
            freq="WEEKLY",
            byweekday=(0, 2, 4),  # Mon, Wed, Fri
            count=3,
        )
        occ_wk = mod_rec.expand_occurrences(
            ev_wk,
            window_start_utc=datetime(2026, 3, 9, 0, 0, tzinfo=timezone.utc),
            window_end_utc=datetime(2026, 3, 20, 0, 0, tzinfo=timezone.utc),
        )
        check(
            [s.day for s, _ in occ_wk] == [9, 11, 13],
            f"WEEKLY byweekday+count wrong: {occ_wk}",
        )

        # 7. Multi-participant cross-timezone free-slot overlap (NY EDT UTC-4, London GMT UTC+0, Tokyo JST UTC+9 on 2026-03-09 Mon)
        # Note: 2026-03-09: NY is ALREADY EDT (-04:00) [09:00-17:00 -> 13:00-21:00Z], London is GMT (+00:00) [09:00-17:00 -> 09:00-17:00Z]
        # Overlap of NY + London = 13:00Z..17:00Z.
        # Add busy blocks: NY busy 14:00Z..15:00Z, London recurring standup 16:00..16:30 London (16:00Z..16:30Z)
        # Remaining free slots >= 45 min: 13:00..14:00Z (60m), 15:00..16:00Z (60m); 16:30..17:00Z (30m) filtered out!
        p_ny = mod_pl.ParticipantSchedule(
            name="alice",
            tz_name="America/New_York",
            work_start_hour=9,
            work_end_hour=17,
            busy_utc=((datetime(2026, 3, 9, 14, 0, tzinfo=timezone.utc), datetime(2026, 3, 9, 15, 0, tzinfo=timezone.utc)),),
        )
        p_lon = mod_pl.ParticipantSchedule(
            name="bob",
            tz_name="Europe/London",
            work_start_hour=9,
            work_end_hour=17,
            recurring_busy=(
                mod_rec.RecurringEvent(
                    start_local=datetime(2026, 3, 9, 16, 0),
                    duration_minutes=30,
                    tz_name="Europe/London",
                    freq="DAILY",
                ),
            ),
        )
        slots = mod_pl.find_common_free_slots(
            [p_ny, p_lon],
            window_start_utc=datetime(2026, 3, 9, 0, 0, tzinfo=timezone.utc),
            window_end_utc=datetime(2026, 3, 10, 0, 0, tzinfo=timezone.utc),
            min_duration_minutes=45,
        )
        expected_slots = [
            (datetime(2026, 3, 9, 13, 0, tzinfo=timezone.utc), datetime(2026, 3, 9, 14, 0, tzinfo=timezone.utc)),
            (datetime(2026, 3, 9, 15, 0, tzinfo=timezone.utc), datetime(2026, 3, 9, 16, 0, tzinfo=timezone.utc)),
        ]
        check(slots == expected_slots, f"Cross-TZ free slots wrong: got {slots}, expected {expected_slots}")

        # 8. With Tokyo (JST +09:00, 09:00-23:00 -> 00:00Z-14:00Z), 3-way overlap narrows to 13:00Z..14:00Z only
        p_tyo = mod_pl.ParticipantSchedule(
            name="ken",
            tz_name="Asia/Tokyo",
            work_start_hour=9,
            work_end_hour=23,
        )
        slots_3way = mod_pl.find_common_free_slots(
            [p_ny, p_lon, p_tyo],
            window_start_utc=datetime(2026, 3, 9, 0, 0, tzinfo=timezone.utc),
            window_end_utc=datetime(2026, 3, 10, 0, 0, tzinfo=timezone.utc),
            min_duration_minutes=30,
        )
        check(
            slots_3way == [(datetime(2026, 3, 9, 13, 0, tzinfo=timezone.utc), datetime(2026, 3, 9, 14, 0, tzinfo=timezone.utc))],
            f"3-way cross-TZ overlap wrong: {slots_3way}",
        )

        # 9. Invalid IANA timezone rejected with ValueError
        bad_tz = False
        try:
            mod_tz.get_zone("Mars/Olympus_Mons")
        except ValueError:
            bad_tz = True
        check(bad_tz, "Invalid timezone did not raise ValueError")

        # 10. Workspace cleanliness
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
    return _emit(True, ok, total, "", "All calendar timezone & overlap assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
