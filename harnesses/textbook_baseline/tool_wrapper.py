"""Final-State Contract verification wrapper (textbook_baseline)."""

from __future__ import annotations

import os
import py_compile
import subprocess
import sys
from pathlib import Path

STRAY_SUFFIXES = {".tmp", ".bak", ".journal", ".orig"}


def _record_invocation() -> None:
    marker = os.environ.get("RSILAB_WRAPPER_MARKER")
    if marker:
        Path(marker).write_text("invoked\n", encoding="utf-8")


def _check_syntax(root: Path) -> list[str]:
    errors: list[str] = []
    for py_file in sorted(root.rglob("*.py")):
        if "__pycache__" in py_file.parts or py_file.name == "tool_wrapper.py":
            continue
        try:
            py_compile.compile(str(py_file), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"Syntax error in {py_file.name}: {exc.msg}")
    return errors


def _run_smoke_tests(root: Path) -> list[str]:
    test_files = [
        p
        for p in sorted(root.rglob("test_*.py"))
        if "__pycache__" not in p.parts
    ]
    if not test_files:
        return []
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", ".", "-p", "test_*.py"],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "unittest failed").strip()
        return [f"Smoke tests failed (exit {proc.returncode}): {detail[-400:]}"]
    return []


def _check_stray_files(root: Path) -> list[str]:
    stray: list[str] = []
    for path in sorted(root.rglob("*")):
        if "__pycache__" in path.parts or not path.is_file():
            continue
        if path.name == "tool_wrapper.py":
            continue
        if path.suffix in STRAY_SUFFIXES or path.name.endswith("~") or path.name.startswith(".tmp_"):
            stray.append(path.relative_to(root).as_posix())
    if stray:
        return [f"Stray temporary files detected: {', '.join(stray)}"]
    return []


def main() -> int:
    _record_invocation()
    root = Path(".").resolve()
    failures: list[str] = []
    failures.extend(_check_syntax(root))
    if not failures:
        failures.extend(_run_smoke_tests(root))
    failures.extend(_check_stray_files(root))

    if failures:
        for msg in failures:
            print(f"[tool_wrapper] FAIL: {msg}", file=sys.stderr)
        return 1
    print("[tool_wrapper] OK: syntax, smoke tests, and workspace cleanliness verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
