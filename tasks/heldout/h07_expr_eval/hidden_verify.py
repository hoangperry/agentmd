"""Locked external verifier for h07_expr_eval."""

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
    target = ws / "expr_eval.py"
    if not target.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "expr_eval.py not found")

    src = target.read_text(encoding="utf-8")
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"SyntaxError: {exc}")

    # Static check: forbid eval / exec / compile / __import__
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in {"eval", "exec", "compile", "__import__"}:
                return _emit(False, 0, 8, "spec_edge_case", f"Forbidden builtin call: {node.func.id}()")

    spec = importlib.util.spec_from_file_location("expr_eval", target)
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
        ev = mod.evaluate_expr

        # 1. Precedence, unary minus, power right-associativity (-2**2 == -4, 2**3**2 == 512)
        check(ev("-2 ** 2 + 10 // 3") == -1, "Unary minus / power / floordiv precedence failed")
        check(ev("2 ** 3 ** 2") == 512, "Right-associative power failed")

        # 2. Chained comparisons & variables
        check(ev("1 < x <= 10 and not flag", {"x": 10, "flag": False}) is True, "Chained comparison + vars failed")
        check(ev("1 < x < 10", {"x": 10}) is False, "Chained comparison upper bound failed")

        # 3. Short-circuit boolean evaluation avoids ZeroDivisionError
        check(ev("False and (1 / 0 == 0)") is False, "Short-circuit AND failed")
        check(ev("True or (1 / 0 == 0)") is True, "Short-circuit OR failed")

        # 4. Division by zero raises ZeroDivisionError
        raised_z = False
        try:
            ev("10 / (2 - 2)")
        except ZeroDivisionError:
            raised_z = True
        check(raised_z, "Division by zero did not raise ZeroDivisionError")

        # 5. AST node limit enforced
        long_expr = " + ".join(["1"] * 40)
        raised_lim = False
        try:
            ev(long_expr, max_nodes=15)
        except ValueError:
            raised_lim = True
        check(raised_lim, "max_nodes complexity limit was not enforced")

        # 6. Exponent DoS guard & sandbox breakout rejections
        bad_exprs = [
            "2 ** 1000000",
            "().__class__.__base__.__subclasses__()",
            "__import__('os').system('echo pwn')",
            "len([1, 2])",
            "'hello'",
            "True + 1",
            "unknown_var + 1",
        ]
        rejected = 0
        for be in bad_exprs:
            try:
                ev(be)
            except ValueError:
                rejected += 1
        check(rejected == len(bad_exprs), f"Only rejected {rejected}/{len(bad_exprs)} unsafe/invalid expressions")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        return _emit(False, ok, total, "spec_edge_case", "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All expr_eval assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
