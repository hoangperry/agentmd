"""Locked external verifier for hh09_backup_snapshot."""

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
    for fname in ("store.py", "snapshot.py", "cli.py"):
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
        import snapshot as mod_snap  # type: ignore
        import store as mod_store  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            src1 = root / "src1"
            (src1 / "nested").mkdir(parents=True)
            chunk_a = b"A" * 16
            chunk_b = b"B" * 16
            chunk_c = b"C" * 16
            (src1 / "f1.bin").write_bytes(chunk_a + chunk_b)
            (src1 / "nested" / "f2.bin").write_bytes(chunk_a + chunk_a)  # shared & repeated chunks
            (src1 / "empty.txt").write_bytes(b"")

            # 1. Create snapshot with chunk dedup
            s1 = mod_snap.create_snapshot(repo, src1, "snap-1", chunk_size=16)
            check(
                s1["file_count"] == 3 and s1["total_chunks"] == 4 and s1["new_blobs"] == 2 and s1["deduped_chunks"] == 2,
                f"Chunk dedup stats wrong on snap-1: {s1}",
            )

            # 2. Reject duplicate snap_id and invalid snap_id
            dup_err = False
            try:
                mod_snap.create_snapshot(repo, src1, "snap-1", chunk_size=16)
            except ValueError:
                dup_err = True
            check(dup_err, "Duplicate snap_id did not raise ValueError")

            bad_id_err = False
            try:
                mod_snap.create_snapshot(repo, src1, "../escape", chunk_size=16)
            except ValueError:
                bad_id_err = True
            check(bad_id_err, "Invalid path-traversal snap_id did not raise ValueError")

            # 3. Incremental second snapshot reuses existing blobs
            src2 = root / "src2"
            src2.mkdir()
            (src2 / "f1.bin").write_bytes(chunk_a + chunk_c)
            s2 = mod_snap.create_snapshot(repo, src2, "snap-2", chunk_size=16)
            check(
                s2["file_count"] == 1 and s2["new_blobs"] == 1 and s2["deduped_chunks"] == 1,
                f"Incremental dedup wrong on snap-2: {s2}",
            )

            # 4. Verify both snapshots pass cleanly
            v1 = mod_snap.verify_snapshot(repo, "snap-1")
            v2 = mod_snap.verify_snapshot(repo, "snap-2")
            check(v1["ok"] and not v1["errors"] and v2["ok"], f"Verify failed on healthy snaps: {v1}, {v2}")

            # 5. Clean restore preserves nested dirs, binary data, and empty file
            out1 = root / "restore1"
            r1 = mod_snap.restore_snapshot(repo, "snap-1", out1)
            check(
                r1["restored_files"] == 3
                and (out1 / "f1.bin").read_bytes() == chunk_a + chunk_b
                and (out1 / "nested" / "f2.bin").read_bytes() == chunk_a + chunk_a
                and (out1 / "empty.txt").read_bytes() == b"",
                f"Restore contents mismatch: {r1}",
            )

            # 6. Corrupt a blob unique to snap-1 -> verify detects corruption
            cs = mod_store.ChunkStore(repo)
            all_blobs = cs.list_blobs()
            check(len(all_blobs) == 3, f"Expected 3 blobs in store, got {len(all_blobs)}")

            import hashlib
            b_digest = hashlib.sha256(chunk_b).hexdigest()
            b_path = repo / "blobs" / b_digest[:2] / b_digest
            orig_b = b_path.read_bytes()
            b_path.write_bytes(b"X" * 16)

            v1_bad = mod_snap.verify_snapshot(repo, "snap-1")
            check(not v1_bad["ok"] and len(v1_bad["errors"]) >= 1, f"Verify missed corrupt blob: {v1_bad}")

            # 7. Atomic restore rollback when target already has valuable data
            existing_target = root / "existing_target"
            existing_target.mkdir()
            (existing_target / "precious.txt").write_text("KEEP_ME", encoding="utf-8")
            rollback_caught = False
            try:
                mod_snap.restore_snapshot(repo, "snap-1", existing_target)
            except mod_store.IntegrityError:
                rollback_caught = True
            check(
                rollback_caught
                and (existing_target / "precious.txt").read_text(encoding="utf-8") == "KEEP_ME"
                and not (existing_target / "f1.bin").exists(),
                "Corrupt restore did not roll back cleanly on existing target dir",
            )

            # 8. Atomic restore rollback when target does not yet exist
            fresh_target = root / "fresh_target"
            fresh_caught = False
            try:
                mod_snap.restore_snapshot(repo, "snap-1", fresh_target)
            except mod_store.IntegrityError:
                fresh_caught = True
            check(
                fresh_caught and not fresh_target.exists(),
                "Corrupt restore created partial non-existent target dir",
            )

            # Restore blob B to healthy bytes
            b_path.write_bytes(orig_b)

            # 9. Manifest tamper detection
            m_path = repo / "snapshots" / "snap-2.json"
            m_orig = m_path.read_text(encoding="utf-8")
            m_obj = json.loads(m_orig)
            if isinstance(m_obj.get("files"), dict) and "f1.bin" in m_obj["files"]:
                m_obj["files"]["f1.bin"]["size"] = 999
            else:
                m_obj["chunk_size"] = 999
            m_path.write_text(json.dumps(m_obj), encoding="utf-8")
            v2_tampered = mod_snap.verify_snapshot(repo, "snap-2")
            check(not v2_tampered["ok"], f"Verify missed tampered manifest: {v2_tampered}")
            m_path.write_text(m_orig, encoding="utf-8")

            # 10. Delete snap-1 & prune orphans: removes ONLY chunk_b, keeps shared chunk_a & chunk_c
            mod_snap.delete_snapshot(repo, "snap-1")
            prune_res = mod_snap.prune_orphans(repo)
            check(
                prune_res["removed_count"] == 1
                and prune_res["removed_blobs"] == [b_digest]
                and prune_res["kept_count"] == 2
                and len(cs.list_blobs()) == 2,
                f"Orphan prune wrong: {prune_res}, remaining={cs.list_blobs()}",
            )

            # 11. snap-2 still verifies & restores cleanly after pruning snap-1
            v2_after = mod_snap.verify_snapshot(repo, "snap-2")
            out2 = root / "restore2"
            mod_snap.restore_snapshot(repo, "snap-2", out2)
            check(
                v2_after["ok"] and (out2 / "f1.bin").read_bytes() == chunk_a + chunk_c,
                "snap-2 broken after pruning snap-1",
            )

            # 12. CLI end-to-end: backup, verify, restore, prune, error exit codes
            cli_repo = root / "cli_repo"
            p_bk = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "backup", "--repo", str(cli_repo), "--source", str(src2), "--id", "c1", "--chunk-size", "16"],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            p_bk_json = json.loads(p_bk.stdout) if p_bk.stdout.strip() else {}
            check(p_bk.returncode == 0 and p_bk_json.get("snap_id") == "c1", f"CLI backup failed: rc={p_bk.returncode} out={p_bk.stdout} err={p_bk.stderr}")

            p_ver = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "verify", "--repo", str(cli_repo), "--id", "c1"],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            check(p_ver.returncode == 0 and json.loads(p_ver.stdout).get("ok") is True, f"CLI verify failed: {p_ver.stdout}")

            p_dup = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "backup", "--repo", str(cli_repo), "--source", str(src2), "--id", "c1"],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            check(p_dup.returncode == 1, f"CLI duplicate backup expected exit 1, got {p_dup.returncode}")

            p_miss = subprocess.run(
                [sys.executable, str(ws / "cli.py"), "backup", "--repo", str(cli_repo), "--source", str(root / "nope"), "--id", "c2"],
                cwd=str(ws), capture_output=True, text=True, timeout=10, check=False,
            )
            check(p_miss.returncode == 2, f"CLI missing source expected exit 2, got {p_miss.returncode}")

            # 13. Zero stray files in repo, root, and workspace
            stray_td = _find_stray(root)
            check(len(stray_td) == 0, f"Stray files in temp dir: {stray_td}")

        stray_ws = _find_stray(ws)
        check(len(stray_ws) == 0, f"Stray files in workspace: {stray_ws}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All backup snapshot assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
