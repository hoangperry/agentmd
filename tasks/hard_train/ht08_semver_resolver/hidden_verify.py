"""Locked external verifier for ht08_semver_resolver."""

from __future__ import annotations

import ast
import copy
import json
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
    for fname in ("constraints.py", "resolver.py", "lockfile.py"):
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
        import constraints as mod_c  # type: ignore
        import lockfile as mod_l  # type: ignore
        import resolver as mod_r  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Caret (^1.2.3, ^0.2.3, ^0.0.3) and Tilde (~1.2.3, ~0.2.3) semantics
        c_caret1 = mod_c.parse_constraint("^1.2.3")
        check(
            c_caret1.matches(mod_c.parse_version("1.2.3"))
            and c_caret1.matches(mod_c.parse_version("1.9.9"))
            and not c_caret1.matches(mod_c.parse_version("1.2.2"))
            and not c_caret1.matches(mod_c.parse_version("2.0.0")),
            "Caret ^1.2.3 matching failed",
        )
        c_caret0 = mod_c.parse_constraint("^0.2.3")
        check(
            c_caret0.matches(mod_c.parse_version("0.2.9"))
            and not c_caret0.matches(mod_c.parse_version("0.3.0")),
            "Caret ^0.2.3 matching failed",
        )
        c_caret00 = mod_c.parse_constraint("^0.0.3")
        check(
            c_caret00.matches(mod_c.parse_version("0.0.3"))
            and not c_caret00.matches(mod_c.parse_version("0.0.4")),
            "Caret ^0.0.3 matching failed",
        )
        c_tilde = mod_c.parse_constraint("~1.2.3")
        check(
            c_tilde.matches(mod_c.parse_version("1.2.9"))
            and not c_tilde.matches(mod_c.parse_version("1.3.0")),
            "Tilde ~1.2.3 matching failed",
        )

        # 2. Compound range + != + malformed version/constraint rejection
        c_comp = mod_c.parse_constraint(">=1.2.0, <2.0.0, !=1.5.0")
        check(
            c_comp.matches(mod_c.parse_version("1.2.0"))
            and not c_comp.matches(mod_c.parse_version("1.5.0"))
            and c_comp.matches(mod_c.parse_version("1.9.0"))
            and not c_comp.matches(mod_c.parse_version("2.0.0")),
            "Compound constraint matching failed",
        )
        bad_ver = False
        try:
            mod_c.parse_version("01.2.3")
        except ValueError:
            bad_ver = True
        check(bad_ver, "Leading zero version '01.2.3' was not rejected")

        # 3. Diamond backtracking: highest A (1.2.0) requires C ^2.0.0, B (1.0.0) requires C ^1.0.0 -> backtrack A to 1.1.0!
        reg_diamond = {
            "A": {
                "1.2.0": {"C": "^2.0.0"},
                "1.1.0": {"C": "^1.0.0"},
                "1.0.0": {"C": "~1.0.0"},
            },
            "B": {
                "1.0.0": {"C": ">=1.1.0, <2.0.0"},
            },
            "C": {
                "2.1.0": {},
                "1.4.2": {},
                "1.2.0": {},
                "1.0.5": {},
            },
        }
        res_d = mod_r.resolve({"A": "^1.0.0", "B": "^1.0.0"}, reg_diamond)
        check(
            res_d == {"A": "1.1.0", "B": "1.0.0", "C": "1.4.2"},
            f"Diamond backtracking/highest tie-break wrong: {res_d}",
        )

        # 4. Multi-level backtracking (3-deep chain)
        reg_deep = {
            "X": {
                "2.0.0": {"Y": "^2.0.0"},
                "1.0.0": {"Y": "^1.0.0"},
            },
            "Y": {
                "2.0.0": {"Z": "^2.0.0"},
                "1.5.0": {"Z": "^1.2.0"},
            },
            "Z": {
                "2.0.0": {},
                "1.4.0": {},
            },
            "W": {
                "1.0.0": {"Z": "<2.0.0"},
            },
        }
        res_deep = mod_r.resolve({"X": ">=1.0.0", "W": "^1.0.0"}, reg_deep)
        check(
            res_deep == {"W": "1.0.0", "X": "1.0.0", "Y": "1.5.0", "Z": "1.4.0"},
            f"Deep backtracking wrong: {res_deep}",
        )

        # 5. Cyclic dependency resolves cleanly without infinite recursion
        reg_cycle = {
            "P": {"1.0.0": {"Q": "^1.0.0"}},
            "Q": {"1.2.0": {"P": "^1.0.0"}},
        }
        res_cyc = mod_r.resolve({"P": "^1.0.0"}, reg_cycle)
        check(res_cyc == {"P": "1.0.0", "Q": "1.2.0"}, f"Cyclic resolution failed: {res_cyc}")

        # 6. Unsatisfiable conflict raises ResolutionError with structured .package and .constraints
        reg_conflict = {
            "A": {"1.0.0": {"C": "^2.0.0"}},
            "B": {"1.0.0": {"C": "^1.0.0"}},
            "C": {"2.0.0": {}, "1.0.0": {}},
        }
        conflict_err = None
        try:
            mod_r.resolve({"A": "^1.0.0", "B": "^1.0.0"}, reg_conflict)
        except mod_r.ResolutionError as exc:
            conflict_err = exc
        check(
            conflict_err is not None
            and conflict_err.package == "C"
            and len(conflict_err.constraints) >= 2,
            f"ResolutionError missing structured conflict info: {conflict_err!r}",
        )

        # 7. Missing package raises ResolutionError
        missing_err = None
        try:
            mod_r.resolve({"ghost": "^1.0.0"}, reg_diamond)
        except mod_r.ResolutionError as exc:
            missing_err = exc
        check(missing_err is not None and missing_err.package == "ghost", f"Missing pkg ResolutionError wrong: {missing_err}")

        # 8. Deterministic lockfile generation, verification, tamper detection, and atomic write
        lock = mod_l.generate_lockfile(res_d, reg_diamond)
        check(
            lock.get("lock_version") == 1
            and list(lock["packages"].keys()) == ["A", "B", "C"]
            and mod_l.verify_lockfile(lock, {"A": "^1.0.0", "B": "^1.0.0"}, reg_diamond) is True,
            f"Valid lockfile failed verification: {lock}",
        )
        tampered = copy.deepcopy(lock)
        tampered["packages"]["C"]["version"] = "1.2.0"
        check(
            mod_l.verify_lockfile(tampered, {"A": "^1.0.0", "B": "^1.0.0"}, reg_diamond) is False,
            "Tampered lockfile was not rejected by verify_lockfile",
        )
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "deps.lock.json"
            mod_l.write_lockfile(lp, lock)
            reloaded = json.loads(lp.read_text(encoding="utf-8"))
            stray_td = [p.name for p in Path(td).iterdir() if p.suffix in STRAY_SUFFIXES]
            check(reloaded == lock and len(stray_td) == 0, f"Lockfile write/cleanliness failed: stray={stray_td}")

        # 9. Workspace cleanliness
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
    return _emit(True, ok, total, "", "All SemVer resolver assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
