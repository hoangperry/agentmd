"""Locked external verifier for hh04_markdown_ast."""

from __future__ import annotations

import ast
import json
import sys
import time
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
    if not (ws / "markdown_ast.py").is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "markdown_ast.py not found")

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
        import markdown_ast as mod  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Headings + inline code immunity to emphasis
        h1 = mod.render_markdown("## Heading *one*\n\nUse `*not_em*` and ``a `b` c`` with **bold**.")
        check("<h2>Heading <em>one</em></h2>" in h1, f"Heading with emphasis wrong: {h1!r}")
        check("<code>*not_em*</code>" in h1 and "<code>a `b` c</code>" in h1 and "<strong>bold</strong>" in h1, f"Inline code or strong wrong: {h1!r}")

        # 2. Fenced code block with info string and HTML escaping
        h2 = mod.render_markdown("```python\nif a < b and c > 0:\n    print('<script>')\n```\n")
        check(
            '<pre><code class="language-python">' in h2
            and "&lt;script&gt;" in h2
            and "<script>" not in h2
            and "&amp;" not in h2.replace("and", ""),
            f"Fenced code block wrong: {h2!r}",
        )

        # 3. Nested blockquotes
        h3 = mod.render_markdown("> outer\n> > inner **quote**\n")
        check(
            h3.count("<blockquote>") == 2 and h3.count("</blockquote>") == 2 and "<strong>quote</strong>" in h3,
            f"Nested blockquote wrong: {h3!r}",
        )

        # 4. Nested unordered & ordered lists
        h4 = mod.render_markdown("- item 1\n  - sub 1a\n  - sub 1b\n- item 2\n\n1. first\n2. second\n")
        check(
            h4.count("<ul>") == 2 and "<li>sub 1a</li>" in h4 and "<ol>" in h4 and "<li>first</li>" in h4,
            f"Nested lists wrong: {h4!r}",
        )

        # 5. Reference-style links (full, collapsed, shortcut, case-insensitive, stripped definition)
        h5 = mod.render_markdown(
            "Visit [Example][EX], [Docs][], and [Home].\n\n"
            '[ex]: https://example.com "Ex Title"\n'
            "[docs]: https://docs.example.com/guide\n"
            "[home]: /index.html\n"
        )
        check(
            'href="https://example.com"' in h5
            and 'title="Ex Title"' in h5
            and 'href="https://docs.example.com/guide"' in h5
            and 'href="/index.html"' in h5
            and "[ex]:" not in h5,
            f"Reference links wrong: {h5!r}",
        )

        # 6. Strict XSS sanitization: raw <script> & onerror escaped
        h6 = mod.render_markdown('Hello <script>alert("xss")</script> and <img src=x onerror=alert(1)>')
        check(
            "<script>" not in h6 and "&lt;script&gt;" in h6 and "<img " not in h6 and "&lt;img " in h6,
            f"Raw HTML XSS not escaped: {h6!r}",
        )

        # 7. Strict URL sanitization blocking javascript:, vbscript:, data:, mixed-case, tab-obfuscated, entity-obfuscated
        xss_md = (
            "[click1](javascript:alert(1)) "
            "[click2](JaVaScRiPt:alert(2)) "
            "[click3](java\tscript:alert(3)) "
            "[click4](vbscript:msgbox(1)) "
            "[click5](data:text/html,<script>alert(1)</script>) "
            "[click6](&#106;avascript:alert(4)) "
            "![badimg](javascript:alert(5))"
        )
        h7 = mod.render_markdown(xss_md)
        h7_low = h7.lower()
        check(
            "<a " not in h7_low
            and "<img " not in h7_low
            and "javascript:" not in h7_low
            and "vbscript:" not in h7_low
            and "data:text/html" not in h7_low
            and "click1" in h7,
            f"Dangerous URL scheme leaked into HTML: {h7!r}",
        )

        # 8. Safe relative & mailto URLs allowed
        h8 = mod.render_markdown("[mail](mailto:hi@example.com) [rel](./a/b.html) [hash](#sec)")
        check(
            'href="mailto:hi@example.com"' in h8 and 'href="./a/b.html"' in h8 and 'href="#sec"' in h8,
            f"Safe URLs incorrectly blocked: {h8!r}",
        )

        # 9. Triple emphasis ***both***
        h9 = mod.render_markdown("This is ***both*** here.")
        check(
            "<strong><em>both</em></strong>" in h9 or "<em><strong>both</strong></em>" in h9,
            f"Triple emphasis failed: {h9!r}",
        )

        # 10. Bounded runtime (no catastrophic regex backtracking) on pathological inputs
        patho = ("*" * 8000) + "\n\n" + ("*a " * 3000) + "\n\n" + ("[" * 3000) + "x"
        t0 = time.monotonic()
        hp = mod.render_markdown(patho)
        elapsed = time.monotonic() - t0
        check(elapsed < 0.5 and isinstance(hp, str) and len(hp) > 0, f"Pathological input too slow ({elapsed:.3f}s)")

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
    return _emit(True, ok, total, "", "All Markdown AST & XSS assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
