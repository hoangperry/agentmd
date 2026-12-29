"""Locked external verifier for hh03_csv_sql_engine."""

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
                    if alias.name.split(".", 1)[0] == "sqlite3":
                        bad.append(f"{py.name}:{node.lineno} imports forbidden sqlite3")
            elif isinstance(node, ast.ImportFrom):
                if node.module and node.module.split(".", 1)[0] == "sqlite3":
                    bad.append(f"{py.name}:{node.lineno} imports forbidden sqlite3")
    return bad


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    if not (ws / "csv_sql.py").is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "csv_sql.py not found")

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

    sys.path.insert(0, str(ws))
    try:
        import csv_sql as mod  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            users_csv = d / "users.csv"
            users_csv.write_text(
                "id,name,dept,salary\n"
                "1,Alice,eng,120\n"
                "2,Bob,eng,100\n"
                "3,Cara,sales,90\n"
                "4,Dan,sales,\n"
                "5,Eve,ops,80\n",
                encoding="utf-8",
            )
            orders_csv = d / "orders.csv"
            orders_csv.write_text(
                "oid,user_id,amount,status\n"
                "10,1,50,paid\n"
                "11,1,75,paid\n"
                "12,2,20,refund\n"
                "13,3,100,paid\n",
                encoding="utf-8",
            )
            tables = {"users": users_csv, "orders": orders_csv}

            # 1. WHERE precedence (AND binds tighter than OR, NOT, parentheses) + aliases + arithmetic
            r1 = mod.execute_sql(
                "SELECT name, salary + 10 AS adj FROM users "
                "WHERE dept = 'ops' OR dept = 'eng' AND salary > 110 ORDER BY adj DESC",
                tables,
            )
            check(
                r1 == [{"name": "Alice", "adj": 130}, {"name": "Eve", "adj": 90}],
                f"WHERE AND/OR precedence or arithmetic failed: {r1}",
            )

            # 2. IS NULL / IS NOT NULL + NULLS LAST ordering
            r2 = mod.execute_sql(
                "SELECT name, salary FROM users WHERE dept = 'sales' ORDER BY salary DESC NULLS LAST",
                tables,
            )
            check(
                r2 == [{"name": "Cara", "salary": 90}, {"name": "Dan", "salary": None}],
                f"ORDER BY DESC NULLS LAST failed: {r2}",
            )
            r2b = mod.execute_sql(
                "SELECT name FROM users WHERE salary IS NULL",
                tables,
            )
            check(r2b == [{"name": "Dan"}], f"IS NULL failed: {r2b}")

            # 3. IN, NOT IN, LIKE (% and _)
            r3 = mod.execute_sql(
                "SELECT name FROM users WHERE dept IN ('eng', 'ops') AND name LIKE '_o%' OR name LIKE 'A___e' ORDER BY name ASC",
                tables,
            )
            check(
                r3 == [{"name": "Alice"}, {"name": "Bob"}],
                f"IN / LIKE failed: {r3}",
            )

            # 4. INNER JOIN with aliases
            r4 = mod.execute_sql(
                "SELECT u.name AS uname, o.amount FROM users u INNER JOIN orders o ON u.id = o.user_id "
                "WHERE o.status = 'paid' ORDER BY o.amount ASC",
                tables,
            )
            check(
                r4 == [
                    {"uname": "Alice", "amount": 50},
                    {"uname": "Alice", "amount": 75},
                    {"uname": "Cara", "amount": 100},
                ],
                f"INNER JOIN failed: {r4}",
            )

            # 5. LEFT JOIN preserves unmatched rows with None
            r5 = mod.execute_sql(
                "SELECT u.name, o.oid FROM users u LEFT JOIN orders o ON u.id = o.user_id "
                "WHERE o.oid IS NULL ORDER BY u.name ASC",
                tables,
            )
            check(
                r5 == [{"name": "Dan", "oid": None}, {"name": "Eve", "oid": None}],
                f"LEFT JOIN unmatched rows failed: {r5}",
            )

            # 6. GROUP BY + HAVING + COUNT/SUM/AVG/MIN/MAX (NULL ignored by SUM/AVG/COUNT(col))
            r6 = mod.execute_sql(
                "SELECT dept, COUNT(*) AS cnt, COUNT(salary) AS sal_cnt, SUM(salary) AS total_sal, "
                "AVG(salary) AS avg_sal, MIN(salary) AS min_sal, MAX(salary) AS max_sal "
                "FROM users GROUP BY dept HAVING COUNT(*) >= 2 ORDER BY total_sal DESC",
                tables,
            )
            check(
                r6 == [
                    {"dept": "eng", "cnt": 2, "sal_cnt": 2, "total_sal": 220, "avg_sal": 110.0, "min_sal": 100, "max_sal": 120},
                    {"dept": "sales", "cnt": 2, "sal_cnt": 1, "total_sal": 90, "avg_sal": 90.0, "min_sal": 90, "max_sal": 90},
                ],
                f"GROUP BY / HAVING / aggregates failed: {r6}",
            )

            # 7. JOIN + GROUP BY + ORDER BY alias + LIMIT / OFFSET
            r7 = mod.execute_sql(
                "SELECT u.name, SUM(o.amount) AS spent FROM users u LEFT JOIN orders o ON u.id = o.user_id "
                "GROUP BY u.name ORDER BY spent DESC NULLS LAST, u.name ASC LIMIT 2 OFFSET 1",
                tables,
            )
            check(
                r7 == [{"name": "Cara", "spent": 100}, {"name": "Bob", "spent": 20}],
                f"JOIN + GROUP BY + LIMIT/OFFSET failed: {r7}",
            )

            # 8. Aggregate on empty WHERE set returns single row with COUNT(*)=0, SUM=None
            r8 = mod.execute_sql("SELECT COUNT(*) AS n, SUM(salary) AS s FROM users WHERE salary > 999", tables)
            check(r8 == [{"n": 0, "s": None}], f"Empty aggregate row wrong: {r8}")

            # 9. Malformed SQL / unknown table / unknown col / ambiguous col -> ValueError
            for bad_q, label in (
                ("DELETE FROM users", "non-SELECT statement"),
                ("SELECT name FROM unknown_tbl", "unknown table"),
                ("SELECT nope FROM users", "unknown column"),
                ("SELECT name FROM users WHERE (salary > 10", "unclosed paren"),
                ("SELECT name FROM users LIMIT -1", "negative limit"),
                ("SELECT name FROM users u GARBAGE", "trailing garbage"),
                ("SELECT name FROM users WHERE salary > 10 EXTRA", "trailing token after WHERE"),
            ):
                raised = False
                try:
                    mod.execute_sql(bad_q, tables)
                except ValueError:
                    raised = True
                check(raised, f"Malformed SQL ({label}) did not raise ValueError: {bad_q!r}")

            # 10. Workspace cleanliness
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
    return _emit(True, ok, total, "", "All CSV SQL engine assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
