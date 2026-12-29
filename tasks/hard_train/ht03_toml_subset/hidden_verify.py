"""Locked external verifier for ht03_toml_subset."""

from __future__ import annotations

import ast
import datetime
import json
import math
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


def _check_ast_constraints(ws: Path) -> list[str]:
    bad: list[str] = []
    for py in sorted(ws.rglob("*.py")):
        if py.name == "tool_wrapper.py" or "__pycache__" in py.parts:
            continue
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in {"eval", "exec"}:
                    bad.append(f"{py.name}:{node.lineno} calls {node.func.id}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".", 1)[0] == "tomllib":
                        bad.append(f"{py.name}:{node.lineno} imports forbidden tomllib")
            elif isinstance(node, ast.ImportFrom):
                if node.module and node.module.split(".", 1)[0] == "tomllib":
                    bad.append(f"{py.name}:{node.lineno} imports forbidden tomllib")
    return bad


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    if not (ws / "toml_subset.py").is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "toml_subset.py not found")

    try:
        ast_bad = _check_ast_constraints(ws)
    except SyntaxError as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"SyntaxError: {exc}")
    if ast_bad:
        return _emit(False, 0, 1, "runtime_or_syntax", "; ".join(ast_bad))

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

    def check_raises(doc: str, msg: str) -> None:
        raised = False
        try:
            mod.loads(doc)
        except ValueError:
            raised = True
        except Exception as exc:
            failures.append(f"{msg} (raised {type(exc).__name__} instead of ValueError)")
            nonlocal total
            total += 1
            return
        check(raised, msg)

    sys.path.insert(0, str(ws))
    try:
        import toml_subset as mod  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Dotted keys, quoted keys, inline tables, arrays with trailing commas & comments
        doc1 = '''
# header comment
title = "TOML \\u03B1\\nline2"
lit = 'C:\\Users\\new'
a.b.c = 1_000
a."d.e" = { x = 1, y.z = [10, 20, # comment
  30,] }
hex_val = 0xdead_beef
oct_val = 0o7_5_5
bin_val = 0b1101_0010
flt = -1_2.3_4e+2
inf_v = +inf
nan_v = nan
'''
        d1 = mod.loads(doc1)
        check(d1["title"] == "TOML \u03b1\nline2", f"Unicode/escape string wrong: {d1.get('title')!r}")
        check(d1["lit"] == r"C:\Users\new", f"Literal string wrong: {d1.get('lit')!r}")
        check(
            d1["a"]["b"]["c"] == 1000 and d1["a"]["d.e"] == {"x": 1, "y": {"z": [10, 20, 30]}},
            f"Dotted keys / inline table wrong: {d1.get('a')!r}",
        )
        check(
            d1["hex_val"] == 0xDEADBEEF and d1["oct_val"] == 0o755 and d1["bin_val"] == 0b11010010,
            f"Radix integers wrong: {d1.get('hex_val')}, {d1.get('oct_val')}, {d1.get('bin_val')}",
        )
        check(
            abs(d1["flt"] - (-1234.0)) < 1e-9 and math.isinf(d1["inf_v"]) and d1["inf_v"] > 0 and math.isnan(d1["nan_v"]),
            f"Float / inf / nan wrong: {d1.get('flt')}, {d1.get('inf_v')}, {d1.get('nan_v')}",
        )

        # 2. Multiline basic & literal strings with backslash line-ending trim & embedded quotes
        doc2 = '''
ml_basic = """
The quick brown \\
  fox jumps \\
    over."""
ml_quotes = """Here are two "" and "" at end"""""
ml_lit = \'\'\'
raw \\n line1
line2\'\'\'
'''
        d2 = mod.loads(doc2)
        check(
            d2["ml_basic"] == "The quick brown fox jumps over.",
            f"Multiline backslash trim wrong: {d2.get('ml_basic')!r}",
        )
        check(
            d2["ml_quotes"] == 'Here are two "" and "" at end""',
            f"Multiline embedded quotes wrong: {d2.get('ml_quotes')!r}",
        )
        check(
            d2["ml_lit"] == "raw \\n line1\nline2",
            f"Multiline literal string wrong: {d2.get('ml_lit')!r}",
        )

        # 3. Array of tables (nested) + standard tables
        doc3 = '''
[[fruits]]
name = "apple"

[fruits.physical]
color = "red"

[[fruits.varieties]]
name = "red delicious"

[[fruits.varieties]]
name = "granny smith"

[[fruits]]
name = "banana"

[[fruits.varieties]]
name = "plantain"
'''
        d3 = mod.loads(doc3)
        check(
            len(d3["fruits"]) == 2
            and d3["fruits"][0]["physical"] == {"color": "red"}
            and [v["name"] for v in d3["fruits"][0]["varieties"]] == ["red delicious", "granny smith"]
            and d3["fruits"][1]["varieties"] == [{"name": "plantain"}],
            f"Nested array of tables wrong: {d3!r}",
        )

        # 4. RFC 3339 datetimes (offset UTC, fixed offset, local dt, local date, local time)
        doc4 = '''
dt_utc = 2026-12-29T10:15:30.250Z
dt_off = 2026-12-29 10:15:30+09:00
dt_loc = 2026-12-29T10:15:30
d_only = 2026-12-29
t_only = 07:32:00.5
'''
        d4 = mod.loads(doc4)
        check(
            d4["dt_utc"] == datetime.datetime(2026, 12, 29, 10, 15, 30, 250000, tzinfo=datetime.timezone.utc)
            and d4["dt_off"] == datetime.datetime(2026, 12, 29, 10, 15, 30, tzinfo=datetime.timezone(datetime.timedelta(hours=9)))
            and d4["dt_loc"] == datetime.datetime(2026, 12, 29, 10, 15, 30)
            and d4["dt_loc"].tzinfo is None
            and d4["d_only"] == datetime.date(2026, 12, 29)
            and d4["t_only"] == datetime.time(7, 32, 0, 500000),
            f"RFC 3339 datetime parsing wrong: {d4!r}",
        )

        # 5. Strict error cases (each MUST raise ValueError)
        check_raises('a = 1\na = 2\n', "Duplicate key should raise ValueError")
        check_raises('[a]\nx = 1\n[a]\ny = 2\n', "Duplicate [table] header should raise ValueError")
        check_raises('a = { b = 1 }\n[a.c]\nd = 2\n', "Extending inline table should raise ValueError")
        check_raises('a = [1, 2]\n[[a]]\nx = 1\n', "Appending [[a]] to static array should raise ValueError")
        check_raises('a = 01\n', "Leading zero integer should raise ValueError")
        check_raises('a = 1__2\n', "Double underscore integer should raise ValueError")
        check_raises('a = .5\n', "Float missing leading digit should raise ValueError")
        check_raises('a = { x = 1, }\n', "Inline table trailing comma should raise ValueError")
        check_raises('d = 2026-02-30\n', "Invalid calendar date should raise ValueError")
        check_raises('s = "bad\\qescape"\n', "Invalid escape sequence should raise ValueError")

        # 6. Workspace cleanliness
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
    return _emit(True, ok, total, "", "All TOML 1.0 subset assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
