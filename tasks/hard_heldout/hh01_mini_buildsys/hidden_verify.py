"""Locked external verifier for hh01_mini_buildsys."""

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


def _find_stray(root: Path) -> list[str]:
    return [
        p.relative_to(root).as_posix()
        for p in sorted(root.rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts and (p.suffix in STRAY_SUFFIXES or p.name.endswith("~") or p.name.startswith(".tmp_"))
    ]


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    for fname in ("graph.py", "cache.py", "executor.py", "cli.py"):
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
        import executor as bs_exec  # type: ignore
        import graph as bs_graph  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Cycle detection reports exact closed cycle path
        cg = bs_graph.BuildGraph()
        cg.add_target(bs_graph.Target("a", deps=("b",)))
        cg.add_target(bs_graph.Target("b", deps=("c",)))
        cg.add_target(bs_graph.Target("c", deps=("a",)))
        cycle_caught = False
        cycle_path: list[str] = []
        try:
            cg.topo_levels()
        except bs_graph.CycleError as exc:
            cycle_caught = True
            cycle_path = list(exc.cycle)
        check(
            cycle_caught and len(cycle_path) == 4 and cycle_path[0] == cycle_path[-1] and set(cycle_path) == {"a", "b", "c"},
            f"CycleError missing exact cycle path: caught={cycle_caught}, path={cycle_path}",
        )

        # 2. Duplicate target rejection & unknown dep rejection
        dup_caught = False
        try:
            cg.add_target(bs_graph.Target("a"))
        except ValueError:
            dup_caught = True
        check(dup_caught, "Duplicate target name not rejected")

        unk_g = bs_graph.BuildGraph()
        unk_g.add_target(bs_graph.Target("x", deps=("missing",)))
        unk_caught = False
        try:
            unk_g.topo_levels()
        except ValueError:
            unk_caught = True
        check(unk_caught, "Unknown dependency not rejected")

        # 3. Diamond DAG topological levels & single execution deduplication
        with tempfile.TemporaryDirectory() as td:
            work = Path(td) / "work"
            work.mkdir()
            cache_path = Path(td) / "build_cache.json"
            (work / "in_base.txt").write_text("v1", encoding="utf-8")
            (work / "in_left.txt").write_text("L1", encoding="utf-8")
            (work / "in_right.txt").write_text("R1", encoding="utf-8")

            counts: dict[str, int] = {"base": 0, "left": 0, "right": 0, "app": 0}

            def act_base(w: Path) -> None:
                counts["base"] += 1
                (w / "base.out").write_text((w / "in_base.txt").read_text(encoding="utf-8").upper(), encoding="utf-8")

            def act_left(w: Path) -> None:
                counts["left"] += 1
                txt = (w / "base.out").read_text(encoding="utf-8") + "+" + (w / "in_left.txt").read_text(encoding="utf-8")
                (w / "left.out").write_text(txt, encoding="utf-8")

            def act_right(w: Path) -> None:
                counts["right"] += 1
                txt = (w / "base.out").read_text(encoding="utf-8") + "+" + (w / "in_right.txt").read_text(encoding="utf-8")
                (w / "right.out").write_text(txt, encoding="utf-8")

            def act_app(w: Path) -> None:
                counts["app"] += 1
                txt = (w / "left.out").read_text(encoding="utf-8") + "|" + (w / "right.out").read_text(encoding="utf-8")
                (w / "app.out").write_text(txt, encoding="utf-8")

            dg = bs_graph.BuildGraph()
            dg.add_target(bs_graph.Target("base", inputs=("in_base.txt",), outputs=("base.out",), action=act_base))
            dg.add_target(bs_graph.Target("left", deps=("base",), inputs=("in_left.txt",), outputs=("left.out",), action=act_left))
            dg.add_target(bs_graph.Target("right", deps=("base",), inputs=("in_right.txt",), outputs=("right.out",), action=act_right))
            dg.add_target(bs_graph.Target("app", deps=("left", "right"), outputs=("app.out",), action=act_app))

            levels = dg.topo_levels(["app"])
            check(levels == [["base"], ["left", "right"], ["app"]], f"Wrong diamond topo levels: {levels}")

            # 4. --dry-run leaves ZERO artifacts & ZERO cache file
            dry = bs_exec.run_build(dg, work, cache_path, targets=["app"], dry_run=True)
            check(
                dry["dry_run"] is True
                and dry["executed"] == ["base", "left", "right", "app"]
                and dry["skipped"] == []
                and not cache_path.exists()
                and not (work / "app.out").exists()
                and all(v == 0 for v in counts.values()),
                f"dry_run mutated files or executed actions: dry={dry}, counts={counts}",
            )

            # 5. Full build executes each diamond node exactly ONCE
            r1 = bs_exec.run_build(dg, work, cache_path, targets=["app"])
            check(
                r1["executed"] == ["base", "left", "right", "app"]
                and r1["skipped"] == []
                and all(v == 1 for v in counts.values())
                and (work / "app.out").read_text(encoding="utf-8") == "V1+L1|V1+R1",
                f"Initial diamond build wrong: r1={r1}, counts={counts}",
            )

            # 6. Incremental rebuild with no changes skips everything
            r2 = bs_exec.run_build(dg, work, cache_path, targets=["app"])
            check(
                r2["executed"] == [] and r2["skipped"] == ["base", "left", "right", "app"] and all(v == 1 for v in counts.values()),
                f"Incremental no-op build did not skip all: r2={r2}, counts={counts}",
            )

            # 7. Mutating only in_left.txt invalidates left & app, skips base & right
            (work / "in_left.txt").write_text("L2", encoding="utf-8")
            r3 = bs_exec.run_build(dg, work, cache_path, targets=["app"])
            check(
                r3["executed"] == ["left", "app"]
                and r3["skipped"] == ["base", "right"]
                and (work / "app.out").read_text(encoding="utf-8") == "V1+L2|V1+R1",
                f"Selective invalidation wrong: r3={r3}",
            )

            # 8. Deleting an output file forces rebuild of that target
            (work / "right.out").unlink()
            r4 = bs_exec.run_build(dg, work, cache_path, targets=["app"])
            check("right" in r4["executed"], f"Deleted output did not trigger rebuild of 'right': {r4}")

            # 9. Atomic cache update on failure: failing target NOT cached, earlier target preserved, zero stray files
            fail_flag = {"fail": True}

            def act_flaky(w: Path) -> None:
                if fail_flag["fail"]:
                    raise RuntimeError("compile error")
                (w / "flaky.out").write_text("ok", encoding="utf-8")

            fg = bs_graph.BuildGraph()
            fg.add_target(bs_graph.Target("prep", inputs=("in_base.txt",), outputs=("prep.out",), action=lambda w: (w / "prep.out").write_text("p", encoding="utf-8")))
            fg.add_target(bs_graph.Target("flaky", deps=("prep",), outputs=("flaky.out",), action=act_flaky))
            fail_cache = Path(td) / "fail_cache.json"
            failed_caught = False
            try:
                bs_exec.run_build(fg, work, fail_cache)
            except RuntimeError:
                failed_caught = True
            cache_after_fail = json.loads(fail_cache.read_text(encoding="utf-8")) if fail_cache.is_file() else {}
            check(
                failed_caught and "prep" in cache_after_fail and "flaky" not in cache_after_fail,
                f"Cache corrupted on failure: caught={failed_caught}, keys={list(cache_after_fail)}",
            )

            # Retry after fixing failure: prep skipped, flaky runs
            fail_flag["fail"] = False
            r_retry = bs_exec.run_build(fg, work, fail_cache)
            check(r_retry["skipped"] == ["prep"] and r_retry["executed"] == ["flaky"], f"Retry after failure wrong: {r_retry}")

            # 10. CLI execution with --dry-run and real run
            cli_work = Path(td) / "cli_work"
            cli_work.mkdir()
            (cli_work / "src.txt").write_text("hello", encoding="utf-8")
            manifest = {
                "targets": [
                    {
                        "name": "gen",
                        "deps": [],
                        "inputs": ["src.txt"],
                        "outputs": ["out.txt"],
                        "command": [sys.executable, "-c", "from pathlib import Path; Path('out.txt').write_text(Path('src.txt').read_text().upper())"],
                    }
                ]
            }
            man_path = Path(td) / "manifest.json"
            man_path.write_text(json.dumps(manifest), encoding="utf-8")
            cli_cache = Path(td) / "cli_cache.json"

            p_dry = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "--manifest", str(man_path), "--workspace", str(cli_work), "--cache", str(cli_cache), "--dry-run"],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            check(
                p_dry.returncode == 0 and not (cli_work / "out.txt").exists() and not cli_cache.exists(),
                f"CLI --dry-run failed or left artifacts: rc={p_dry.returncode}, err={p_dry.stderr}",
            )

            p_run = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "--manifest", str(man_path), "--workspace", str(cli_work), "--cache", str(cli_cache)],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            check(
                p_run.returncode == 0 and (cli_work / "out.txt").read_text(encoding="utf-8") == "HELLO",
                f"CLI build failed: rc={p_run.returncode}, err={p_run.stderr}",
            )

            # 11. Zero stray files
            stray_td = _find_stray(Path(td))
            stray_ws = _find_stray(ws)
            check(len(stray_td) == 0 and len(stray_ws) == 0, f"Stray files: td={stray_td}, ws={stray_ws}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f or "dry_run" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All mini-buildsys assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
