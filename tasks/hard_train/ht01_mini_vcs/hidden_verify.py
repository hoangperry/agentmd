"""Locked external verifier for ht01_mini_vcs."""

from __future__ import annotations

import ast
import hashlib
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
    stray: list[str] = []
    for p in sorted(root.rglob("*")):
        if "__pycache__" in p.parts or not p.is_file():
            continue
        if p.suffix in STRAY_SUFFIXES or p.name.endswith("~") or p.name.startswith(".tmp_"):
            stray.append(p.relative_to(root).as_posix())
    return stray


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    required = ["store.py", "index.py", "merge.py", "cli.py"]
    for fname in required:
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
        import index as vcs_index  # type: ignore
        import merge as vcs_merge  # type: ignore
        import store as vcs_store  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    def run_cli(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ws / "cli.py"), "--repo", str(repo), *args],
            cwd=str(ws),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    try:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            repo.mkdir()
            vcs_store.init_repo(repo)

            # 1. SHA-256 content-addressed blob format & corruption detection
            blob_data = b"line1\nline2\nline3\nline4\n"
            expected_blob_oid = hashlib.sha256(b"blob\x00" + blob_data).hexdigest()
            (repo / "app.txt").write_bytes(blob_data)
            staged_oid = vcs_index.stage_file(repo, "app.txt")
            check(staged_oid == expected_blob_oid, f"Wrong blob SHA-256: {staged_oid} != {expected_blob_oid}")

            # 2. Path traversal / .mvcs staging rejection
            rejected_bad_path = False
            try:
                vcs_index.stage_file(repo, "../escape.txt")
            except ValueError:
                rejected_bad_path = True
            check(rejected_bad_path, "stage_file did not reject path traversal '../escape.txt'")

            # 3. Dirty detection when staged but uncommitted, then clean after commit
            check(vcs_index.is_working_tree_dirty(repo), "Dirty should be True with staged uncommitted file")
            c1 = vcs_index.commit_staged(repo, "initial commit")
            check(not vcs_index.is_working_tree_dirty(repo), "Dirty should be False right after commit")

            # 4. Empty commit rejected
            rejected_empty = False
            try:
                vcs_index.commit_staged(repo, "nothing changed")
            except ValueError:
                rejected_empty = True
            check(rejected_empty, "Unchanged commit should raise ValueError")

            # 5. Branch creation & duplicate branch rejection
            vcs_index.create_branch(repo, "feature")
            dup_branch_rejected = False
            try:
                vcs_index.create_branch(repo, "feature")
            except ValueError:
                dup_branch_rejected = True
            check(dup_branch_rejected, "Duplicate branch creation should raise ValueError")

            # 6. Checkout branch & clean disjoint 3-way merge
            vcs_index.checkout_branch(repo, "feature")
            (repo / "app.txt").write_text("line1\nline2\nline3\nline4-feature\n", encoding="utf-8")
            (repo / "feat_only.txt").write_text("new file\n", encoding="utf-8")
            vcs_index.stage_file(repo, "app.txt")
            vcs_index.stage_file(repo, "feat_only.txt")
            c_feat = vcs_index.commit_staged(repo, "feature edit bottom")

            # 7. Dirty working tree checkout refusal WITHOUT partial overwrite
            (repo / "app.txt").write_text("UNCOMMITTED DIRTY\n", encoding="utf-8")
            check(vcs_index.is_working_tree_dirty(repo), "Modified tracked file must mark tree dirty")
            dirty_refused = False
            try:
                vcs_index.checkout_branch(repo, "main")
            except RuntimeError:
                dirty_refused = True
            check(dirty_refused, "checkout_branch must raise RuntimeError on dirty tree")
            check(
                (repo / "app.txt").read_text(encoding="utf-8") == "UNCOMMITTED DIRTY\n"
                and vcs_store.get_head_branch(repo) == "feature"
                and (repo / "feat_only.txt").exists(),
                "Dirty checkout refusal partially modified working tree or HEAD",
            )

            # Restore clean feature file, checkout main, verify feat_only.txt removed
            (repo / "app.txt").write_text("line1\nline2\nline3\nline4-feature\n", encoding="utf-8")
            vcs_index.checkout_branch(repo, "main")
            check(
                not (repo / "feat_only.txt").exists() and vcs_store.get_head_branch(repo) == "main",
                "checkout_branch to main did not clean branch-only file or update HEAD",
            )

            # Edit top line on main -> disjoint 3-way merge with feature should succeed cleanly
            (repo / "app.txt").write_text("line1-main\nline2\nline3\nline4\n", encoding="utf-8")
            vcs_index.stage_file(repo, "app.txt")
            c_main2 = vcs_index.commit_staged(repo, "main edit top")

            # 8. Merge base & clean 3-way merge creating 2-parent commit
            mb = vcs_merge.find_merge_base(repo, c_main2, c_feat)
            check(mb == c1, f"Wrong merge base: {mb} != {c1}")
            mres = vcs_merge.merge_branch(repo, "feature")
            check(
                mres.get("status") == "merged" and mres.get("conflicts") == [] and mres.get("commit"),
                f"Expected clean 3-way merge, got {mres}",
            )
            merged_txt = (repo / "app.txt").read_text(encoding="utf-8")
            check(
                merged_txt == "line1-main\nline2\nline3\nline4-feature\n"
                and (repo / "feat_only.txt").read_text(encoding="utf-8") == "new file\n",
                f"Wrong 3-way merged content: {merged_txt!r}",
            )
            merge_commit = vcs_store.read_commit(repo, mres["commit"])
            check(
                merge_commit["parents"] == [c_main2, c_feat],
                f"Merge commit parents wrong: {merge_commit['parents']}",
            )

            # 9. Conflicting 3-way merge via CLI produces exact conflict markers & exit 1 without advancing HEAD
            vcs_index.create_branch(repo, "conflict_br")
            vcs_index.checkout_branch(repo, "conflict_br")
            (repo / "app.txt").write_text("line1-main\nline2-theirs\nline3\nline4-feature\n", encoding="utf-8")
            vcs_index.stage_file(repo, "app.txt")
            vcs_index.commit_staged(repo, "theirs conflict edit")
            vcs_index.checkout_branch(repo, "main")
            (repo / "app.txt").write_text("line1-main\nline2-ours\nline3\nline4-feature\n", encoding="utf-8")
            vcs_index.stage_file(repo, "app.txt")
            head_before_conflict = vcs_index.commit_staged(repo, "ours conflict edit")

            cli_m = run_cli(repo, "merge", "conflict_br")
            check(cli_m.returncode == 1, f"Conflicting CLI merge should exit 1, got {cli_m.returncode}")
            conflict_txt = (repo / "app.txt").read_text(encoding="utf-8")
            check(
                "<<<<<<< main\nline2-ours\n=======\nline2-theirs\n>>>>>>> conflict_br\n" in conflict_txt
                and vcs_store.resolve_head(repo) == head_before_conflict,
                f"Conflict markers missing or HEAD advanced on conflict: {conflict_txt!r}",
            )

            # 10. CLI log returns JSON ancestry including merge commits
            cli_log = run_cli(repo, "log")
            log_items = json.loads(cli_log.stdout) if cli_log.returncode == 0 and cli_log.stdout.strip() else []
            log_oids = [item["oid"] for item in log_items]
            check(
                cli_log.returncode == 0 and head_before_conflict in log_oids and c1 in log_oids and c_feat in log_oids,
                f"CLI log missing expected ancestry: {len(log_items)} items",
            )

            # 11. Corrupted object detected on read_object
            obj_file = repo / ".mvcs" / "objects" / staged_oid
            obj_file.write_bytes(obj_file.read_bytes() + b"corrupt")
            corrupt_caught = False
            try:
                vcs_store.read_object(repo, staged_oid)
            except ValueError:
                corrupt_caught = True
            check(corrupt_caught, "Corrupted object was not rejected by read_object")

            # 12. Zero stray files in repo and workspace
            stray_repo = _find_stray(repo)
            stray_ws = _find_stray(ws)
            check(
                len(stray_repo) == 0 and len(stray_ws) == 0,
                f"Stray files detected: repo={stray_repo}, ws={stray_ws}",
            )
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f or "partially modified" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All mini-VCS assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
