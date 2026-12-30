# Task: `hh10_task_runner_dag` — Topological & Parallel DAG Task Runner CLI

Implement a 3-file topological/parallel DAG task runner CLI (`dag.py`, `runner.py`, `cli.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `dag.py`
- `class TaskConfigError(ValueError): pass`
- `class CycleError(ValueError): pass`
- `expand_vars(template: str, variables: Mapping[str, str], *, max_depth: int = 10) -> str`:
  - Expands `${VAR}` tokens using `variables`.
  - Supports escaped `$${LITERAL}` -> literal `${LITERAL}` (NOT expanded!).
  - Supports nested/transitive variable values up to `max_depth` rounds; if expansion exceeds `max_depth` (circular variable reference), raise `TaskConfigError`.
  - If any referenced `${VAR}` is missing from `variables`, raise `TaskConfigError`.
- `load_pipeline(config_path: Path, overrides: Mapping[str, str] | None = None) -> dict[str, Any]`:
  - Loads JSON pipeline file of the form:
    ```json
    {
      "vars": {"OUT": "build"},
      "tasks": {
        "compile": {
          "deps": [],
          "inputs": ["src/a.txt"],
          "outputs": ["${OUT}/a.out"],
          "command": ["python3", "-c", "..."]
        }
      }
    }
    ```
  - Merges `overrides` on top of `vars`.
  - Expands `${VAR}` across every task's `inputs`, `outputs`, and `command` list elements.
  - Validates every dependency in `deps` exists in `tasks` (else `TaskConfigError`) and every `command` is a non-empty list of strings (else `TaskConfigError`).
  - Returns `{"vars": merged_vars, "tasks": expanded_tasks}`.
- `topological_levels(tasks: Mapping[str, Any], targets: Sequence[str] | None = None) -> list[list[str]]`:
  - If `targets` is provided (non-empty), restrict execution graph to the transitive closure of `targets` (raising `TaskConfigError` if any target is unknown).
  - Compute Kahn's topological execution waves (`level 0` has in-degree 0, `level k` depends only on levels `< k`).
  - Each level list MUST be sorted lexicographically for deterministic ordering.
  - If a cycle exists in the active graph, raise `CycleError`.

### 2. `runner.py`
- `run_pipeline(pipeline: dict[str, Any], *, workdir: Path, cache_dir: Path, targets: Sequence[str] | None = None, jobs: int = 1, dry_run: bool = False, force: bool = False) -> dict[str, Any]`:
  - Validates `jobs >= 1` (else `ValueError`) and computes `levels = topological_levels(pipeline["tasks"], targets)`.
  - Loads persistent cache from `cache_dir / "runner_cache.json"` (if present).
  - For each task in level order:
    - Computes deterministic task fingerprint = SHA-256 of canonical JSON containing:
      - `task_name`, `command` (list of strings), sorted `inputs` with their current file SHA-256 (or `"<missing>"` if absent), and sorted `deps` with their computed fingerprints.
    - Checks whether task is up-to-date: `not force`, task has a matching cached `fingerprint`, AND every declared `output` path (relative to `workdir`) exists on disk AND its current SHA-256 matches the cached `outputs_sha256` (tasks with empty `outputs` are still cache-eligible if fingerprint matches!).
    - **Dry-run mode (`dry_run=True`)**: does NOT run any subprocess, does NOT create/modify outputs or cache; records status `"would_skip"` if up-to-date else `"would_run"`, and returns `{"ok": True, "dry_run": True, "levels": levels, "tasks": ...}`.
    - **Execution mode (`dry_run=False`)**:
      - If any dependency of task failed or was blocked, mark task `"blocked"` (`exit_code=None`) and DO NOT execute it!
      - If up-to-date, mark task `"skipped"` (`exit_code=0`) without running its command.
      - Otherwise execute tasks in the current level in parallel with `ThreadPoolExecutor(max_workers=jobs)` using `subprocess.run(cmd, cwd=workdir, shell=False, capture_output=True, text=True)`.
      - If command exits `0`, mark `"ran"` (`exit_code=0`), record its new fingerprint and output file SHA-256 hashes in the cache.
      - If command exits non-zero, mark `"failed"` (`exit_code=proc.returncode`), do NOT cache it, and propagate failure so all downstream dependents become `"blocked"`.
  - Saves updated `cache_dir / "runner_cache.json"` **atomically** (temp file in `cache_dir` + flush + `os.fsync` + `os.replace`, zero stray `.tmp`/`.bak`/`.journal`/`.orig` files!).
  - Returns `{"ok": bool (True iff zero tasks failed/blocked), "dry_run": bool, "levels": levels, "tasks": {name: {"status": ..., "exit_code": ...}}}`.

### 3. `cli.py`
`python3 cli.py --config <file> [--workdir <dir>] [--cache-dir <dir>] [--target <name> ...] [--var KEY=VAL ...] [--jobs 1] [--dry-run] [--force]`
- Prints compact JSON result to stdout.
- Exit codes:
  - `0`: all tasks ran/skipped (or `--dry-run` valid).
  - `1`: one or more tasks failed.
  - `2`: invalid CLI args, missing config file, `TaskConfigError`, or `CycleError`.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`; `subprocess.run` MUST use `shell=False`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
