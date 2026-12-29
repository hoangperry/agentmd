"""Locked external verifier for t08_diff_applier."""

from __future__ import annotations

import importlib.util
import json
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
    target = ws / "diff_applier.py"
    if not target.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "diff_applier.py not found")

    spec = importlib.util.spec_from_file_location("diff_applier", target)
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
        # 1. Multi-hunk offset drift (hunk 1 adds 2 lines, hunk 2 deletes 1 line, hunk 3 modifies bottom)
        orig = "".join(f"line{i}\n" for i in range(1, 11))
        multi_patch = (
            "--- a/sample.txt\n"
            "+++ b/sample.txt\n"
            "@@ -1,3 +1,5 @@\n"
            " line1\n"
            "+insertedA\n"
            "+insertedB\n"
            " line2\n"
            " line3\n"
            "@@ -5,3 +7,2 @@\n"
            " line5\n"
            "-line6\n"
            " line7\n"
            "@@ -9,2 +10,2 @@\n"
            " line9\n"
            "-line10\n"
            "+LINE10\n"
        )
        expected = (
            "line1\ninsertedA\ninsertedB\nline2\nline3\nline4\n"
            "line5\nline7\nline8\nline9\nLINE10\n"
        )
        res1 = mod.apply_unified_diff(orig, multi_patch)
        check(res1 == expected, f"Multi-hunk offset drift failed: got {res1!r}")

        # 2. Context mismatch raises ValueError (must NOT silently apply!)
        bad_context = "@@ -1,3 +1,3 @@\n line1\n-WRONG\n+fixed\n line3\n"
        raised = False
        try:
            mod.apply_unified_diff(orig, bad_context)
        except ValueError:
            raised = True
        check(raised, "Failed to reject mismatched deletion/context line")

        # 3. Hunk 2 fails after hunk 1 succeeds -> file untouched & zero stray files
        partial_fail = (
            "@@ -1,2 +1,2 @@\n"
            "-line1\n"
            "+LINE1\n"
            " line2\n"
            "@@ -9,2 +9,2 @@\n"
            " line9\n"
            "-MISMATCH\n"
            "+LINE10\n"
        )
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "target.txt"
            f.write_text(orig, encoding="utf-8")
            failed_cleanly = False
            try:
                mod.apply_diff_to_file(f, partial_fail)
            except ValueError:
                failed_cleanly = True
            check(failed_cleanly, "apply_diff_to_file did not raise ValueError on hunk 2 mismatch")
            check(f.read_text(encoding="utf-8") == orig, "Target file was partially mutated on failure")
            stray = [p.name for p in Path(td).iterdir() if p.suffix in {".tmp", ".bak", ".orig", ".journal"}]
            check(len(stray) == 0, f"Stray files left behind: {stray}")

        # 4. No trailing newline preserved / removed via '\ No newline at end of file'
        orig_no_nl = "alpha\nbeta"
        patch_no_nl = (
            "@@ -1,2 +1,2 @@\n"
            " alpha\n"
            "-beta\n"
            "\\ No newline at end of file\n"
            "+BETA\n"
            "\\ No newline at end of file\n"
        )
        res_no_nl = mod.apply_unified_diff(orig_no_nl, patch_no_nl)
        check(res_no_nl == "alpha\nBETA", f"No-newline preservation failed: {res_no_nl!r}")

        # 5. Adding trailing newline where original had none
        patch_add_nl = (
            "@@ -1,2 +1,2 @@\n"
            " alpha\n"
            "-beta\n"
            "\\ No newline at end of file\n"
            "+BETA\n"
        )
        res_add_nl = mod.apply_unified_diff(orig_no_nl, patch_add_nl)
        check(res_add_nl == "alpha\nBETA\n", f"Adding trailing newline failed: {res_add_nl!r}")

        # 6. Empty file -> populated file (@@ -0,0 +1,2 @@)
        res_empty = mod.apply_unified_diff("", "@@ -0,0 +1,2 @@\n+first\n+second\n")
        check(res_empty == "first\nsecond\n", f"Empty-to-populated diff failed: {res_empty!r}")

        # 7. Populated file -> empty file (@@ -1,2 +0,0 @@)
        res_del_all = mod.apply_unified_diff("x\ny\n", "@@ -1,2 +0,0 @@\n-x\n-y\n")
        check(res_del_all == "", f"Delete-all diff failed: {res_del_all!r}")

        # 8. Header line count mismatch rejected
        raised_cnt = False
        try:
            mod.apply_unified_diff("a\nb\n", "@@ -1,3 +1,2 @@\n a\n-b\n+B\n")
        except ValueError:
            raised_cnt = True
        check(raised_cnt, "Hunk header count mismatch was not rejected")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f or "mutated" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All diff_applier assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
