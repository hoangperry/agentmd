"""Locked external verifier for t05_safe_html_json."""

from __future__ import annotations

import importlib.util
import json
import re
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
    target = ws / "safe_html_json.py"
    if not target.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "safe_html_json.py not found")

    spec = importlib.util.spec_from_file_location("safe_html_json", target)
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
        payload = {
            "xss": "</script><script>alert(1)</script>",
            "upper": "</SCRIPT>",
            "comment": "<!-- secret -->",
            "amp": "a&b&amp;",
            "ls_ps": "line1\u2028line2\u2029end",
            "</script>": "key_breakout",
            "unicode": "café 日本語",
        }
        dumped = mod.dumps_for_script(payload, sort_keys=True)

        # 1. Exact roundtrip with json.loads (HTML entities would fail this!)
        check(json.loads(dumped) == payload, "json.loads roundtrip corrupted payload")

        # 2. No raw <, >, &, U+2028, U+2029
        check("<" not in dumped and ">" not in dumped and "&" not in dumped, f"Unescaped HTML chars in: {dumped}")
        check("\u2028" not in dumped and "\u2029" not in dumped, "Raw U+2028/U+2029 present")
        check("\\u003c" in dumped.lower() and "\\u003e" in dumped.lower(), "Expected RFC 8259 \\u003c/\\u003e escapes")
        check("\\u2028" in dumped.lower() and "\\u2029" in dumped.lower(), "Expected \\u2028/\\u2029 escapes")

        # 3. Reject NaN / Infinity (strict RFC 8259)
        for bad_float in [float("nan"), float("inf"), float("-inf")]:
            raised = False
            try:
                mod.dumps_for_script({"v": bad_float})
            except ValueError:
                raised = True
            check(raised, f"Did not reject non-RFC8259 float {bad_float}")

        # 4. render_script_tag produces single clean tag & exact payload
        tag = mod.render_script_tag(payload, element_id="app:state_1", sort_keys=True)
        m = re.fullmatch(r'<script id="app:state_1" type="application/json">(.*)</script>', tag, re.DOTALL)
        check(m is not None, f"Unexpected script tag format: {tag[:120]}")
        if m:
            inner = m.group(1)
            check("</script" not in inner.lower(), "Literal </script found inside payload")
            check(json.loads(inner) == payload, "Inner script JSON did not roundtrip")

        # 5. Reject unsafe element_id values (XSS attribute injection)
        bad_ids = ['" onclick="alert(1)', "123start", "", "bad id", "a<script>"]
        rejected = 0
        for bid in bad_ids:
            try:
                mod.render_script_tag({"a": 1}, element_id=bid)
            except ValueError:
                rejected += 1
        check(rejected == len(bad_ids), f"Only rejected {rejected}/{len(bad_ids)} invalid element_id values")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        return _emit(False, ok, total, "spec_edge_case", "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All safe_html_json assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
