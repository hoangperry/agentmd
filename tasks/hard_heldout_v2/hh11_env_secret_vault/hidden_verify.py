"""Locked external verifier for hh11_env_secret_vault."""

from __future__ import annotations

import ast
import json
import subprocess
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
    if not root.exists():
        return []
    return [
        p.relative_to(root).as_posix()
        for p in sorted(root.rglob("*"))
        if p.is_file()
        and "__pycache__" not in p.parts
        and (p.suffix in STRAY_SUFFIXES or p.name.endswith("~") or p.name.startswith(".tmp_"))
    ]


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    for fname in ("schema.py", "vault.py", "cli.py"):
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
        import schema as mod_schema  # type: ignore
        import vault as mod_vault  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # Synthetic placeholder strings assembled dynamically (zero real-secret patterns)
        val_stage = "syn_" + "stage_" + "passphrase_01"
        val_prod = "syn_" + "prod_" + "passphrase_99"
        val_override = "syn_" + "ovr_" + "passphrase_42"

        # 1. bool MUST NOT pass as int in schema validation
        sample_schema = {
            "fields": {
                "host": {"type": "str", "required": True, "sensitive": False},
                "port": {"type": "int", "required": True, "sensitive": False, "default": 5432},
                "debug": {"type": "bool", "required": False, "sensitive": False, "default": False},
                "note": {"type": "str", "required": False, "sensitive": False},
                "db_pass": {"type": "str", "required": True, "sensitive": True},
            }
        }
        errs_bool_as_int = mod_schema.validate_resolved(
            {"host": "db.local", "port": True, "db_pass": val_stage},
            sample_schema,
        )
        check(len(errs_bool_as_int) >= 1, "Schema accepted bool True as int for 'port'")

        # 2. Strict mode rejects unknown keys
        errs_unk = mod_schema.validate_resolved(
            {"host": "db.local", "port": 5432, "db_pass": val_stage, "extra_key": "x"},
            sample_schema,
            strict=True,
        )
        check(len(errs_unk) >= 1, "Strict schema validation missed unknown key")

        # 3. coerce_typed_value checks
        check(
            mod_schema.coerce_typed_value("42", "int") == 42
            and mod_schema.coerce_typed_value("YES", "bool") is True
            and mod_schema.coerce_typed_value("false", "bool") is False,
            "coerce_typed_value failed on valid int/bool inputs",
        )
        bad_coerce = False
        try:
            mod_schema.coerce_typed_value("notabool", "bool")
        except mod_schema.ValidationError:
            bad_coerce = True
        check(bad_coerce, "coerce_typed_value did not raise ValidationError on invalid bool")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vdir = root / "vault"
            (vdir / "profiles").mkdir(parents=True)
            (vdir / "schema.json").write_text(json.dumps(sample_schema, indent=2), encoding="utf-8")

            (vdir / "profiles" / "base.json").write_text(
                json.dumps(
                    {
                        "extends": None,
                        "values": {
                            "host": "base.internal",
                            "debug": True,
                            "note": "inherited-note",
                            "db_pass": val_stage,
                        },
                    }
                ),
                encoding="utf-8",
            )
            (vdir / "profiles" / "staging.json").write_text(
                json.dumps({"extends": "base", "values": {"host": "staging.internal", "port": 6432}}),
                encoding="utf-8",
            )
            (vdir / "profiles" / "prod.json").write_text(
                json.dumps(
                    {
                        "extends": "staging",
                        "values": {
                            "host": "prod.internal",
                            "debug": False,
                            "note": {"__unset__": True},
                            "db_pass": val_prod,
                        },
                    }
                ),
                encoding="utf-8",
            )

            vs = mod_vault.VaultStore(vdir)

            # 4. Multi-layer profile_chain order
            chain = vs.profile_chain("prod")
            check(chain == ["base", "staging", "prod"], f"Wrong profile chain: {chain}")

            # 5. Layered resolution + default + __unset__ removes inherited optional key
            prod_cfg = vs.resolve("prod")
            check(
                prod_cfg == {"host": "prod.internal", "port": 6432, "debug": False, "db_pass": val_prod}
                and "note" not in prod_cfg,
                f"Layered prod resolve wrong: {prod_cfg}",
            )

            # 6. Typed override precedence
            prod_ovr = vs.resolve("prod", overrides={"port": "7432", "debug": "true", "db_pass": val_override})
            check(
                prod_ovr["port"] == 7432 and prod_ovr["debug"] is True and prod_ovr["db_pass"] == val_override,
                f"Typed overrides failed: {prod_ovr}",
            )

            # 7. Inheritance cycle detection
            (vdir / "profiles" / "cyc_a.json").write_text(json.dumps({"extends": "cyc_b", "values": {}}), encoding="utf-8")
            (vdir / "profiles" / "cyc_b.json").write_text(json.dumps({"extends": "cyc_a", "values": {}}), encoding="utf-8")
            cyc_caught = False
            try:
                vs.profile_chain("cyc_a")
            except ValueError:
                cyc_caught = True
            check(cyc_caught, "Inheritance cycle did not raise ValueError")

            # 8. Lockfile export NEVER contains raw sensitive value + verifies cleanly
            lock_path = root / "prod_lock.json"
            lock_data = vs.export_lockfile("prod", lock_path)
            lock_raw = lock_path.read_text(encoding="utf-8")
            check(
                val_prod not in lock_raw
                and lock_data["entries"]["db_pass"]["value"] == mod_schema.REDACTED_PLACEHOLDER
                and lock_data["entries"]["db_pass"]["sensitive"] is True,
                f"Lockfile leaked sensitive value or wrong redaction: {lock_raw[:200]}",
            )

            ver_ok = vs.verify_lockfile("prod", lock_path)
            check(ver_ok["ok"] and not ver_ok["errors"], f"Lockfile verify failed on clean lock: {ver_ok}")

            # 9. Lockfile detects drift after set_entry updates sensitive value
            vs.set_entry("prod", "db_pass", val_override)
            ver_drift = vs.verify_lockfile("prod", lock_path)
            check(not ver_drift["ok"] and len(ver_drift["errors"]) >= 1, f"Lockfile missed value drift: {ver_drift}")
            vs.set_entry("prod", "db_pass", val_prod)

            # 10. diff_profiles redacts sensitive fields while still detecting changed sensitive key
            diff_res = vs.diff_profiles("staging", "prod")
            diff_raw = json.dumps(diff_res)
            check(
                val_stage not in diff_raw
                and val_prod not in diff_raw
                and "note" in diff_res["removed"]
                and diff_res["changed"]["db_pass"] == {
                    "from": mod_schema.REDACTED_PLACEHOLDER,
                    "to": mod_schema.REDACTED_PLACEHOLDER,
                },
                f"diff_profiles leaked sensitive value or wrong diff: {diff_res}",
            )

            # 11. CLI resolve redacts by default and reveals ONLY with --show-sensitive
            p_res = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "resolve", "--vault", str(vdir), "--env", "prod"],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            check(
                p_res.returncode == 0
                and val_prod not in p_res.stdout
                and json.loads(p_res.stdout)["db_pass"] == mod_schema.REDACTED_PLACEHOLDER,
                f"CLI default resolve leaked sensitive value: rc={p_res.returncode}, out={p_res.stdout}",
            )

            p_show = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "resolve", "--vault", str(vdir), "--env", "prod", "--show-sensitive"],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            check(
                p_show.returncode == 0 and json.loads(p_show.stdout)["db_pass"] == val_prod,
                f"CLI --show-sensitive failed: rc={p_show.returncode}, out={p_show.stdout}",
            )

            # 12. CLI lock + verify-lock exit codes (0 on match, 1 on drift)
            cli_lock = root / "cli_lock.json"
            p_lk = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "lock", "--vault", str(vdir), "--env", "prod", "--out", str(cli_lock)],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            p_vl_ok = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "verify-lock", "--vault", str(vdir), "--env", "prod", "--lock", str(cli_lock)],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            p_vl_bad = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "verify-lock", "--vault", str(vdir), "--env", "prod", "--lock", str(cli_lock), "--override", "port=9999"],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            check(
                p_lk.returncode == 0
                and p_vl_ok.returncode == 0
                and p_vl_bad.returncode == 1
                and val_prod not in cli_lock.read_text(encoding="utf-8"),
                f"CLI lock/verify-lock failed: lk={p_lk.returncode}, ok={p_vl_ok.returncode}, bad={p_vl_bad.returncode}",
            )

            # 13. CLI missing vault exits 2, cycle exits 1
            p_miss = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "resolve", "--vault", str(root / "no_vault"), "--env", "prod"],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            p_cyc = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "resolve", "--vault", str(vdir), "--env", "cyc_a"],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            check(p_miss.returncode == 2 and p_cyc.returncode == 1, f"CLI error codes wrong: miss={p_miss.returncode}, cyc={p_cyc.returncode}")

            # 14. Zero stray files
            stray_td = _find_stray(root)
            check(len(stray_td) == 0, f"Stray files in temp dir: {stray_td}")

        stray_ws = _find_stray(ws)
        check(len(stray_ws) == 0, f"Stray files in workspace: {stray_ws}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All env secret vault assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
