# agy-rsi-lab

Bounded Self-Improving Harness (RSI) evaluation lab built for the Antigravity (`agy`) CLI using **Python 3.11+ standard library only** (`dependencies = []`).

## Architecture

- **Locked Mutable Boundary (`src/rsilab/harness.py`):** Meta-evolution may only modify 3 files (`coding_session.md`, `prompt_rules.md`, `tool_wrapper.py`), enforced by path-traversal guards, a `6,000`-character prompt bloat cap, stdlib-only AST inspection (blocking network imports, `eval`/`exec`, `shell=True`), and `py_compile`.
- **16 Frozen Tasks (`tasks/train/` + `tasks/heldout/`):** 4 balanced families (`2 train + 2 held-out` each):
  - **Family A — Spec & Edge Cases:** `t01_semver_sorter`, `t02_cron_next`, `h01_rrule_expander`, `h02_ini_roundtrip`
  - **Family B — CLI & Final-State Invariants:** `t03_atomic_ledger`, `t04_json_patch_cli`, `h03_sqlite_migrator`, `h04_csv_pipeline`
  - **Family C — Parsing, Hygiene & Security:** `t05_safe_html_json`, `t06_rate_limiter`, `h05_url_canonicalizer`, `h06_log_redactor`
  - **Family D — Debugging & Regression-Safe Refactor:** `t07_dag_scheduler`, `t08_diff_applier`, `h07_expr_eval`, `h08_cache_lru_ttl`
- **Locked Acceptance Gate (`src/rsilab/gate.py`):** Hard train-only split isolation (`build_meta_feedback()` raises `ValueError` on any held-out leak), strict mean lift + zero-regression veto (`1.0 -> <1.0` rejected), and external `RSILAB_WRAPPER_MARKER` causal activation tracking.
- **Built-in Baselines (`harnesses/`):** `h0_minimal` (2-line seed + no-op wrapper) vs `textbook_baseline` (Agent Anchor rules + One-Shot Pre-Finish Spec Audit + Final-State Contract wrapper) vs bounded 3-round evolved `h_final`.
- **Drivers (`src/rsilab/drivers.py`):**
  - `AgyDriver`: invokes `agy --sandbox --disable-slash-commands --mode auto --output-format json --model <model> --print-timeout <sec>s -p <prompt>` for task execution (`run_task`) and `--mode plan` for read-only Meta-AGY patch generation (`run_meta`), with `-p <prompt>` strictly last. Normalizes `denied_actions` and non-`SUCCESS` exits to `DRIVER_ERROR` and `finished_reason == "print_timeout"` to `TIMEOUT`.
  - `MockDriver`: deterministic offline driver for `<1s` 3-round RSI E2E testing.
- **Bounded Evolver & Reporting (`src/rsilab/evolver.py`, `src/rsilab/report.py`):** Runs up to `--rounds` train-only evolution rounds under a hard `--max-total-tokens` circuit breaker, evaluates `h_0`, `textbook_baseline`, and `h_final` once on the sealed `heldout` split at the end, and writes `summary.json`, `report.md`, `h_final/`, and per-round diffs/decisions under `--out`.

## CLI Commands

- `verify-tasks`: Runs all 16 starters (must FAIL) and all 16 reference solutions under `tests/reference_solutions/` (must PASS); exits `0` only if `16/16` are valid.
- `eval`: Evaluates one harness on `train`, `heldout`, or `all` (optionally filtered by `--task <id>`) using `--driver agy|mock`.
- `evolve`: Runs the bounded RSI loop (`--rounds`, `--repeats`, `--exec-model`, `--meta-model`, `--task-timeout`, `--max-total-tokens`, `--out`) followed by one sealed held-out comparison.
- `compare`: Renders the comparison table from an experiment directory's `summary.json`.

## Quickstart

```sh
# 1. Verify all 16 tasks (all starters fail, all reference solutions pass)
PYTHONPATH=src python3 -m rsilab verify-tasks

# 2. Run unit & E2E tests
PYTHONPATH=src python3 -m unittest discover -s tests -v

# 3. Run offline 3-round RSI E2E experiment
PYTHONPATH=src python3 -m rsilab evolve --driver mock --rounds 3 --out runs/mock_e2e
PYTHONPATH=src python3 -m rsilab compare --exp-dir runs/mock_e2e

# 4. Evaluate a single task with real `agy` CLI
PYTHONPATH=src python3 -m rsilab eval \
  --harness harnesses/textbook_baseline \
  --split train \
  --task t01_semver_sorter \
  --driver agy \
  --exec-model gemini-4-carbon-low \
  --task-timeout 150 \
  --out runs/agy_smoke

# 5. Run live 3-round RSI experiment with real `agy` CLI
PYTHONPATH=src python3 -m rsilab evolve \
  --driver agy \
  --exec-model gemini-4-carbon-low \
  --meta-model gemini-4-neon-high \
  --rounds 3 \
  --repeats 1 \
  --task-timeout 150 \
  --max-total-tokens 1500000 \
  --out runs/live_exp
```
