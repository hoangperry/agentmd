# agy-rsi-lab (v0.2)

Bounded Self-Improving Harness (RSI) evaluation lab built for the Antigravity (`agy`) CLI using **Python 3.11+ standard library only** (`dependencies = []`).

## Architecture

- **Locked Mutable Boundary (`src/rsilab/harness.py`):** Meta-evolution may only modify 3 files (`coding_session.md`, `prompt_rules.md`, `tool_wrapper.py`), enforced by path-traversal guards, a `6,000`-character prompt bloat cap, stdlib-only AST inspection (blocking network imports, `eval`/`exec`, `shell=True`), and `py_compile`.
- **32 Frozen Tasks Across 2 Suites (`--suite standard|hard|all`):**
  - **Standard Suite (16 tasks — `tasks/train/` + `tasks/heldout/`, 4 families × 2 train + 2 held-out):**
    - **Spec & Edge Cases:** `t01_semver_sorter`, `t02_cron_next`, `h01_rrule_expander`, `h02_ini_roundtrip`
    - **CLI & Final-State Invariants:** `t03_atomic_ledger`, `t04_json_patch_cli`, `h03_sqlite_migrator`, `h04_csv_pipeline`
    - **Parsing, Hygiene & Security:** `t05_safe_html_json`, `t06_rate_limiter`, `h05_url_canonicalizer`, `h06_log_redactor`
    - **Debugging & Regression-Safe Refactor:** `t07_dag_scheduler`, `t08_diff_applier`, `h07_expr_eval`, `h08_cache_lru_ttl`
  - **Hard Suite (16 multi-file / spec-strict tasks — `tasks/hard_train/` + `tasks/hard_heldout/`, 4 families × 2 train + 2 held-out):**
    - **CLI & Final-State Invariants:** `ht01_mini_vcs`, `ht05_wal_kvstore`, `hh01_mini_buildsys`, `hh05_patch_3way`
    - **Debugging & Regression-Safe Refactor:** `ht02_mini_orm`, `ht06_job_queue`, `hh03_csv_sql_engine`, `hh08_event_sourcing`
    - **Spec & Edge Cases:** `ht03_toml_subset`, `ht07_accounting_ledger`, `hh02_mini_http_router`, `hh07_calendar_tz`
    - **Parsing, Hygiene & Security:** `ht04_glob_gitignore`, `ht08_semver_resolver`, `hh04_markdown_ast`, `hh06_template_sandbox`
- **Pareto Acceptance Gate (`src/rsilab/gate.py`):**
  - Hard train-only split isolation (`build_meta_feedback()` raises `ValueError` on any held-out leak) and **Zero-Regression Veto** (`1.0 -> <1.0` rejected unconditionally).
  - `--gate-mode pareto` (CLI default) accepts either **accuracy dominance** (`candidate_mean > current_mean`) OR **Pareto efficiency dominance** (`candidate_mean >= current_mean` with `>= --min-efficiency-gain` reduction in train tokens or duration, default `0.15` / `15%`).
  - In `pareto` mode, evolution continues past `train_mean == 1.0` by supplying a train-only `costliest_tasks` leaderboard to Meta-AGY.
  - External `RSILAB_WRAPPER_MARKER` causal activation tracking flags `possible_non_causal_lift` when `tool_wrapper.py` changes without being invoked on newly passing tasks.
- **Statistical Rigor & Reporting (`src/rsilab/stats.py`, `src/rsilab/report.py`):**
  - Pure-stdlib `bootstrap_ci`, `paired_bootstrap_diff_ci`, and `paired_permutation_pvalue` (exact `2^n` sign-flip enumeration for `n <= 12`, deterministic Monte-Carlo for `n > 12`).
  - Reports emit 95% CIs, paired p-values, *Human Checklist Tax* (`textbook_baseline` vs `h_0`), *Pareto Gain* (`h_final` vs `textbook_baseline`), and per-split (`train` & `heldout`) token/duration deltas.
- **3-Way Causal Ablation (`src/rsilab/ablation.py`):**
  - Materializes `ablation_tool_only`, `ablation_session_only`, and `ablation_rules_only` from seed + evolved harnesses, evaluates all 6 harnesses (`seed`, `textbook_baseline`, 3 single-surface ablations, `evolved`), and emits `ablation_summary.json`, `ablation_report.md`, and `ablation_table.csv`.
- **Multi-Model Paper Tables (`src/rsilab/paper_tables.py`):**
  - Aggregates one or more `summary.json` and `ablation_summary.json` runs into publication-ready `paper_tables.md`, `paper_main_results.csv`, and `paper_summary.json`.
- **Bounded Parallelism & Drivers (`src/rsilab/evolver.py`, `src/rsilab/drivers.py`):**
  - `--parallel <1..8>` runs isolated per-attempt temp workspaces, external wrapper markers, and subprocesses via `ThreadPoolExecutor` with deterministic `(task_id, repeat_index)` ordering.
  - Separate `--task-timeout` (default `180s`) and `--meta-timeout` (default `240s`).
  - `AgyDriver` runs sandboxed non-interactive `agy` (`--mode auto` for tasks, `--mode plan` for Meta-AGY, `-p <prompt>` strictly last); `MockDriver` provides deterministic offline E2E runs.

## CLI Commands

- `verify-tasks --suite standard|hard|all`: Verifies starters FAIL and reference solutions PASS (`32/32` on `--suite all`).
- `eval`: Evaluates one harness on `--suite standard|hard|all`, `--split train|heldout|all` (optional `--task <id>`, `--repeats`, `--parallel`, `--task-timeout`).
- `evolve`: Runs bounded RSI (`--suite`, `--gate-mode accuracy|pareto`, `--min-efficiency-gain`, `--rounds`, `--repeats`, `--parallel`, `--task-timeout`, `--meta-timeout`, `--max-total-tokens`, `--out`) followed by one sealed held-out evaluation.
- `ablate`: Runs 3-way causal ablation (`--seed-harness`, `--evolved-harness`, `--textbook-harness`, `--suite`, `--split`, `--driver`, `--repeats`, `--parallel`, `--out`).
- `paper-tables`: Aggregates `--exp-dirs ...` and optional `--ablation-dirs ...` into `--out`.
- `compare`: Prints the terminal comparison summary from an experiment directory's `summary.json`.

## Quickstart

```sh
# 1. Verify all 32 tasks (16 standard + 16 hard: all starters fail, all references pass)
PYTHONPATH=src python3 -m rsilab verify-tasks --suite all

# 2. Run the full unit & E2E test suite
PYTHONPATH=src python3 -m unittest discover -s tests -v

# 3. Run offline mock E2E on the 16-task hard suite (Pareto gate + ablation + paper tables)
PYTHONPATH=src python3 -m rsilab evolve \
  --driver mock --suite hard --gate-mode pareto \
  --rounds 3 --repeats 2 --parallel 2 --out /tmp/rsilab-demo/exp

PYTHONPATH=src python3 -m rsilab ablate \
  --seed-harness harnesses/h0_minimal \
  --evolved-harness /tmp/rsilab-demo/exp/h_final \
  --textbook-harness harnesses/textbook_baseline \
  --suite hard --split heldout --driver mock \
  --repeats 2 --parallel 2 --out /tmp/rsilab-demo/ablation

PYTHONPATH=src python3 -m rsilab paper-tables \
  --exp-dirs /tmp/rsilab-demo/exp \
  --ablation-dirs /tmp/rsilab-demo/ablation \
  --out /tmp/rsilab-demo/paper

# 4. Evaluate a single hard task with real `agy` CLI
PYTHONPATH=src python3 -m rsilab eval \
  --suite hard \
  --harness harnesses/h0_minimal \
  --split train \
  --task ht01_mini_vcs \
  --driver agy \
  --exec-model gemini-4-carbon-low \
  --task-timeout 180 \
  --out /tmp/rsilab-smoke

# 5. Run live bounded Pareto RSI experiment with real `agy` CLI
PYTHONPATH=src python3 -m rsilab evolve \
  --suite hard \
  --gate-mode pareto \
  --min-efficiency-gain 0.15 \
  --driver agy \
  --exec-model gemini-4-carbon-low \
  --meta-model gemini-4-neon-high \
  --rounds 3 \
  --repeats 2 \
  --parallel 2 \
  --task-timeout 180 \
  --meta-timeout 240 \
  --max-total-tokens 1500000 \
  --out runs/live_hard_exp
```
