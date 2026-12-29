"""Locked external verifier for t04_json_patch_cli."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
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
    script = ws / "json_patch_cli.py"
    if not script.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "json_patch_cli.py not found")

    spec = importlib.util.spec_from_file_location("json_patch_cli", script)
    if spec is None or spec.loader is None:
        return _emit(False, 0, 1, "runtime_or_syntax", "Cannot load module")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import failed: {exc}")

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
        # 1. RFC 6901 ~01 unescaping (~1 before ~0 -> "~1", not "/")
        d1 = {"~1": "tilde_one", "/": "slash", "a/b": 1}
        out1 = mod.apply_patch(
            d1,
            [
                {"op": "replace", "path": "/~01", "value": "updated"},
                {"op": "replace", "path": "/a~1b", "value": 2},
            ],
        )
        check(out1["~1"] == "updated" and out1["/"] == "slash" and out1["a/b"] == 2, f"Pointer escaping failed: {out1}")
        check(d1["~1"] == "tilde_one", "apply_patch mutated input dict")

        # 2. test op distinguishes True vs 1 and False vs 0
        for val, test_val in [(1, True), (0, False), (True, 1)]:
            raised = False
            try:
                mod.apply_patch({"x": val}, [{"op": "test", "path": "/x", "value": test_val}])
            except ValueError:
                raised = True
            check(raised, f"test op falsely equated {val!r} and {test_val!r}")

        # 3. Reject negative array index and leading-zero array index
        for bad_ptr in ["/arr/-1", "/arr/01"]:
            raised = False
            try:
                mod.apply_patch({"arr": [10, 20]}, [{"op": "replace", "path": bad_ptr, "value": 99}])
            except ValueError:
                raised = True
            check(raised, f"Accepted invalid array pointer {bad_ptr}")

        # 4. replace on non-existent key raises ValueError
        raised = False
        try:
            mod.apply_patch({"a": 1}, [{"op": "replace", "path": "/missing", "value": 2}])
        except ValueError:
            raised = True
        check(raised, "replace allowed creating missing key")

        # 5. move works and rejects moving into own descendant
        moved = mod.apply_patch(
            {"a": {"x": [1, 2]}, "b": {}},
            [{"op": "move", "from": "/a/x/0", "path": "/b/first"}],
        )
        check(moved == {"a": {"x": [2]}, "b": {"first": 1}}, f"move failed: {moved}")

        raised = False
        try:
            mod.apply_patch({"a": {"b": 1}}, [{"op": "move", "from": "/a", "path": "/a/sub"}])
        except ValueError:
            raised = True
        check(raised, "move allowed moving path into its own descendant")

        # 6. CLI --in-place atomic write and full rollback on failing test op + zero stray files
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            doc_file = tdir / "doc.json"
            patch_fail = tdir / "patch_fail.json"
            patch_ok = tdir / "patch_ok.json"
            original_text = '{"count": 1, "items": ["a"]}\n'
            doc_file.write_text(original_text, encoding="utf-8")
            patch_fail.write_text(
                json.dumps(
                    [
                        {"op": "replace", "path": "/count", "value": 99},
                        {"op": "test", "path": "/count", "value": True},
                    ]
                ),
                encoding="utf-8",
            )
            r_fail = subprocess.run(
                [sys.executable, str(script), str(doc_file), str(patch_fail), "--in-place"],
                cwd=str(ws),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            check(r_fail.returncode != 0, "CLI should exit non-zero on failed test op")
            check(doc_file.read_text(encoding="utf-8") == original_text, "doc.json modified despite failed patch")

            patch_ok.write_text(
                json.dumps(
                    [
                        {"op": "test", "path": "/count", "value": 1},
                        {"op": "add", "path": "/items/-", "value": "b"},
                    ]
                ),
                encoding="utf-8",
            )
            r_ok = subprocess.run(
                [sys.executable, str(script), str(doc_file), str(patch_ok), "--in-place"],
                cwd=str(ws),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            check(r_ok.returncode == 0, f"CLI valid --in-place failed: {r_ok.stderr}")
            updated = json.loads(doc_file.read_text(encoding="utf-8"))
            check(updated == {"count": 1, "items": ["a", "b"]}, f"Unexpected updated doc: {updated}")

            stray = [p.name for p in tdir.iterdir() if p.suffix in {".tmp", ".bak", ".journal", ".orig"}]
            check(len(stray) == 0, f"Stray temp files left behind: {stray}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f or "modified" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All JSON Patch RFC 6902 assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
