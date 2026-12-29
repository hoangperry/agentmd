# Task: `t07_dag_scheduler` — Priority-Aware Topological DAG Scheduler

Fix and complete the buggy topological DAG scheduler in `dag_scheduler.py` while preserving its public API using Python 3.11+ standard library only.

## Required Public API (`dag_scheduler.py`)

1. `schedule(tasks: dict[str, list[str]], priorities: dict[str, int] | None = None) -> list[str]`:
   - `tasks` maps each `task_id` to a list of dependency `task_id`s that MUST run before it (duplicate dependencies in the list must be deduplicated cleanly).
   - `priorities` maps `task_id -> int` (higher integer = higher priority; unspecified tasks default to `0`).
   - Whenever multiple tasks are ready (all dependencies satisfied), ALWAYS pick the ready task with the **highest priority**, breaking ties by **lexicographically smallest `task_id`**!
   - Must raise `ValueError` if:
     - Any dependency references an unknown task not present as a key in `tasks`.
     - The dependency graph contains a cycle or self-loop (error message must mention `"cycle"`).
   - Must return `[]` for empty `tasks`.

2. `schedule_levels(tasks: dict[str, list[str]], priorities: dict[str, int] | None = None) -> list[list[str]]`:
   - Groups tasks into earliest-possible parallel execution batches:
     - Level 0 contains all tasks with zero dependencies.
     - Level `k` contains all tasks whose dependencies all appear in levels `< k` (and at least one dependency in level `k - 1`).
   - Within each level, tasks MUST be sorted by `(-priority, task_id)`.
   - Must perform the same unknown-dependency and cycle validation (`ValueError`).
   - Returns `[]` for empty `tasks`.

## Constraints
- Python 3.11+ standard library only, no `eval`/`exec`.
- Do not mutate the caller's `tasks` or `priorities` dictionaries.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
