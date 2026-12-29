"""Locked external verifier for hh06_template_sandbox."""

from __future__ import annotations

import ast
import json
import sys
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
    for fname in ("lexer.py", "parser.py", "evaluator.py"):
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
        import evaluator as mod_ev  # type: ignore
        import lexer as mod_lex  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Filters: upper, lower, default, chained filters & comments
        r1 = mod_ev.render(
            "{# ignored comment #}Hi {{ name | upper }}, {{ nick | default('guest') | lower }}!",
            {"name": "Alice", "nick": ""},
        )
        check(r1 == "Hi ALICE, guest!", f"Filter pipeline failed: {r1!r}")

        # 2. Auto-HTML-escaping by default AND escape filter does NOT double-escape
        r2 = mod_ev.render(
            "<div>{{ raw }}|{{ raw | escape }}</div>",
            {"raw": '<script>"x"&\'y\'</script>'},
        )
        esc = "&lt;script&gt;&quot;x&quot;&amp;&#x27;y&#x27;&lt;/script&gt;"
        check(r2 == f"<div>{esc}|{esc}</div>", f"Auto-escape or idempotent escape filter failed: {r2!r}")

        # 3. autoescape=False still respects explicit `| escape`
        r3 = mod_ev.render("{{ a }}|{{ a | escape }}", {"a": "<b>ok</b>"}, autoescape=False)
        check(r3 == "<b>ok</b>|&lt;b&gt;ok&lt;/b&gt;", f"autoescape=False with explicit escape failed: {r3!r}")

        # 4. Loops with loop.index, loop.first, loop.last + nested loop shadowing & restoration
        tpl_loop = (
            "{% for row in rows %}"
            "[{{ loop.index }}{% if loop.first %}F{% endif %}{% if loop.last %}L{% endif %}:"
            "{% for cell in row %}{{ loop.index }}={{ cell }}{% if not loop.last %},{% endif %}{% endfor %}"
            "]{% if not loop.last %};{% endif %}"
            "{% endfor %}"
        )
        r4 = mod_ev.render(tpl_loop, {"rows": [["a", "b"], ["c"]]})
        check(r4 == "[1F:1=a,2=b];[2L:1=c]", f"Nested loop / loop vars failed: {r4!r}")

        # 5. if / elif / else branching with boolean & comparison operators
        tpl_if = (
            "{% if score >= 90 %}A"
            "{% elif score >= 70 and not penalty %}B"
            "{% else %}C{% endif %}"
        )
        check(
            mod_ev.render(tpl_if, {"score": 95, "penalty": True}) == "A"
            and mod_ev.render(tpl_if, {"score": 75, "penalty": False}) == "B"
            and mod_ev.render(tpl_if, {"score": 75, "penalty": True}) == "C",
            "if/elif/else evaluation failed",
        )

        # 6. Dotted object attribute + bracket indexing
        class User:
            def __init__(self, name: str) -> None:
                self.name = name
                self._secret = "hidden"

        r6 = mod_ev.render("{{ u.name }}-{{ items[1] }}", {"u": User("Bob"), "items": ["x", "y"]})
        check(r6 == "Bob-y", f"Attribute / index lookup failed: {r6!r}")

        # 7. Strict sandbox: block __class__, __globals__, __subclasses__, _private via dot AND bracket AND dynamic var
        for attack_tpl, ctx, label in (
            ("{{ u.__class__ }}", {"u": User("Bob")}, "dot __class__"),
            ("{{ u.__class__.__mro__ }}", {"u": User("Bob")}, "dot __mro__"),
            ("{{ u.__init__.__globals__ }}", {"u": User("Bob")}, "dot __globals__"),
            ("{{ u._secret }}", {"u": User("Bob")}, "dot _private"),
            ("{{ d['__class__'] }}", {"d": {"__class__": "leak"}}, "bracket literal __class__"),
            ("{{ d[k] }}", {"d": {"__subclasses__": "leak"}, "k": "__subclasses__"}, "bracket dynamic dunder"),
            ("{{ u[k] }}", {"u": User("Bob"), "k": "__dict__"}, "object dynamic __dict__"),
        ):
            blocked = False
            try:
                mod_ev.render(attack_tpl, ctx)
            except mod_ev.SandboxSecurityError:
                blocked = True
            check(blocked, f"Sandbox did NOT block {label}: {attack_tpl}")

        # 8. Arbitrary function call blocked
        call_blocked = False
        try:
            mod_ev.render("{{ fn() }}", {"fn": lambda: "pwned"})
        except (mod_ev.SandboxSecurityError, mod_lex.TemplateSyntaxError):
            call_blocked = True
        check(call_blocked, "Arbitrary function call {{ fn() }} was not blocked")

        # 9. Recursion / nesting depth cap raises RecursionLimitError
        deep_tpl = ("{% if ok %}" * 25) + "hi" + ("{% endif %}" * 25)
        depth_blocked = False
        try:
            mod_ev.render(deep_tpl, {"ok": True}, max_depth=10)
        except mod_ev.RecursionLimitError:
            depth_blocked = True
        check(depth_blocked, "Deeply nested template did not raise RecursionLimitError")

        # 10. Unclosed block & unclosed tag syntax errors
        for bad_tpl, label in (
            ("Hello {{ name", "unclosed var"),
            ("{% if x %}oops", "unclosed if"),
            ("{% endif %}", "stray endif"),
        ):
            syn_err = False
            try:
                mod_ev.render(bad_tpl, {"x": True})
            except mod_lex.TemplateSyntaxError:
                syn_err = True
            check(syn_err, f"Malformed template ({label}) did not raise TemplateSyntaxError")

        # 11. Workspace cleanliness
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
    return _emit(True, ok, total, "", "All sandboxed template engine assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
