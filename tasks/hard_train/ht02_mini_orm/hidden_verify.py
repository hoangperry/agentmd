"""Locked external verifier for ht02_mini_orm."""

from __future__ import annotations

import ast
import json
import sqlite3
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


def _find_stray(root: Path) -> list[str]:
    stray: list[str] = []
    for p in sorted(root.rglob("*")):
        if "__pycache__" in p.parts or not p.is_file():
            continue
        if p.suffix in STRAY_SUFFIXES or p.name.endswith("~") or p.name.startswith(".tmp_"):
            stray.append(p.relative_to(root).as_posix())
    return stray


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    for fname in ("schema.py", "query.py", "session.py", "migrations.py"):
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
        import migrations as orm_mig  # type: ignore
        import query as orm_query  # type: ignore
        import schema as orm_schema  # type: ignore
        import session as orm_session  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Identifier SQL injection rejection
        inj_rejected = False
        try:
            orm_schema.validate_identifier("users; DROP TABLE users;--")
        except ValueError:
            inj_rejected = True
        check(inj_rejected, "validate_identifier did not reject SQL injection string")

        # 2. Composite unique constraint & FK enforcement
        orgs = orm_schema.Table(
            "orgs",
            [
                orm_schema.Column("id", "INTEGER", primary_key=True),
                orm_schema.Column("slug", "TEXT", nullable=False, unique=True),
            ],
        )
        members = orm_schema.Table(
            "members",
            [
                orm_schema.Column("id", "INTEGER", primary_key=True),
                orm_schema.Column("org_id", "INTEGER", nullable=False, references=("orgs", "id"), on_delete="CASCADE"),
                orm_schema.Column("email", "TEXT", nullable=False),
                orm_schema.Column("role", "TEXT", nullable=False),
            ],
            unique_constraints=[("org_id", "email")],
        )

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "orm.sqlite"
            with orm_session.Session(db_path) as sess:
                sess.create_tables([orgs, members])
                oid1 = sess.insert(orgs, {"slug": "acme"})
                oid2 = sess.insert(orgs, {"slug": "beta"})
                sess.insert(members, {"org_id": oid1, "email": "a@example.com", "role": "admin"})
                sess.insert(members, {"org_id": oid2, "email": "a@example.com", "role": "viewer"})

                # Composite unique rejects duplicate (org_id, email)
                dup_rejected = False
                try:
                    sess.insert(members, {"org_id": oid1, "email": "a@example.com", "role": "viewer"})
                except sqlite3.IntegrityError:
                    dup_rejected = True
                check(dup_rejected, "Composite UNIQUE (org_id, email) did not reject duplicate")

                # 3. Foreign key constraint active (PRAGMA foreign_keys = ON)
                fk_rejected = False
                try:
                    sess.insert(members, {"org_id": 9999, "email": "ghost@example.com", "role": "viewer"})
                except sqlite3.IntegrityError:
                    fk_rejected = True
                check(fk_rejected, "Foreign key constraint did not reject nonexistent org_id")

                # 4. Alias-safe JOIN + ORDER BY + LIMIT/OFFSET + immutability of Query
                base_q = orm_query.Query(members, alias="m").join(
                    orgs, on=("m.org_id", "o.id"), alias="o", kind="INNER"
                )
                q1 = (
                    base_q.select("m.email AS member_email", "o.slug AS org_slug", "m.role")
                    .where("m.role", "=", "admin")
                    .order_by("o.slug", desc=False)
                )
                q2 = base_q.select("o.slug AS org_slug").order_by("o.slug", desc=True).limit(1).offset(0)
                rows1 = sess.fetch_all(q1)
                rows2 = sess.fetch_all(q2)
                check(
                    rows1 == [{"member_email": "a@example.com", "org_slug": "acme", "role": "admin"}],
                    f"Alias-safe JOIN query wrong: {rows1}",
                )
                check(
                    rows2 == [{"org_slug": "beta"}],
                    f"Immutability/ORDER BY DESC/LIMIT wrong: {rows2}",
                )

                # 5. Empty IN () returns [] cleanly without SQL error; empty NOT IN () returns all
                empty_in_q = orm_query.Query(members).where("id", "IN", [])
                empty_in_rows = sess.fetch_all(empty_in_q)
                check(empty_in_rows == [], f"Empty IN () did not return []: {empty_in_rows}")
                empty_not_in_rows = sess.fetch_all(orm_query.Query(members).where("id", "NOT IN", []))
                check(len(empty_not_in_rows) == 2, f"Empty NOT IN () expected 2 rows, got {len(empty_not_in_rows)}")

                # 6. Parameterized WHERE (SQL injection payload treated strictly as data)
                evil_val = "' OR '1'='1"
                sql_inj, params_inj = orm_query.Query(orgs).where("slug", "=", evil_val).build()
                check(
                    evil_val not in sql_inj and params_inj == [evil_val] and sess.fetch_all(orm_query.Query(orgs).where("slug", "=", evil_val)) == [],
                    f"WHERE value was not safely parameterized: sql={sql_inj}, params={params_inj}",
                )

                # 7. Disallowed operator rejected
                bad_op_rejected = False
                try:
                    orm_query.Query(orgs).where("slug", "REGEXP; DROP TABLE orgs", "x").build()
                except ValueError:
                    bad_op_rejected = True
                check(bad_op_rejected, "Disallowed WHERE operator not rejected")

                # 8. Nested SAVEPOINT rollback leaves outer transaction intact
                with sess.transaction():
                    sess.insert(orgs, {"slug": "outer_kept"})
                    try:
                        with sess.transaction():
                            sess.insert(orgs, {"slug": "inner_rolled_back"})
                            raise RuntimeError("boom inside savepoint")
                    except RuntimeError:
                        pass
                    sess.insert(orgs, {"slug": "outer_after_inner"})

                all_slugs = sorted(r["slug"] for r in sess.fetch_all(orm_query.Query(orgs).select("slug")))
                check(
                    "outer_kept" in all_slugs
                    and "outer_after_inner" in all_slugs
                    and "inner_rolled_back" not in all_slugs,
                    f"Nested SAVEPOINT rollback corrupted outer transaction: {all_slugs}",
                )

                # 9. Outer transaction rollback reverts everything
                try:
                    with sess.transaction():
                        sess.insert(orgs, {"slug": "outer_aborted"})
                        raise RuntimeError("abort outer")
                except RuntimeError:
                    pass
                slugs_after_abort = {r["slug"] for r in sess.fetch_all(orm_query.Query(orgs).select("slug"))}
                check("outer_aborted" not in slugs_after_abort, "Outer rollback did not revert insert")

                # 10. Idempotent migrations apply once and skip on re-run
                runner = orm_mig.MigrationRunner(sess)
                m1 = orm_mig.Migration(1, "create_tags", "CREATE TABLE tags (id INTEGER PRIMARY KEY, label TEXT NOT NULL UNIQUE);")
                m2 = orm_mig.Migration(2, "seed_tag", "INSERT INTO tags (label) VALUES ('v1');")
                applied_first = runner.apply([m2, m1])  # intentionally unsorted input
                applied_second = runner.apply([m1, m2])
                check(
                    applied_first == [1, 2] and applied_second == [] and runner.applied_versions() == [1, 2],
                    f"Migration idempotency/ordering failed: first={applied_first}, second={applied_second}",
                )

                # 11. Checksum drift detection blocks applying any new migration
                m1_drifted = orm_mig.Migration(1, "create_tags", "CREATE TABLE tags (id INTEGER PRIMARY KEY, label TEXT);")
                m3 = orm_mig.Migration(3, "add_tag2", "INSERT INTO tags (label) VALUES ('v2');")
                drift_caught = False
                try:
                    runner.apply([m1_drifted, m2, m3])
                except orm_mig.ChecksumDriftError:
                    drift_caught = True
                check(
                    drift_caught and runner.applied_versions() == [1, 2],
                    f"ChecksumDriftError not raised or m3 applied despite drift: versions={runner.applied_versions()}",
                )

                # 12. Duplicate migration version rejected
                dup_mig_caught = False
                try:
                    runner.apply([m1, orm_mig.Migration(1, "dup", "SELECT 1;")])
                except ValueError:
                    dup_mig_caught = True
                check(dup_mig_caught, "Duplicate migration version not rejected")

            # 13. Zero stray files in workspace
            stray_ws = _find_stray(ws)
            check(len(stray_ws) == 0, f"Stray files in workspace: {stray_ws}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f or "rollback" in f.lower() for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All mini-ORM assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
