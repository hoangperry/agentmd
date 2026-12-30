# agy-rsi-lab (v0.3)

Bounded Self-Improving Harness (RSI) evaluation lab built for the Antigravity (`agy`) CLI using **Python 3.11+ standard library only** (`dependencies = []`).

## Architecture

- **Locked Mutable Boundary (`src/rsilab/harness.py`):** Meta-evolution may only modify 3 files (`coding_session.md`, `prompt_rules.md`, `tool_wrapper.py`), enforced by path-traversal guards, a `6,000`-character prompt bloat cap, stdlib-only AST inspection (blocking network imports, `eval`/`exec`, `shell=True`), and `py_compile`.
- **44 Frozen Tasks Across 3 Suites (`--suite standard|hard|hard_v2|all`):**
  - **Standard Suite (16 tasks — `tasks/train/` + `tasks/heldout/`, 4 families × 2 train + 2 held-out):**
    - **Spec & Edge Cases:** `t01_semver_sorter`, `t02_cron_next`, `h01_rrule_expander`, `h02_ini_roundtrip`
    - **CLI & Final-State Invariants:** `t03_atomic_ledger`, `t04_json_patch_cli`, `h03_sqlite_migrator`, `h04_csv_pipeline`
    - **Parsing, Hygiene & Security:** `t05_safe_html_json`, `t06_rate_limiter`, `h05_url_canonicalizer`, `h06_log_redactor`
    - **Debugging & Regression-Safe Refactor:** `t07_dag_scheduler`, `t08_diff_applier`, `h07_expr_eval`, `h08_cache_lru_ttl`
  - **Hard Suite (`--suite hard`, 16 tasks — `tasks/hard_train/` + `tasks/hard_heldout/`, 4 families × 2 train + 2 held-out):**
    - **CLI & Final-State Invariants:** `ht01_mini_vcs`, `ht05_wal_kvstore`, `hh01_mini_buildsys`, `hh05_patch_3way`
    - **Debugging & Regression-Safe Refactor:** `ht02_mini_orm`, `ht06_job_queue`, `hh03_csv_sql_engine`, `hh08_event_sourcing`
    - **Spec & Edge Cases:** `ht03_toml_subset`, `ht07_accounting_ledger`, `hh02_mini_http_router`, `hh07_calendar_tz`
    - **Parsing, Hygiene & Security:** `ht04_glob_gitignore`, `ht08_semver_resolver`, `hh04_markdown_ast`, `hh06_template_sandbox`
  - **Hard v2 Suite (`--suite hard_v2`, 28 tasks — 8 `hard_train` + 20 sealed held-out = 4 balanced families × 5 held-out via `tasks/hard_heldout/` + `tasks/hard_heldout_v2/`):**
    - **CLI & Final-State Invariants (+3):** `hh09_backup_snapshot`, `hh10_task_runner_dag`, `hh11_env_secret_vault`
    - **Debugging & Regression-Safe Refactor (+3):** `hh12_btree_index`, `hh13_circuit_breaker`, `hh14_graph_shortest_path`
    - **Spec & Edge Cases (+3):** `hh15_cron_tz_scheduler`, `hh16_decimal_invoice`, `hh17_rate_quota_engine`
    - **Parsing, Hygiene & Security (+3):** `hh18_safe_yaml_subset`, `hh19_url_policy_guard`, `hh20_tar_extract_guard`
- **Pareto Acceptance Gate & Leak Isolation (`src/rsilab/gate.py`):**
  - Hard train-only split isolation (`build_meta_feedback()` and case-insensitive identifier-boundary regex `assert_prior_rounds_train_only()` raise `ValueError` on any held-out leak) and **Zero-Regression Veto** (`1.0 -> <1.0` rejected unconditionally).
  - `--gate-mode pareto` (CLI default) accepts either **accuracy dominance** (`candidate_mean > current_mean`) OR **Pareto efficiency dominance** (`candidate_mean >= current_mean` with `>= --min-efficiency-gain` reduction in train tokens or duration, default `0.15` / `15%`).
  - In `pareto` mode, evolution continues past `train_mean == 1.0` by supplying a train-only `costliest_tasks` leaderboard to Meta-AGY.
  - External `RSILAB_WRAPPER_MARKER` causal activation tracking flags `possible_non_causal_lift` when `tool_wrapper.py` changes without being invoked on newly passing tasks.
- **Meta-AGY Read-Only Hardening & Prompt Provenance (`src/rsilab/evolver.py`):**
  - `META_STATIC_PREFIX` explicitly enforces read-only JSON-only output with no Bash/shell/file-edit tool calls.
  - Bounded `prior_rounds` trailing window (`max_prior_rounds = 6`), full rendered `rounds/round_X/meta_prompt.txt` persistence, and 1 bounded retry (`meta_prompt_retry.txt`, `meta_retry_attempted`, `meta_retry_succeeded`) if `run_meta()` fails with `DRIVER_ERROR` containing `denied_actions`.
- **Statistical Rigor & Reporting (`src/rsilab/stats.py`, `src/rsilab/report.py`):**
  - Pure-stdlib `bootstrap_ci`, `paired_bootstrap_diff_ci`, `math.fsum`-hardened `paired_permutation_pvalue` (exact `2^n` sign-flip enumeration for `n <= 12`, deterministic Monte-Carlo for `n > 12`), non-parametric `cliffs_delta`, and step-down `holm_bonferroni` FWER adjustment.
  - Reports emit 95% CIs, paired p-values, *Human Checklist Tax* (`textbook_baseline` vs `h_0`), *Pareto Gain* (`h_final` vs `textbook_baseline`), and per-split (`train` & `heldout`) token/duration deltas.
- **3-Way Causal Ablation (`src/rsilab/ablation.py`):**
  - Materializes `ablation_tool_only`, `ablation_session_only`, and `ablation_rules_only` from seed + evolved harnesses, supports `--variants` comma-separated subset selection (default all 6), and emits `ablation_summary.json`, `ablation_report.md`, and `ablation_table.csv` enriched with `cliffs_delta` and `p_holm`.
- **Publication LaTeX Tables, Vector SVG Figures & Validator (`src/rsilab/paper_tables.py`, `scripts/validate_latex.py`):**
  - `rsilab paper-tables` aggregates experiment & ablation runs into `paper_tables.md`, `paper_main_results.csv`, `paper_summary.json`, booktabs LaTeX tables under `latex/` (`table1_main.tex`..`table4_ablation.tex`), and pure-stdlib vector SVG charts under `figures/` (`fig1_checklist_tax.svg`, `fig2_causal_ablation.svg`).
  - `scripts/validate_latex.py <tex_path> [--bib <bib_path>] [--summary <paper_summary.json>]` validates balanced braces/environments, text-mode `%`/`_` escaping, `\ref`/`\eqref` resolution, `.bib` citations, and absence of personal paths / `file://` URIs.
- **Bounded Parallelism & Drivers (`src/rsilab/evolver.py`, `src/rsilab/drivers.py`):**
  - `--parallel <1..8>` runs isolated per-attempt temp workspaces, external wrapper markers, and subprocesses via `ThreadPoolExecutor` with deterministic `(task_id, repeat_index)` ordering.
  - Separate `--task-timeout` (default `180s`) and `--meta-timeout` (default `240s`).
  - `AgyDriver` runs sandboxed non-interactive `agy` (`--mode auto` for tasks, `--mode plan` for Meta-AGY, `-p <prompt>` strictly last); `MockDriver` provides deterministic offline E2E runs.

## CLI Commands

- `verify-tasks --suite standard|hard|hard_v2|all`: Verifies starters FAIL and reference solutions PASS (`44/44` on `--suite all`, `28/28` on `--suite hard_v2`).
- `eval`: Evaluates one harness on `--suite standard|hard|hard_v2|all`, `--split train|heldout|all` (optional `--task <id>`, `--repeats`, `--parallel`, `--task-timeout`).
- `evolve`: Runs bounded RSI (`--suite`, `--gate-mode accuracy|pareto`, `--min-efficiency-gain`, `--rounds`, `--repeats`, `--parallel`, `--task-timeout`, `--meta-timeout`, `--max-total-tokens`, `--out`) followed by one sealed held-out evaluation.
- `ablate`: Runs 3-way causal ablation (`--seed-harness`, `--evolved-harness`, `--textbook-harness`, `--suite`, `--variants`, `--split`, `--driver`, `--repeats`, `--parallel`, `--out`).
- `paper-tables`: Aggregates `--exp-dirs ...` and optional `--ablation-dirs ...` into `--out` (emitting MD, CSV, JSON, `latex/*.tex`, and `figures/*.svg`).
- `compare`: Prints the terminal comparison summary from an experiment directory's `summary.json`.

## Quickstart

```sh
# 1. Verify all 44 tasks (16 standard + 16 hard + 12 hard_heldout_v2: all starters fail, all references pass)
PYTHONPATH=src python3 -m rsilab verify-tasks --suite all

# 2. Run the full unit & E2E test suite
PYTHONPATH=src python3 -m unittest discover -s tests -v

# 3. Run offline mock E2E on hard_v2 (8 train + 20 sealed held-out, Pareto gate + ablation + paper tables + LaTeX check)
PYTHONPATH=src python3 -m rsilab evolve \
  --driver mock --suite hard_v2 --gate-mode pareto \
  --rounds 2 --repeats 1 --parallel 2 --out /tmp/rsilab-demo/exp

PYTHONPATH=src python3 -m rsilab ablate \
  --seed-harness harnesses/h0_minimal \
  --evolved-harness /tmp/rsilab-demo/exp/h_final \
  --textbook-harness harnesses/textbook_baseline \
  --suite hard_v2 --split heldout --driver mock \
  --repeats 1 --parallel 2 --out /tmp/rsilab-demo/ablation

PYTHONPATH=src python3 -m rsilab paper-tables \
  --exp-dirs /tmp/rsilab-demo/exp \
  --ablation-dirs /tmp/rsilab-demo/ablation \
  --out /tmp/rsilab-demo/paper

for f in /tmp/rsilab-demo/paper/latex/*.tex; do
  python3 scripts/validate_latex.py "$f" --summary /tmp/rsilab-demo/paper/paper_summary.json
done

# 4. Evaluate a single hard_v2 held-out task with real `agy` CLI
PYTHONPATH=src python3 -m rsilab eval \
  --suite hard_v2 \
  --harness harnesses/h0_minimal \
  --split heldout \
  --task hh09_backup_snapshot \
  --driver agy \
  --exec-model gemini-4-carbon-low \
  --task-timeout 180 \
  --out /tmp/rsilab-smoke
```
