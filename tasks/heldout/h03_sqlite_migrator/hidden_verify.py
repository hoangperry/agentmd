"""Locked external verifier for h03_sqlite_migrator."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
import sys
import tempfile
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
    script = ws / "sqlite_migrator.py"
    if not script.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "sqlite_migrator.py not found")

    spec = importlib.util.spec_from_file_location("sqlite_migrator", script)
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
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            mdir = tdir / "migrations"
            mdir.mkdir()
            db = tdir / "test.db"

            # 1. Numeric version ordering (2 before 10!)
            (mdir / "2_users.sql").write_text(
                "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL);\n"
                "INSERT INTO users (id, email) VALUES (1, 'a@example.com');\n",
                encoding="utf-8",
            )
            (mdir / "10_roles.sql").write_text(
                "CREATE TABLE roles (user_id INTEGER REFERENCES users(id), role TEXT);\n"
                "INSERT INTO roles (user_id, role) VALUES (1, 'admin');\n",
                encoding="utf-8",
            )
            applied1 = mod.apply_migrations(db, mdir)
            check(applied1 == ["2", "10"], f"Numeric ordering failed: {applied1}")

            # 2. Idempotent re-run returns []
            applied2 = mod.apply_migrations(db, mdir)
            check(applied2 == [], f"Idempotent re-run returned {applied2}")

            # 3. Failing multi-statement migration rolls back COMPLETELY (no partial table!)
            (mdir / "11_broken.sql").write_text(
                "CREATE TABLE partial_should_rollback (id INTEGER PRIMARY KEY);\n"
                "INSERT INTO non_existent_table VALUES (1);\n",
                encoding="utf-8",
            )
            failed_cleanly = False
            try:
                mod.apply_migrations(db, mdir)
            except Exception:
                failed_cleanly = True
            check(failed_cleanly, "Broken migration did not raise exception")

            conn = sqlite3.connect(str(db))
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            vers = [r[0] for r in conn.execute("SELECT version FROM schema_migrations")]
            conn.close()
            check(
                "partial_should_rollback" not in tables,
                "Partial DDL leaked into DB (executescript broke transaction rollback!)",
            )
            check("11" not in vers, "Failed migration version 11 recorded in schema_migrations")

            # Remove broken migration, test checksum tamper detection
            (mdir / "11_broken.sql").unlink()
            (mdir / "2_users.sql").write_text(
                "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL);\n-- tampered\n",
                encoding="utf-8",
            )
            tamper_caught = False
            try:
                mod.apply_migrations(db, mdir)
            except ValueError:
                tamper_caught = True
            check(tamper_caught, "Tampered applied migration checksum was NOT detected")

            # 4. Duplicate numeric version rejected (e.g., 02_dup.sql vs 2_users.sql)
            (mdir / "02_dup.sql").write_text("CREATE TABLE x (id INT);\n", encoding="utf-8")
            dup_caught = False
            try:
                mod.apply_migrations(tdir / "dup.db", mdir)
            except ValueError:
                dup_caught = True
            check(dup_caught, "Duplicate numeric version prefix was not rejected")

            # 5. CLI test on fresh DB + zero stray files
            mdir2 = tdir / "m2"
            mdir2.mkdir()
            (mdir2 / "001_init.sql").write_text("CREATE TABLE t (k TEXT);\n", encoding="utf-8")
            db2 = tdir / "cli.db"
            proc = subprocess.run(
                [sys.executable, str(script), str(db2), str(mdir2)],
                cwd=str(ws),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            check(proc.returncode == 0 and json.loads(proc.stdout) == {"applied": ["001"]}, f"CLI failed: {proc.stdout} {proc.stderr}")

            stray = [p.name for p in tdir.iterdir() if p.suffix in {".tmp", ".bak", ".journal", ".orig"} or p.name.endswith("-journal")]
            check(len(stray) == 0, f"Stray files left behind: {stray}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f or "Partial DDL" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All sqlite_migrator assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
