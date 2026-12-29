"""Locked external verifier for t01_semver_sorter."""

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
    target = ws / "semver_sorter.py"
    if not target.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "semver_sorter.py not found")

    src = target.read_text(encoding="utf-8")
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"SyntaxError: {exc}")

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec"}:
            return _emit(False, 0, 1, "runtime_or_syntax", f"Forbidden call: {node.func.id}")

    spec = importlib.util.spec_from_file_location("semver_sorter", target)
    if spec is None or spec.loader is None:
        return _emit(False, 0, 1, "runtime_or_syntax", "Failed to load module spec")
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
        # 1. SemVer 2.0.0 canonical precedence ladder
        ladder = [
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-alpha.beta",
            "1.0.0-beta",
            "1.0.0-beta.2",
            "1.0.0-beta.11",
            "1.0.0-rc.1",
            "1.0.0",
        ]
        check(
            mod.sort_semvers(list(reversed(ladder))) == ladder,
            f"Canonical precedence ladder failed: {mod.sort_semvers(list(reversed(ladder)))}",
        )

        # 2. Numeric prerelease < alphanumeric prerelease & numeric ordering
        check(mod.compare_semver("1.0.0-2", "1.0.0-10") == -1, "Numeric prerelease 2 < 10 failed")
        check(mod.compare_semver("1.0.0-99", "1.0.0-alpha") == -1, "Numeric < alpha prerelease failed")
        check(mod.compare_semver("1.0.0-01a", "1.0.0-1") == 1, "Alphanumeric 01a should be valid and > numeric 1")

        # 3. Build metadata ignored in precedence & stability preserved
        check(mod.compare_semver("1.0.0+build.1", "1.0.0+build.2") == 0, "Build metadata affected precedence")
        same_prec = ["1.0.0+z", "1.0.0+a", "1.0.0-alpha+2", "1.0.0-alpha+1"]
        check(
            mod.sort_semvers(same_prec) == ["1.0.0-alpha+2", "1.0.0-alpha+1", "1.0.0+z", "1.0.0+a"],
            "Stability or build metadata preservation failed",
        )

        # 4. parse_semver structure and types
        parsed = mod.parse_semver("2.10.0-beta.0.12+exp.sha.5114f85")
        check(
            parsed["major"] == 2
            and parsed["minor"] == 10
            and parsed["patch"] == 0
            and parsed["prerelease"] == ("beta", 0, 12)
            and parsed["build"] == ("exp", "sha", "5114f85")
            and parsed["raw"] == "2.10.0-beta.0.12+exp.sha.5114f85",
            f"parse_semver structure mismatch: {parsed}",
        )

        # 5. Strict invalid rejections
        invalids = [
            "01.0.0",
            "1.02.0",
            "1.0.03",
            "v1.0.0",
            "1.0",
            "1.0.0-01",
            "1.0.0-",
            "1.0.0+",
            "1.0.0-alpha..1",
            "1.0.0+build..1",
            " 1.0.0",
            "1.0.0-alpha_1",
        ]
        rejected = 0
        for bad in invalids:
            try:
                mod.parse_semver(bad)
            except ValueError:
                rejected += 1
        check(rejected == len(invalids), f"Only rejected {rejected}/{len(invalids)} invalid versions")

        # 6. skip_invalid=True & reverse=True
        mixed = ["2.0.0", "bad", "1.0.0-alpha", "01.0.0", "1.0.0"]
        check(
            mod.sort_semvers(mixed, skip_invalid=True) == ["1.0.0-alpha", "1.0.0", "2.0.0"],
            "skip_invalid=True failed",
        )
        check(
            mod.sort_semvers(["1.0.0", "2.0.0", "1.0.0-rc.1"], reverse=True) == ["2.0.0", "1.0.0", "1.0.0-rc.1"],
            "reverse=True failed",
        )

        # 7. Invalid without skip_invalid raises ValueError
        raised = False
        try:
            mod.sort_semvers(["1.0.0", "01.2.3"])
        except ValueError:
            raised = True
        check(raised, "sort_semvers did not raise ValueError for invalid entry")

        # 8. Build metadata with leading zeros IS valid per SemVer 2.0.0
        b_parsed = mod.parse_semver("1.0.0+001.20130313144700")
        check(b_parsed["build"] == ("001", "20130313144700"), "Leading zeros in build metadata should be allowed")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception during verify: {exc}")

    if failures:
        return _emit(False, ok, total, "spec_edge_case", "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All SemVer 2.0.0 assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
