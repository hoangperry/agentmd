# agy-rsi-lab & `agentmd` (v0.4.0)

Neutral, **Python 3.11+ standard-library-only** (`dependencies = []`, zero `shell=True`) toolkit for auditing, causally pruning, and compiling `AGENTS.md` / `CLAUDE.md` coding-agent instruction files across any CLI (`claude`, `codex`, `opencode`, `agy`, `gemini`, `custom`, `mock`), built on top of the 44-task `rsilab` bounded self-improving harness research lab.

---

## `agentmd` Community Quickstart

Verbose human checklists often impose a **Checklist Tax**—inflating token spend, latency, and run-to-run variance without improving pass rate. `agentmd` measures that tax on your own repository tasks, prunes dead-weight/tax sections with a Zero-Regression confirmation gate, and compiles concise turn-budgeted instructions.

### Supported Drivers
Check installed CLIs locally with zero network calls:
```sh
PYTHONPATH=src python3 -m rsilab.agentmd_cli drivers
# Or after `pip install -e . --no-build-isolation`:
agentmd drivers --json
```
Supported drivers: `agy`, `claude`, `codex`, `opencode`, `gemini`, `custom` (`--driver-cmd` split via `shlex.split`, strictly `shell=False`), and `mock` (deterministic Markdown-aware offline simulator).

### 1. Scaffold & Verify Real-Repo Tasks (`init` / `verify-tasks`)
```sh
# Auto-detect AGENTS.md / CLAUDE.md and test runner, scaffolding 3 tasks from git history
agentmd init --repo . --from-git 3

# Validate schema 1.0, path-traversal guards, refs, and verify_cmd (list[str], never shell strings)
agentmd verify-tasks --tasks .agentmd/tasks.json --dry-run
```

### 2. Audit for Checklist Tax (`audit`)
Runs paired task-level evaluation of a minimal 2-line `seed` baseline vs your current `AGENTS.md`/`CLAUDE.md` (and optionally a built-in turn-budget protocol), collapsing repeats into per-task means before 95% bootstrap CI and paired permutation testing:
```sh
agentmd audit \
  --tasks .agentmd/tasks.json \
  --driver mock \
  --compare-turn-budget \
  --repeats 2 --parallel 2 \
  --out /tmp/agentmd-audit
```
Outputs `audit_report.json`, `audit_report.md`, and a clear verdict (`WIN`, `TOKEN_TAX`, `LATENCY_TAX`, `DOUBLE_TAX`, `REGRESSION`, or `NEUTRAL`) with 95% CI width reduction %.

### 3. Causally Prune Sections (`prune`)
Splits Markdown with a fenced-code-block-aware parser (triple backticks and tildes never split sections), classifies each section (`KEEP_CRITICAL`, `KEEP_PINNED`, `PRUNE_TAX`, `PRUNE_DEAD_WEIGHT`), runs a **mandatory Zero-Regression confirmation pass**, and performs greedy interaction restore on multi-section dependencies (falling back cleanly to the full document if regressions remain):
```sh
agentmd prune \
  --tasks .agentmd/tasks.json \
  --driver mock \
  --strategy leave-one-out \
  --max-restore 2 \
  --out /tmp/agentmd-prune/AGENTS.pruned.md
```
> **Safety Guarantee:** Source repositories are **never** mutated during `audit`, `prune`, or `compile`—every attempt runs inside an isolated temp snapshot (`git archive` with manual entry/symlink validation or safe copytree fallback) with peer instruction files stripped. `prune` never overwrites the source file unless `--in-place` is explicitly set **and** the mandatory confirmation pass finishes with `0` regressions.

### 4. Bounded Offline Compile (`compile`)
Runs steered train-only evolution (`6,000`-char bloat cap, strict held-out task ID leak guard, Pareto Zero-Regression Gate), automatically prunes the winning candidate on `train`, and runs a single final verification on any sealed `heldout` tasks:
```sh
agentmd compile \
  --tasks .agentmd/tasks.json \
  --driver mock \
  --rounds 2 --repeats 1 --parallel 2 \
  --out /tmp/agentmd-compile
```

### 5. Drop-in Turn-Budget Packs (`pack`)
Concise (`< 2.5 KB`), repo-agnostic protocols grounded in our 40.89M-token empirical findings (4–6 turn budget, single-turn parallel intake, batched 1–2 turn edits, in-process one-shot verification, stop-when-green):
```sh
agentmd pack --list
agentmd pack --show turn-budget-core
agentmd pack --export turn-budget-agents --out ./AGENTS.md
```

---

## `rsilab` Research Lab & Paper Reproduction (`paper/`)

All `rsilab` v0.3 benchmark suites, tests, and paper reproduction pipelines remain 100% backward compatible.

### Architecture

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
  - External `RSILAB_WRAPPER_MARKER` causal activation tracking flags `possible_non_causal_lift` when `tool_wrapper.py` changes without being invoked on newly passing tasks.
- **Statistical Rigor & Reporting (`src/rsilab/stats.py`, `src/rsilab/report.py`, `src/rsilab/ablation.py`, `src/rsilab/paper_tables.py`):**
  - Pure-stdlib `bootstrap_ci`, `paired_bootstrap_diff_ci`, `math.fsum`-hardened `paired_permutation_pvalue`, `cliffs_delta`, and `holm_bonferroni`.
  - 3-way causal ablation (`rsilab ablate`), booktabs LaTeX tables & vector SVG figures (`rsilab paper-tables`), and `scripts/validate_latex.py`.

### `rsilab` Quickstart

```sh
# 1. Verify all 44 frozen tasks (starters fail, reference solutions pass)
PYTHONPATH=src python3 -m rsilab verify-tasks --suite all

# 2. Run the full unit & E2E test suite
PYTHONPATH=src python3 -m unittest discover -s tests -v

# 3. Run offline mock E2E on hard_v2 (8 train + 20 sealed held-out, Pareto gate + ablation + paper tables)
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
```

## License

MIT License — see [LICENSE](LICENSE).
