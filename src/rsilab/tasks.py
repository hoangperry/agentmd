"""Frozen task loader, safe workspace materializer, and locked external verifier."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from rsilab.drivers import Driver
from rsilab.harness import build_executor_prompt
from rsilab.models import AttemptResult, HarnessSnapshot, TaskSpec

STRAY_SUFFIXES: frozenset[str] = frozenset({".tmp", ".bak", ".journal", ".orig"})

TASK_FAMILY_MAP: dict[str, str] = {
    # Family A - Spec & Edge Cases
    "t01_semver_sorter": "spec_edge_cases",
    "t02_cron_next": "spec_edge_cases",
    "h01_rrule_expander": "spec_edge_cases",
    "h02_ini_roundtrip": "spec_edge_cases",
    # Family B - CLI & Final-State Invariants
    "t03_atomic_ledger": "cli_final_state",
    "t04_json_patch_cli": "cli_final_state",
    "h03_sqlite_migrator": "cli_final_state",
    "h04_csv_pipeline": "cli_final_state",
    # Family C - Parsing, Hygiene & Security
    "t05_safe_html_json": "parsing_security",
    "t06_rate_limiter": "parsing_security",
    "h05_url_canonicalizer": "parsing_security",
    "h06_log_redactor": "parsing_security",
    # Family D - Debugging & Regression-Safe Refactor
    "t07_dag_scheduler": "debug_refactor",
    "t08_diff_applier": "debug_refactor",
    "h07_expr_eval": "debug_refactor",
    "h08_cache_lru_ttl": "debug_refactor",
    # Hard Suite (16 tasks: 4 balanced families x 2 hard_train + 2 hard_heldout)
    "ht01_mini_vcs": "cli_final_state",
    "ht02_mini_orm": "debug_refactor",
    "ht03_toml_subset": "spec_edge_cases",
    "ht04_glob_gitignore": "parsing_security",
    "ht05_wal_kvstore": "cli_final_state",
    "ht06_job_queue": "debug_refactor",
    "ht07_accounting_ledger": "spec_edge_cases",
    "ht08_semver_resolver": "parsing_security",
    "hh01_mini_buildsys": "cli_final_state",
    "hh02_mini_http_router": "spec_edge_cases",
    "hh03_csv_sql_engine": "debug_refactor",
    "hh04_markdown_ast": "parsing_security",
    "hh05_patch_3way": "cli_final_state",
    "hh06_template_sandbox": "parsing_security",
    "hh07_calendar_tz": "spec_edge_cases",
    "hh08_event_sourcing": "debug_refactor",
    # Hard Held-out v2 (Wave 1A: hh09..hh14, Wave 1B: hh15..hh20)
    "hh09_backup_snapshot": "cli_final_state",
    "hh10_task_runner_dag": "cli_final_state",
    "hh11_env_secret_vault": "cli_final_state",
    "hh12_btree_index": "debug_refactor",
    "hh13_circuit_breaker": "debug_refactor",
    "hh14_graph_shortest_path": "debug_refactor",
    "hh15_cron_tz_scheduler": "spec_edge_cases",
    "hh16_decimal_invoice": "spec_edge_cases",
    "hh17_rate_quota_engine": "spec_edge_cases",
    "hh18_safe_yaml_subset": "parsing_security",
    "hh19_url_policy_guard": "parsing_security",
    "hh20_tar_extract_guard": "parsing_security",
}

VALID_SUITES: frozenset[str] = frozenset({"standard", "hard", "hard_v2", "all"})


def find_repo_root(start: Path | None = None) -> Path:
    """Locate the repository root containing `tasks/` and `harnesses/`."""
    candidate = (start or Path.cwd()).resolve()
    for path in [candidate, *candidate.parents]:
        if (path / "tasks").is_dir() and (path / "harnesses").is_dir():
            return path
    # Fallback relative to this source file (`src/rsilab/tasks.py`).
    pkg_root = Path(__file__).resolve().parents[2]
    if (pkg_root / "tasks").is_dir() and (pkg_root / "harnesses").is_dir():
        return pkg_root
    raise FileNotFoundError("Could not locate agy-rsi-lab repo root containing tasks/ and harnesses/")


def load_tasks(
    repo_root: Path,
    split: str = "all",
    task_id: str | None = None,
    suite: str = "standard",
) -> list[TaskSpec]:
    """Load frozen tasks from standard (`train`/`heldout`) and/or hard (`hard_train`/`hard_heldout`)."""
    if split not in {"train", "heldout", "all"}:
        raise ValueError(f"Invalid split '{split}'; expected 'train', 'heldout', or 'all'")
    if suite not in VALID_SUITES:
        raise ValueError(
            f"Invalid suite '{suite}'; expected one of {sorted(VALID_SUITES)}"
        )

    dir_entries: list[tuple[str, str, str]] = []
    if suite in {"standard", "all"}:
        if split in {"train", "all"}:
            dir_entries.append(("train", "train", "standard"))
        if split in {"heldout", "all"}:
            dir_entries.append(("heldout", "heldout", "standard"))
    if suite in {"hard", "hard_v2", "all"}:
        if split in {"train", "all"}:
            dir_entries.append(("hard_train", "train", "hard"))
        if split in {"heldout", "all"}:
            dir_entries.append(("hard_heldout", "heldout", "hard"))
    if suite in {"hard_v2", "all"}:
        if split in {"heldout", "all"}:
            dir_entries.append(("hard_heldout_v2", "heldout", "hard"))

    specs: list[TaskSpec] = []

    for dir_name, logical_split, task_suite in dir_entries:
        split_dir = repo_root / "tasks" / dir_name
        if not split_dir.is_dir():
            continue
        for entry in sorted(split_dir.iterdir()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            tid = entry.name
            if task_id is not None and tid != task_id:
                continue
            spec_path = entry / "spec.md"
            starter_dir = entry / "starter"
            verify_script = entry / "hidden_verify.py"
            if not (spec_path.is_file() and starter_dir.is_dir() and verify_script.is_file()):
                raise ValueError(
                    f"Task '{tid}' under {split_dir} is missing spec.md, starter/, or hidden_verify.py"
                )
            family = TASK_FAMILY_MAP.get(tid, "unknown")
            if family == "unknown":
                task_meta_path = entry / "task.json"
                if task_meta_path.is_file():
                    try:
                        tmeta = json.loads(task_meta_path.read_text(encoding="utf-8"))
                        if isinstance(tmeta, dict) and isinstance(tmeta.get("family"), str):
                            family = tmeta["family"]
                    except json.JSONDecodeError:
                        pass
            specs.append(
                TaskSpec(
                    task_id=tid,
                    split=logical_split,
                    family=family,
                    task_dir=entry.resolve(),
                    spec_path=spec_path.resolve(),
                    starter_dir=starter_dir.resolve(),
                    verify_script=verify_script.resolve(),
                    suite=task_suite,
                )
            )

    if task_id is not None and not specs:
        raise ValueError(f"Task '{task_id}' not found in suite '{suite}' split '{split}'")
    return specs


def materialize_workspace(
    task: TaskSpec,
    harness: HarnessSnapshot,
    base_temp_dir: Path,
) -> tuple[Path, Path]:
    """Materialize an isolated workspace containing ONLY starter/, spec.md, and tool_wrapper.py.

    NEVER copies hidden_verify.py or tests/reference_solutions/ into the workspace.
    Places the wrapper invocation marker path strictly outside the workspace directory.
    """
    workspace_dir = base_temp_dir / "workspace"
    runtime_dir = base_temp_dir / "runtime"
    workspace_dir.mkdir(parents=True, exist_ok=True)
    runtime_dir.mkdir(parents=True, exist_ok=True)

    for item in task.starter_dir.iterdir():
        if item.name == "__pycache__":
            continue
        dest = workspace_dir / item.name
        if item.is_dir():
            shutil.copytree(
                item,
                dest,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
            )
        else:
            shutil.copy2(item, dest)

    shutil.copy2(task.spec_path, workspace_dir / "spec.md")
    (workspace_dir / "tool_wrapper.py").write_text(
        harness.files["tool_wrapper.py"],
        encoding="utf-8",
    )

    marker_path = runtime_dir / "wrapper_invoked.marker"
    return workspace_dir, marker_path


def check_final_state_clean(workspace_dir: Path) -> tuple[bool, list[str]]:
    """Verify no stray temp/backup/journal files were left in the workspace."""
    stray: list[str] = []
    for path in sorted(workspace_dir.rglob("*")):
        if "__pycache__" in path.parts:
            continue
        if not path.is_file():
            continue
        name = path.name
        if name == "tool_wrapper.py":
            continue
        if (
            path.suffix in STRAY_SUFFIXES
            or name.endswith("~")
            or name.startswith(".tmp_")
        ):
            stray.append(path.relative_to(workspace_dir).as_posix())
    return (len(stray) == 0, stray)


def run_hidden_verify(
    task: TaskSpec,
    workspace_dir: Path,
    *,
    timeout_sec: int = 20,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Execute the locked external hidden_verify.py against workspace_dir."""
    run_cwd = str((repo_root or task.task_dir.parents[2]).resolve())
    try:
        proc = subprocess.run(
            [sys.executable, str(task.verify_script.resolve()), str(workspace_dir.resolve())],
            cwd=run_cwd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "passed": False,
            "assertions_passed": 0,
            "assertions_total": 1,
            "error_cluster": "timeout_or_driver",
            "details": f"hidden_verify.py timed out after {timeout_sec}s",
            "exit_code": 124,
        }

    stdout = (proc.stdout or "").strip()
    parsed: dict[str, Any] | None = None
    if stdout:
        try:
            obj = json.loads(stdout)
            if isinstance(obj, dict):
                parsed = obj
        except json.JSONDecodeError:
            for line in reversed(stdout.splitlines()):
                line = line.strip()
                if line.startswith("{") and line.endswith("}"):
                    try:
                        obj = json.loads(line)
                        if isinstance(obj, dict):
                            parsed = obj
                            break
                    except json.JSONDecodeError:
                        continue

    if parsed is None:
        err_msg = (proc.stderr or stdout or "hidden_verify returned non-JSON output").strip()[:240]
        return {
            "passed": False,
            "assertions_passed": 0,
            "assertions_total": 1,
            "error_cluster": "runtime_or_syntax",
            "details": err_msg,
            "exit_code": proc.returncode if proc.returncode != 0 else 1,
        }

    passed = bool(parsed.get("passed")) and proc.returncode == 0
    return {
        "passed": passed,
        "assertions_passed": int(parsed.get("assertions_passed") or 0),
        "assertions_total": int(parsed.get("assertions_total") or 0),
        "error_cluster": str(parsed.get("error_cluster") or ("" if passed else "spec_edge_case")),
        "details": str(parsed.get("details") or ""),
        "exit_code": proc.returncode,
    }


def evaluate_task(
    task: TaskSpec,
    harness: HarnessSnapshot,
    driver: Driver,
    *,
    exec_model: str,
    repeat_index: int = 0,
    task_timeout_sec: int = 150,
    repo_root: Path | None = None,
) -> AttemptResult:
    """Run one isolated rollout for a single task and grade it externally."""
    with tempfile.TemporaryDirectory(prefix=f"rsilab_{task.task_id}_") as tmp_root:
        tmp_path = Path(tmp_root)
        workspace_dir, marker_path = materialize_workspace(task, harness, tmp_path)
        spec_text = task.spec_path.read_text(encoding="utf-8")
        prompt = build_executor_prompt(harness, spec_text)
        env = {"RSILAB_WRAPPER_MARKER": str(marker_path)}

        driver_out = driver.run_task(
            workspace_dir=workspace_dir,
            prompt=prompt,
            model=exec_model,
            timeout_sec=task_timeout_sec,
            env=env,
            task_id=task.task_id,
            harness=harness,
        )

        wrapper_invoked = marker_path.exists()
        final_state_clean, stray_files = check_final_state_clean(workspace_dir)

        if driver_out.status in {"TIMEOUT", "DRIVER_ERROR"} or driver_out.status.upper() != "SUCCESS":
            return AttemptResult(
                task_id=task.task_id,
                split=task.split,
                family=task.family,
                harness_name=harness.name,
                repeat_index=repeat_index,
                passed=False,
                score=0.0,
                assertions_passed=0,
                assertions_total=0,
                duration_seconds=driver_out.duration_seconds,
                num_turns=driver_out.num_turns,
                input_tokens=driver_out.input_tokens,
                output_tokens=driver_out.output_tokens,
                thinking_tokens=driver_out.thinking_tokens,
                cache_read_tokens=driver_out.cache_read_tokens,
                total_tokens=driver_out.total_tokens,
                final_state_clean=final_state_clean,
                tool_wrapper_invoked=wrapper_invoked,
                error_cluster="timeout_or_driver",
                error_excerpt=driver_out.error_excerpt,
                status=driver_out.status,
                exit_code=driver_out.exit_code,
            )

        if driver_out.simulated_grade is not None:
            grade = dict(driver_out.simulated_grade)
        else:
            grade = run_hidden_verify(task, workspace_dir, repo_root=repo_root)

        passed = bool(grade.get("passed", False))
        error_cluster = str(grade.get("error_cluster") or "")
        error_excerpt = str(grade.get("details") or "")

        if not final_state_clean:
            passed = False
            error_cluster = "final_state_violation"
            error_excerpt = f"Stray files left in workspace: {', '.join(stray_files)}"

        if passed:
            error_cluster = ""
            error_excerpt = ""

        return AttemptResult(
            task_id=task.task_id,
            split=task.split,
            family=task.family,
            harness_name=harness.name,
            repeat_index=repeat_index,
            passed=passed,
            score=1.0 if passed else 0.0,
            assertions_passed=int(grade.get("assertions_passed") or 0),
            assertions_total=int(grade.get("assertions_total") or 0),
            duration_seconds=driver_out.duration_seconds,
            num_turns=driver_out.num_turns,
            input_tokens=driver_out.input_tokens,
            output_tokens=driver_out.output_tokens,
            thinking_tokens=driver_out.thinking_tokens,
            cache_read_tokens=driver_out.cache_read_tokens,
            total_tokens=driver_out.total_tokens,
            final_state_clean=final_state_clean,
            tool_wrapper_invoked=wrapper_invoked,
            error_cluster=error_cluster,
            error_excerpt=error_excerpt[:400],
            status=driver_out.status,
            exit_code=driver_out.exit_code,
        )


def verify_all_tasks(
    repo_root: Path,
    suite: str = "standard",
) -> tuple[bool, list[dict[str, Any]]]:
    """Verify frozen tasks in the requested suite: every starter MUST FAIL and every reference MUST PASS."""
    tasks = load_tasks(repo_root, split="all", suite=suite)
    ref_root = repo_root / "tests" / "reference_solutions"
    rows: list[dict[str, Any]] = []
    if suite == "standard":
        all_ok = len(tasks) == 16
    elif suite == "all":
        standard_count = sum(1 for t in tasks if t.suite == "standard")
        all_ok = standard_count == 16 and len(tasks) >= 16
    else:
        all_ok = len(tasks) > 0

    for task in tasks:
        # 1. Starter must FAIL hidden_verify.py
        with tempfile.TemporaryDirectory(prefix=f"verify_starter_{task.task_id}_") as tmp_dir:
            ws = Path(tmp_dir) / "workspace"
            shutil.copytree(
                task.starter_dir,
                ws,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
            shutil.copy2(task.spec_path, ws / "spec.md")
            starter_grade = run_hidden_verify(task, ws, repo_root=repo_root)
            starter_failed_as_expected = (not starter_grade["passed"]) and (
                starter_grade["exit_code"] != 0
            )

        # 2. Reference solution overlaid on starter must PASS hidden_verify.py and be clean
        ref_dir = ref_root / task.task_id
        if not ref_dir.is_dir():
            ref_passed = False
            ref_grade = {
                "passed": False,
                "assertions_passed": 0,
                "assertions_total": 0,
                "details": f"Missing reference solution directory: {ref_dir}",
                "exit_code": 1,
            }
            ref_clean = False
        else:
            with tempfile.TemporaryDirectory(prefix=f"verify_ref_{task.task_id}_") as tmp_dir:
                ws = Path(tmp_dir) / "workspace"
                shutil.copytree(
                    task.starter_dir,
                    ws,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                )
                shutil.copy2(task.spec_path, ws / "spec.md")
                for src in ref_dir.iterdir():
                    if src.name == "__pycache__":
                        continue
                    dst = ws / src.name
                    if src.is_dir():
                        if dst.exists():
                            shutil.rmtree(dst)
                        shutil.copytree(
                            src,
                            dst,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                        )
                    else:
                        shutil.copy2(src, dst)
                ref_grade = run_hidden_verify(task, ws, repo_root=repo_root)
                ref_clean, stray = check_final_state_clean(ws)
                ref_passed = bool(ref_grade["passed"]) and ref_grade["exit_code"] == 0 and ref_clean
                if not ref_clean:
                    ref_grade["details"] = f"Reference solution left stray files: {stray}"

        row_ok = starter_failed_as_expected and ref_passed
        if not row_ok:
            all_ok = False
        rows.append(
            {
                "task_id": task.task_id,
                "split": task.split,
                "suite": task.suite,
                "family": task.family,
                "starter_failed": starter_failed_as_expected,
                "starter_assertions": f"{starter_grade['assertions_passed']}/{starter_grade['assertions_total']}",
                "ref_passed": ref_passed,
                "ref_assertions": f"{ref_grade['assertions_passed']}/{ref_grade['assertions_total']}",
                "ref_details": ref_grade.get("details", ""),
                "ok": row_ok,
            }
        )

    return all_ok, rows
