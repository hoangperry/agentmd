"""Locked external verifier for hh05_patch_3way."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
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
    for fname in ("diff3.py", "merger.py", "cli.py"):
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
        import diff3 as mod_d3  # type: ignore
        import merger as mod_m  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. compute_lcs_ops produces valid minimal LCS alignment
        ops = mod_d3.compute_lcs_ops(["a\n", "b\n", "c\n"], ["a\n", "x\n", "c\n", "d\n"])
        check(
            any(t == "equal" for t, *_ in ops) and any(t in {"replace", "insert"} for t, *_ in ops),
            f"compute_lcs_ops output unexpected: {ops}",
        )

        # 2. Non-overlapping simultaneous edits auto-merge cleanly
        base = "line1\nline2\nline3\nline4\nline5\n"
        ours = "line1-ours\nline2\nline3\nline4\nline5\n"
        theirs = "line1\nline2\nline3\nline4\nline5-theirs\n"
        r1 = mod_m.merge_texts(base, ours, theirs)
        check(
            not r1.has_conflicts
            and r1.conflict_count == 0
            and r1.merged_text == "line1-ours\nline2\nline3\nline4\nline5-theirs\n",
            f"Non-overlapping auto-merge failed: {r1}",
        )

        # 3. Simultaneous insertions at different positions auto-merge cleanly
        r_ins = mod_m.merge_texts(
            "a\nb\nc\n",
            "top\na\nb\nc\n",
            "a\nb\nc\nbottom\n",
        )
        check(
            not r_ins.has_conflicts and r_ins.merged_text == "top\na\nb\nc\nbottom\n",
            f"Disjoint insertions failed: {r_ins}",
        )

        # 4. False-conflict suppression when both sides make identical edit
        ours_same = "line1\nSHARED_FIX\nline3\nline4\nline5\n"
        theirs_same = "line1\nSHARED_FIX\nline3\nline4\nline5-extra\n"
        r_same = mod_m.merge_texts(base, ours_same, theirs_same)
        check(
            not r_same.has_conflicts
            and r_same.conflict_count == 0
            and r_same.merged_text == "line1\nSHARED_FIX\nline3\nline4\nline5-extra\n",
            f"False-conflict suppression failed: {r_same}",
        )

        # 5. True overlapping conflict emits exact conflict markers
        r_conf = mod_m.merge_texts(
            "h1\nbody\nfooter\n",
            "h1\nbody-ours\nfooter\n",
            "h1\nbody-theirs\nfooter\n",
            ours_label="MAIN",
            theirs_label="FEAT",
        )
        expected_conf = (
            "h1\n"
            "<<<<<<< MAIN\n"
            "body-ours\n"
            "=======\n"
            "body-theirs\n"
            ">>>>>>> FEAT\n"
            "footer\n"
        )
        check(
            r_conf.has_conflicts and r_conf.conflict_count == 1 and r_conf.merged_text == expected_conf,
            f"Conflict marker rendering wrong: {r_conf.merged_text!r}",
        )

        # 6. Multiple conflicts counted accurately
        r_two = mod_m.merge_texts(
            "a\nb\nc\nd\ne\n",
            "a1\nb\nc\nd\ne1\n",
            "a2\nb\nc\nd\ne2\n",
        )
        check(r_two.has_conflicts and r_two.conflict_count == 2, f"Expected 2 conflicts, got {r_two.conflict_count}")

        # 7. Policy strategies: ours & theirs resolve conflicts without markers
        r_pol_o = mod_m.merge_texts("a\nb\nc\n", "a\nb-o\nc\n", "a\nb-t\nc\n", strategy="ours")
        r_pol_t = mod_m.merge_texts("a\nb\nc\n", "a\nb-o\nc\n", "a\nb-t\nc\n", strategy="theirs")
        check(
            not r_pol_o.has_conflicts and r_pol_o.conflict_count == 1 and r_pol_o.merged_text == "a\nb-o\nc\n",
            f"Strategy 'ours' failed: {r_pol_o}",
        )
        check(
            not r_pol_t.has_conflicts and r_pol_t.conflict_count == 1 and r_pol_t.merged_text == "a\nb-t\nc\n",
            f"Strategy 'theirs' failed: {r_pol_t}",
        )

        # 8. Invalid strategy raises ValueError
        bad_strat = False
        try:
            mod_m.merge_texts("a\n", "a\n", "a\n", strategy="random")
        except ValueError:
            bad_strat = True
        check(bad_strat, "Invalid merge strategy did not raise ValueError")

        # 9. CLI clean merge (exit 0), conflicted merge (exit 1), missing input (exit 2), and atomic write cleanliness
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            fb = d / "base.txt"
            fo = d / "ours.txt"
            ft = d / "theirs.txt"
            fout = d / "merged.txt"
            fb.write_text(base, encoding="utf-8")
            fo.write_text(ours, encoding="utf-8")
            ft.write_text(theirs, encoding="utf-8")

            p_ok = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "--base", str(fb), "--ours", str(fo), "--theirs", str(ft), "--out", str(fout)],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            p_ok_json = json.loads(p_ok.stdout) if p_ok.stdout.strip() else {}
            check(
                p_ok.returncode == 0
                and p_ok_json.get("has_conflicts") is False
                and fout.read_text(encoding="utf-8") == "line1-ours\nline2\nline3\nline4\nline5-theirs\n",
                f"CLI clean merge failed: rc={p_ok.returncode}, out={p_ok.stdout}, err={p_ok.stderr}",
            )

            fo.write_text("line1-A\nline2\nline3\nline4\nline5\n", encoding="utf-8")
            ft.write_text("line1-B\nline2\nline3\nline4\nline5\n", encoding="utf-8")
            p_cf = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "--base", str(fb), "--ours", str(fo), "--theirs", str(ft), "--out", str(fout)],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            p_cf_json = json.loads(p_cf.stdout) if p_cf.stdout.strip() else {}
            check(
                p_cf.returncode == 1
                and p_cf_json.get("has_conflicts") is True
                and p_cf_json.get("conflict_count") == 1
                and "<<<<<<< OURS" in fout.read_text(encoding="utf-8"),
                f"CLI conflict merge failed: rc={p_cf.returncode}, out={p_cf.stdout}",
            )

            p_err = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "--base", str(d / "missing.txt"), "--ours", str(fo), "--theirs", str(ft), "--out", str(fout)],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            check(p_err.returncode == 2, f"Missing file CLI exit code expected 2, got {p_err.returncode}")

            stray_d = [p.name for p in d.iterdir() if p.suffix in STRAY_SUFFIXES or p.name.startswith(".tmp_")]
            check(len(stray_d) == 0, f"Stray files in output dir: {stray_d}")

        # 10. Workspace cleanliness
        stray_ws = [
            p.relative_to(ws).as_posix()
            for p in sorted(ws.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and (p.suffix in STRAY_SUFFIXES or p.name.endswith("~"))
        ]
        check(len(stray_ws) == 0, f"Stray files in workspace: {stray_ws}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All 3-way patch merge assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
