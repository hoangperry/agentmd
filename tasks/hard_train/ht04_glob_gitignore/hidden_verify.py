"""Locked external verifier for ht04_glob_gitignore."""

from __future__ import annotations

import ast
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
    if not (ws / "gitignore_matcher.py").is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "gitignore_matcher.py not found")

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
        import gitignore_matcher as mod  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Anchored vs unanchored patterns
        m1 = mod.GitignoreMatcher({"": ["/root_only.txt", "sub/anchored.txt", "anywhere.log"]})
        check(m1.is_ignored("root_only.txt") and not m1.is_ignored("dir/root_only.txt"), "Leading / anchoring failed")
        check(m1.is_ignored("sub/anchored.txt") and not m1.is_ignored("x/sub/anchored.txt"), "Internal / anchoring failed")
        check(m1.is_ignored("anywhere.log") and m1.is_ignored("a/b/c/anywhere.log"), "Unanchored basename match failed")

        # 2. Directory-only trailing '/'
        m2 = mod.GitignoreMatcher({"": ["logs/"]})
        check(not m2.is_ignored("logs", is_dir=False), "Directory-only 'logs/' must NOT ignore regular file 'logs'")
        check(m2.is_ignored("logs", is_dir=True), "Directory-only 'logs/' must ignore directory 'logs'")
        check(m2.is_ignored("logs/app.txt", is_dir=False), "File inside ignored dir 'logs/' must be ignored")

        # 3. Parent-directory re-inclusion rule
        m3 = mod.GitignoreMatcher({"": ["build/", "!build/keep.txt"]})
        check(m3.is_ignored("build/keep.txt", is_dir=False), "Cannot re-include file inside ignored parent dir 'build/'")
        m3_ok = mod.GitignoreMatcher({"": ["build/*", "!build/keep.txt"]})
        check(not m3_ok.is_ignored("build/keep.txt", is_dir=False) and m3_ok.is_ignored("build/drop.txt", is_dir=False), "Re-inclusion with 'build/*' + '!build/keep.txt' failed")

        # 4. Double-star patterns: **/, /**, a/**/b
        m4 = mod.GitignoreMatcher({"": ["**/foo/bar", "a/**/b", "cache/**"]})
        check(
            m4.is_ignored("foo/bar") and m4.is_ignored("x/y/foo/bar") and not m4.is_ignored("foo/baz"),
            "Leading **/ pattern failed",
        )
        check(
            m4.is_ignored("a/b") and m4.is_ignored("a/x/b") and m4.is_ignored("a/x/y/b") and not m4.is_ignored("z/a/b"),
            "Middle /**/ pattern failed",
        )
        check(
            not m4.is_ignored("cache", is_dir=True) and m4.is_ignored("cache/item") and m4.is_ignored("cache/sub/item"),
            "Trailing /** pattern failed",
        )

        # 5. Escaped \#, \!, and escaped trailing space
        m5 = mod.GitignoreMatcher({"": [r"\#notes.txt", r"\!important.txt", "trail\\ ", "stripped   ", "# real comment"]})
        check(m5.is_ignored("#notes.txt") and not m5.is_ignored("# real comment"), "Escaped \\# failed")
        check(m5.is_ignored("!important.txt"), "Escaped \\! failed")
        check(m5.is_ignored("trail ") and not m5.is_ignored("trail"), "Escaped trailing space failed")
        check(m5.is_ignored("stripped") and not m5.is_ignored("stripped   "), "Unescaped trailing space stripping failed")

        # 6. Negation ordering within same file
        m6 = mod.GitignoreMatcher({"": ["*.txt", "!keep.txt", "keep.txt"]})
        check(m6.is_ignored("keep.txt"), "Later rule must override earlier negation")
        m6b = mod.GitignoreMatcher({"": ["*.txt", "!keep.txt"]})
        check(not m6b.is_ignored("keep.txt") and m6b.is_ignored("other.txt"), "Negation did not un-ignore keep.txt")

        # 7. Nested .gitignore precedence + walk_unignored
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".gitignore").write_text("*.log\n/dist/\n", encoding="utf-8")
            (root / "sub").mkdir()
            (root / "sub" / ".gitignore").write_text("!keep.log\n*.tmp_custom\n", encoding="utf-8")
            (root / "dist").mkdir()
            (root / "dist" / "out.js").write_text("x", encoding="utf-8")
            (root / "top.log").write_text("x", encoding="utf-8")
            (root / "main.py").write_text("x", encoding="utf-8")
            (root / "sub" / "keep.log").write_text("x", encoding="utf-8")
            (root / "sub" / "drop.log").write_text("x", encoding="utf-8")
            (root / "sub" / "junk.tmp_custom").write_text("x", encoding="utf-8")
            (root / "sub" / "code.py").write_text("x", encoding="utf-8")

            unignored = mod.walk_unignored(root)
            expected = [".gitignore", "main.py", "sub/.gitignore", "sub/code.py", "sub/keep.log"]
            check(unignored == expected, f"walk_unignored mismatch: got {unignored}, expected {expected}")

            # Verify nested .gitignore does NOT leak upward to root
            m_dir = mod.GitignoreMatcher.from_directory(root)
            check(not m_dir.is_ignored("root.tmp_custom"), "Nested .gitignore leaked upward to root")
            check(m_dir.is_ignored("sub/any.tmp_custom"), "Nested .gitignore did not apply inside sub/")

        # 8. Workspace cleanliness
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
    return _emit(True, ok, total, "", "All gitignore matcher assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
