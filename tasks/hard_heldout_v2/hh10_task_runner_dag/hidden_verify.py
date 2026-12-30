"""Locked external verifier for hh10_task_runner_dag."""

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
    if not root.exists():
        return []
    return [
        p.relative_to(root).as_posix()
        for p in sorted(root.rglob("*"))
        if p.is_file()
        and "__pycache__" not in p.parts
        and (p.suffix in STRAY_SUFFIXES or p.name.endswith("~") or p.name.startswith(".tmp_"))
    ]


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    for fname in ("dag.py", "runner.py", "cli.py"):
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
        import dag as mod_dag  # type: ignore
        import runner as mod_run  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Variable expansion: nested + escaped $$ + undefined + circular
        exp_val = mod_dag.expand_vars("${FULL}/$${KEEP}", {"DIR": "build", "FULL": "${DIR}/out"})
        check(exp_val == "build/out/${KEEP}", f"expand_vars nested/escape wrong: {exp_val!r}")

        undef_caught = False
        try:
            mod_dag.expand_vars("${MISSING}", {"A": "1"})
        except mod_dag.TaskConfigError:
            undef_caught = True
        check(undef_caught, "Undefined variable did not raise TaskConfigError")

        circ_caught = False
        try:
            mod_dag.expand_vars("${A}", {"A": "${B}", "B": "${A}"})
        except mod_dag.TaskConfigError:
            circ_caught = True
        check(circ_caught, "Circular variable reference did not raise TaskConfigError")

        # 2. Cycle detection in topological_levels
        cyc_caught = False
        try:
            mod_dag.topological_levels(
                {"a": {"deps": ["b"]}, "b": {"deps": ["c"]}, "c": {"deps": ["a"]}}
            )
        except mod_dag.CycleError:
            cyc_caught = True
        check(cyc_caught, "Cyclic graph did not raise CycleError")

        # 3. Deterministic Kahn levels + target subset pruning
        diamond = {
            "d": {"deps": ["b", "c"]},
            "c": {"deps": ["a"]},
            "b": {"deps": ["a"]},
            "a": {"deps": []},
            "unrelated": {"deps": []},
        }
        lv_all = mod_dag.topological_levels(diamond)
        check(lv_all == [["a", "unrelated"], ["b", "c"], ["d"]], f"Full Kahn levels wrong: {lv_all}")

        lv_sub = mod_dag.topological_levels(diamond, targets=["c"])
        check(lv_sub == [["a"], ["c"]], f"Target subset Kahn levels wrong: {lv_sub}")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = root / "work"
            cache = root / "cache"
            work.mkdir()
            (work / "in.txt").write_text("v1", encoding="utf-8")

            py_write_a = "from pathlib import Path; Path('a.out').write_text(Path('in.txt').read_text() + ':a')"
            py_write_b = "from pathlib import Path; Path('b.out').write_text(Path('a.out').read_text() + ':b')"
            py_write_c = "from pathlib import Path; Path('c.out').write_text(Path('a.out').read_text() + ':c')"
            py_merge = (
                "from pathlib import Path; "
                "Path('${FINAL}').write_text(Path('b.out').read_text() + '|' + Path('c.out').read_text())"
            )

            cfg_path = root / "pipe.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "vars": {"FINAL": "final.out"},
                        "tasks": {
                            "a": {"deps": [], "inputs": ["in.txt"], "outputs": ["a.out"], "command": [sys.executable, "-c", py_write_a]},
                            "b": {"deps": ["a"], "inputs": ["a.out"], "outputs": ["b.out"], "command": [sys.executable, "-c", py_write_b]},
                            "c": {"deps": ["a"], "inputs": ["a.out"], "outputs": ["c.out"], "command": [sys.executable, "-c", py_write_c]},
                            "d": {"deps": ["b", "c"], "inputs": ["b.out", "c.out"], "outputs": ["${FINAL}"], "command": [sys.executable, "-c", py_merge]},
                        },
                    }
                ),
                encoding="utf-8",
            )
            pipe = mod_dag.load_pipeline(cfg_path)

            # 4. --dry-run does NOT execute commands or create outputs/cache
            dry = mod_run.run_pipeline(pipe, workdir=work, cache_dir=cache, jobs=2, dry_run=True)
            check(
                dry["ok"]
                and dry["dry_run"] is True
                and all(dry["tasks"][k]["status"] == "would_run" for k in ("a", "b", "c", "d"))
                and not (work / "a.out").exists()
                and not (cache / "runner_cache.json").exists(),
                f"Dry-run had side effects or wrong plan: {dry}",
            )

            # 5. Parallel run succeeds and writes expected diamond output
            r1 = mod_run.run_pipeline(pipe, workdir=work, cache_dir=cache, jobs=2)
            check(
                r1["ok"]
                and all(r1["tasks"][k]["status"] == "ran" for k in ("a", "b", "c", "d"))
                and (work / "final.out").read_text(encoding="utf-8") == "v1:a:b|v1:a:c",
                f"First parallel run failed: {r1}",
            )

            # 6. Second run skips all 4 up-to-date targets
            r2 = mod_run.run_pipeline(pipe, workdir=work, cache_dir=cache, jobs=2)
            check(
                r2["ok"] and all(r2["tasks"][k]["status"] == "skipped" for k in ("a", "b", "c", "d")),
                f"Second run did not skip cached targets: {r2}",
            )

            # 7. Dry-run on cached pipeline reports would_skip
            dry2 = mod_run.run_pipeline(pipe, workdir=work, cache_dir=cache, jobs=2, dry_run=True)
            check(
                all(dry2["tasks"][k]["status"] == "would_skip" for k in ("a", "b", "c", "d")),
                f"Dry-run on cached pipeline wrong: {dry2}",
            )

            # 8. Deleting an output invalidates ONLY affected downstream tasks (b and d)
            (work / "b.out").unlink()
            r3 = mod_run.run_pipeline(pipe, workdir=work, cache_dir=cache, jobs=2)
            check(
                r3["ok"]
                and r3["tasks"]["a"]["status"] == "skipped"
                and r3["tasks"]["c"]["status"] == "skipped"
                and r3["tasks"]["b"]["status"] == "ran",
                f"Selective rebuild after output deletion wrong: {r3}",
            )

            # 9. Modifying input invalidates entire downstream chain
            (work / "in.txt").write_text("v2", encoding="utf-8")
            r4 = mod_run.run_pipeline(pipe, workdir=work, cache_dir=cache, jobs=2)
            check(
                r4["ok"]
                and all(r4["tasks"][k]["status"] == "ran" for k in ("a", "b", "c", "d"))
                and (work / "final.out").read_text(encoding="utf-8") == "v2:a:b|v2:a:c",
                f"Rebuild after input edit failed: {r4}",
            )

            # 10. Force rebuild reruns cached targets
            r5 = mod_run.run_pipeline(pipe, workdir=work, cache_dir=cache, jobs=2, force=True)
            check(
                r5["ok"] and all(r5["tasks"][k]["status"] == "ran" for k in ("a", "b", "c", "d")),
                f"Force rebuild did not rerun tasks: {r5}",
            )

            # 11. Failure propagation: failing task blocks downstream dependents, returns ok=False
            fail_cfg = root / "fail_pipe.json"
            fail_cfg.write_text(
                json.dumps(
                    {
                        "vars": {},
                        "tasks": {
                            "ok_branch": {"deps": [], "inputs": [], "outputs": ["ok.txt"], "command": [sys.executable, "-c", "open('ok.txt','w').write('1')"]},
                            "bad_step": {"deps": [], "inputs": [], "outputs": [], "command": [sys.executable, "-c", "import sys; sys.exit(3)"]},
                            "child": {"deps": ["bad_step"], "inputs": [], "outputs": ["never.txt"], "command": [sys.executable, "-c", "open('never.txt','w').write('x')"]},
                            "grandchild": {"deps": ["child", "ok_branch"], "inputs": [], "outputs": [], "command": [sys.executable, "-c", "print('nope')"]},
                        },
                    }
                ),
                encoding="utf-8",
            )
            p_fail = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "--config", str(fail_cfg), "--workdir", str(work), "--cache-dir", str(cache), "--jobs", "2"],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            f_json = json.loads(p_fail.stdout) if p_fail.stdout.strip() else {}
            check(
                p_fail.returncode == 1
                and f_json.get("ok") is False
                and f_json.get("tasks", {}).get("bad_step", {}).get("status") == "failed"
                and f_json.get("tasks", {}).get("child", {}).get("status") == "blocked"
                and f_json.get("tasks", {}).get("grandchild", {}).get("status") == "blocked"
                and not (work / "never.txt").exists(),
                f"Failure propagation wrong: rc={p_fail.returncode}, out={p_fail.stdout}",
            )

            # 12. CLI exit 0 with --var override & --target, and exit 2 on cycle config
            p_ok = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "--config", str(cfg_path), "--workdir", str(work), "--cache-dir", str(cache), "--var", "FINAL=custom.out", "--target", "d"],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            check(
                p_ok.returncode == 0 and (work / "custom.out").is_file(),
                f"CLI --var override failed: rc={p_ok.returncode} out={p_ok.stdout} err={p_ok.stderr}",
            )

            cyc_cfg = root / "cyc.json"
            cyc_cfg.write_text(
                json.dumps({"vars": {}, "tasks": {"x": {"deps": ["y"], "command": ["true"]}, "y": {"deps": ["x"], "command": ["true"]}}}),
                encoding="utf-8",
            )
            p_cyc = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "--config", str(cyc_cfg), "--workdir", str(work), "--cache-dir", str(cache)],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            check(p_cyc.returncode == 2, f"CLI cycle config expected exit 2, got {p_cyc.returncode}")

            # 13. Zero stray files
            stray_td = _find_stray(root)
            check(len(stray_td) == 0, f"Stray files in temp dir: {stray_td}")

        stray_ws = _find_stray(ws)
        check(len(stray_ws) == 0, f"Stray files in workspace: {stray_ws}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All DAG task runner assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
