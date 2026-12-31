# `agentmd` (`agy-rsi-lab` v0.4.0)

**Zero-Dependency Multi-CLI Auditor, Causal Section Pruner & Offline Compiler for `AGENTS.md` / `CLAUDE.md`.**

Verbose human checklists in `AGENTS.md` or `CLAUDE.md` often impose a **Checklist Tax**—inflating token spend, wall-clock latency, and run-to-run variance without improving task pass rates. `agentmd` measures that tax on your own repository tasks, causally prunes dead-weight and tax sections behind a mandatory Zero-Regression confirmation gate, and compiles concise turn-budgeted instructions—using **Python 3.11+ standard library only** (`dependencies = []`, zero `shell=True`).

Repository: [`https://github.com/hoangperry/agentmd`](https://github.com/hoangperry/agentmd)

---

## 3-Second Offline Demo (Zero API Keys)

Try `agentmd` immediately using the self-contained demo project in [`examples/quickstart/`](examples/quickstart/) and the built-in deterministic `--driver mock` simulator (runs in `< 1s` offline without mutating the repo):

```sh
git clone https://github.com/hoangperry/agentmd.git
cd agentmd

# 1. Verify the quickstart manifest and real unittest commands (4/4 PASS)
PYTHONPATH=src python3 -m rsilab.agentmd_cli verify-tasks \
  --tasks examples/quickstart/tasks.json

# 2. Audit AGENTS.md vs minimal seed baseline and built-in turn-budget pack
PYTHONPATH=src python3 -m rsilab.agentmd_cli audit \
  --tasks examples/quickstart/tasks.json \
  --driver mock --compare-turn-budget \
  --out /tmp/agentmd-quickstart-check/audit

# 3. Causally prune dead-weight and Checklist-Tax sections (leave-one-out)
PYTHONPATH=src python3 -m rsilab.agentmd_cli prune \
  --tasks examples/quickstart/tasks.json \
  --driver mock \
  --out /tmp/agentmd-quickstart-check/prune
```

Expected offline quickstart output:
- `audit` classifies the bloated quickstart `AGENTS.md` as **`DOUBLE_TAX`** (`+0.0pp` accuracy, `+70.0%` tokens, `+80.7%` duration vs `seed`), while `turn_budget` cuts `-27.6%` tokens and `-30.8%` duration vs `current`.
- `prune` keeps `s01_core_invariants` (`KEEP_CRITICAL`, `+66.7pp` accuracy effect), prunes `s02_exhaustive_pre_edit_audit_checkl` (`PRUNE_TAX`, `-36.5%` tokens, `-40.3%` duration) and `s03_misc_notes` (`PRUNE_DEAD_WEIGHT`), shrinks `1,002 -> 297` chars (`-70.4%`), and passes mandatory confirmation (`100.0% -> 100.0%`, `0` regressions).

---

## Real-World Live Trial (`tech-sentiment-radar`)

To validate `agentmd` end-to-end on real Python code and real `unittest` verification commands (strictly read-only against the source repo; SHA-256 tree hash verified identical before and after), we ran a small-sample live trial against 4 isolated bug-fix tasks (`r01_scoring_cjk_snippet`, `r02_render_stars_script_escape`, `r03_hn_exact_match_query`, `r04_hf_papers_sort_and_url`) on `tech-sentiment-radar` with a 4-section bloated `AGENTS.md` (`3,328` chars) containing real repo invariants, a 4–6 turn budget section, a 6-step sequential human audit checklist (`1,522` chars), and generic boilerplate (`886` chars).

> **Trial scope note:** Small-sample validation (`n=4` tasks × 1 repeat on `agy` / `gemini-4-hydrogen-low`; `n=2` tasks × 1 repeat on `codex` default model; all 16/16 audit attempts and 24/24 prune attempts exited cleanly with `0` timeouts or driver errors). Paired permutation `p`-values at `n=2..4` are underpowered by design; treat these numbers as live harness smoke/directional evidence alongside our `40.89M`-token workshop study below.

### 1. Live `agentmd audit` Results (`agy` & `codex`)

| CLI / Model | Tasks | Variant | Chars | Pass Rate | Tokens / Task (Total) | Duration s / Task (Total) | Delta vs `seed` |
| --- | :---: | --- | ---: | ---: | ---: | ---: | --- |
| `agy` (`gemini-4-hydrogen-low`) | 4 | `seed` | 127 | 100.0% (4/4) | 36,684 (146,735) | 31.408s (125.632s) | baseline |
| `agy` (`gemini-4-hydrogen-low`) | 4 | `current` (bloated) | 3,328 | 100.0% (4/4) | 31,619 (126,475) | 14.015s (56.059s) | `-13.8%` tok, `-55.4%` dur |
| `agy` (`gemini-4-hydrogen-low`) | 4 | `turn_budget` pack | 1,486 | 100.0% (4/4) | **22,630 (90,522)** | 14.450s (57.798s) | **`-38.3%` tok**, `-54.0%` dur |
| `codex` (default) | 2 | `seed` | 127 | 100.0% (2/2) | 909,962 (1,819,924) | 46.975s (93.950s) | baseline |
| `codex` (default) | 2 | `current` (bloated) | 3,328 | 100.0% (2/2) | 917,348 (1,834,696) | 35.227s (70.455s) | `+0.8%` tok, `-25.0%` dur |

Key live observations:
- On `agy`, replacing the bloated 3,328-char `current` file with the lean 1,486-char `turn-budget-core` pack cut another **`-28.4%` tokens** (`126,475 -> 90,522`) and narrowed duration 95% CI width by **`+67.1%`** (`+91.4%` vs `seed`) while keeping `4/4` (`100.0%`) pass rate.
- On `codex`, `current` cut wall-clock latency by `-25.0%` (`93.95s -> 70.46s`) at `2/2` (`100.0%`) pass rate, while token usage remained flat (`+0.8%`, with wide per-task spread across the two tasks: `1,115,129` vs `719,567` tokens).

### 2. Live `agentmd prune --strategy leave-one-out` Results (`agy`, `n=4`)

| Section Slug | Chars | Classification | Acc Effect | Token Effect When Removed | Duration Effect When Removed |
| --- | ---: | --- | ---: | ---: | ---: |
| `s00_preamble` | 43 | `KEEP_PINNED` | +0.0pp | +0.0% | +0.0% |
| `s01_repo_invariants` | 459 | `PRUNE_TAX` | +0.0pp | `-10.8%` | `-7.5%` |
| `s02_turn_budget` | 418 | `PRUNE_DEAD_WEIGHT` | +0.0pp | **`+27.6%`** *(worse without it!)* | **`+56.0%`** *(worse without it!)* |
| `s03_sequential_audit_checklist` | 1,522 | `PRUNE_TAX` | +0.0pp | **`-16.1%`** *(biggest tax)* | **`-16.4%`** *(biggest tax)* |
| `s04_generic_boilerplate` | 886 | `PRUNE_DEAD_WEIGHT` | +0.0pp | `+16.8%` | `+8.0%` |

- **Causal attribution insight:** Leave-one-out directly isolated `s03_sequential_audit_checklist` as the highest-overhead section (removing it alone saved `-16.1%` tokens and `-16.4%` duration) while showing that removing `s02_turn_budget` alone caused tokens to jump `+27.6%` and duration to jump `+56.0%`.
- **Confirmation gate:** Because all 4 tasks passed at `100.0%` even with only the preamble remaining, default accuracy-only pruning shrunk `3,328 -> 43` chars (`-98.7%`) with `0` accuracy regressions (`full=100.0%`, `final=100.0%`, `restores=0`, `in_place_written=False`), while confirmation tokens/duration rose (`80,277 -> 92,290` tokens, `+15.0%`; `58.20s -> 83.91s`, `+44.2%`) after dropping `s02_turn_budget`. Inspecting the per-section table lets you pin efficiency-positive sections via `--keep-section s02_turn_budget` or export a lean turn-budget pack directly.

Excerpt of `/tmp/agentmd-real-trial/prune-agy/pruned.diff`:
```diff
--- a/AGENTS.md
+++ b/AGENTS.md
@@ -1,29 +1,2 @@
 # tech-sentiment-radar Agent Instructions
 
-## Repo Invariants
-...
-## Sequential Audit Checklist
-Before making any change, you MUST strictly follow this 6-step sequential human quality audit protocol...
-## Generic Boilerplate
-Software engineering best practices emphasize writing clean, readable, maintainable...
```

---

## Real-Repo Quickstart

Install locally (or run directly via `PYTHONPATH=src python3 -m rsilab.agentmd_cli`):

```sh
pip install -e . --no-build-isolation
agentmd --version
```

### 1. Check Installed Drivers (`drivers`)
```sh
agentmd drivers
agentmd drivers --json
```

### 2. Scaffold & Validate Repository Tasks (`init` / `verify-tasks`)
```sh
# Auto-detect AGENTS.md / CLAUDE.md and test runner, scaffolding 3 tasks from git history
agentmd init --repo . --from-git 3

# Validate Schema 1.0, path-traversal guards, refs, and list[str] verify_cmd
agentmd verify-tasks --tasks .agentmd/tasks.json --dry-run
```

### 3. Audit for Checklist Tax (`audit`)
Runs paired task-level evaluation of a minimal 2-line `seed` baseline vs your current `AGENTS.md` / `CLAUDE.md` (and optionally a built-in turn-budget pack), collapsing repeats into per-task means before 95% bootstrap CI, paired permutation testing, Cliff's delta, and Holm-Bonferroni correction:
```sh
agentmd audit \
  --tasks .agentmd/tasks.json \
  --driver codex \
  --compare-turn-budget \
  --repeats 2 --parallel 2 \
  --out /tmp/agentmd-audit
```
Outputs `audit_report.json`, `audit_report.md`, `raw_results.json`, and a clear verdict (`WIN`, `TOKEN_TAX`, `LATENCY_TAX`, `DOUBLE_TAX`, `REGRESSION`, or `NEUTRAL`).

### 4. Causally Prune Sections (`prune`)
Splits Markdown with a fenced-code-block-aware parser (triple backticks and tildes never split sections), classifies sections (`KEEP_CRITICAL`, `KEEP_PINNED`, `PRUNE_TAX`, `PRUNE_DEAD_WEIGHT`), runs a **mandatory Zero-Regression confirmation pass**, and performs greedy interaction restore on multi-section dependencies (falling back cleanly to the full document if regressions remain):
```sh
agentmd prune \
  --tasks .agentmd/tasks.json \
  --driver agy \
  --strategy leave-one-out \
  --keep-section s01_repo_invariants \
  --max-restore 2 \
  --out /tmp/agentmd-prune/AGENTS.pruned.md
```

### 5. Bounded Offline Compile (`compile`)
Runs steered train-only evolution (`6,000`-char bloat cap, strict held-out task ID leak guard, Pareto Zero-Regression Gate), automatically prunes the winning candidate on `train`, and runs a single final verification on sealed `heldout` tasks:
```sh
agentmd compile \
  --tasks .agentmd/tasks.json \
  --driver claude \
  --rounds 2 --repeats 1 --parallel 2 \
  --out /tmp/agentmd-compile
```

### 6. Drop-in Turn-Budget Packs (`pack`)
Concise (`< 2.5 KB`), repo-agnostic protocols grounded in our `40.89M`-token workshop findings (4–6 turn budget, single-turn parallel intake, batched 1–2 turn edits, one-shot targeted verification, stop-when-green):
```sh
agentmd pack --list
agentmd pack --show turn-budget-core
agentmd pack --export turn-budget-agents --out ./AGENTS.md
```

---

## Multi-CLI Support Matrix

| Driver | CLI Invocation (strictly `shell=False`) | Telemetry Parsed | Validation Status |
| --- | --- | --- | --- |
| `agy` | `agy -p --sandbox --output-format json` | Tokens, cache reads, thinking, turns, duration | **Live-tested** (`audit` + `prune` on `tech-sentiment-radar` & `40.89M`-token study) + unit-tested |
| `codex` | `codex exec --json --ephemeral --sandbox ... --ignore-user-config --ignore-rules -` | Input/output/cached tokens, turns, duration | **Live-tested** (`audit` on `tech-sentiment-radar`) + unit-tested |
| `claude` | `claude -p --output-format json --no-session-persistence --disable-slash-commands --safe-mode` | Tokens, cache reads, thinking, turns, duration, USD cost | Unit-tested (command builder, JSON parser, `--safe-mode` default, denied-action retry) |
| `opencode` | `opencode run --format json --archived` | Tokens, cache reads, reasoning, turns, USD cost | Unit-tested (command builder, stream/flat JSON parsers) |
| `gemini` | `gemini -p --output-format json` | Prompt/candidate/thought/cached tokens, requests, latency | Unit-tested (command builder, JSON parser, missing-binary error path) |
| `custom` | User `--driver-cmd` split via `shlex.split` (`shell=False`) | Optional JSON telemetry or graceful `tokens_available=False` fallback | Unit-tested (JSON + plain-text subprocesses) |
| `mock` | Built-in Markdown-aware offline simulator | Deterministic synthetic tokens, duration, pass/fail | Unit-tested & E2E quickstart |

---

## `40.89M`-Token Empirical Study & `rsilab` Reproduction (`paper/`)

`agentmd` grew out of **`rsilab`** and our empirical workshop study (`paper/main.tex`, v1.1):

> **Turn-Budget Compression Dominates Self-Improving Coding Harnesses: Multi-Tier Causal Evidence and the Two Faces of the Human Checklist Tax**

Across **40.89M clean tokens**, **5 live evolutions**, and **656 evaluation runs** spanning **5 models across 2 model families** (including Claude Sonnet 5.5 cross-family transfer) on 44 frozen Python benchmark tasks (`standard`, `hard`, `hard_v2`), we found that:
1. Verbose human checklists impose a measurable **Checklist Tax**—inflating tokens, latency, and variance without raising pass rates.
2. Concise **turn-budgeted harnesses** (parallel intake, batched edits, single targeted verification, stop-when-green) preserve or improve accuracy while cutting token spend and compressing tail latency variance—and transfer across model families.

### Benchmark Architecture (`rsilab`)
- **Locked Mutable Boundary (`src/rsilab/harness.py`):** Meta-evolution may only edit 3 files (`coding_session.md`, `prompt_rules.md`, `tool_wrapper.py`), enforced by path-traversal guards, a `6,000`-char bloat cap, stdlib-only AST inspection (blocking network imports, `eval`/`exec`, `shell=True`), and `py_compile`.
- **44 Frozen Tasks Across 3 Suites (`--suite standard|hard|hard_v2|all`):**
  - `standard` (16 tasks: 8 `tasks/train/` + 8 `tasks/heldout/`)
  - `hard` (16 tasks: 8 `tasks/hard_train/` + 8 `tasks/hard_heldout/`)
  - `hard_v2` (28 tasks: 8 `tasks/hard_train/` + 20 sealed held-out across 4 balanced families via `tasks/hard_heldout/` + `tasks/hard_heldout_v2/`)
- **Pareto Zero-Regression Gate & Leak Isolation (`src/rsilab/gate.py`):** Rejects any `1.0 -> <1.0` task regression unconditionally, blocks any held-out task ID leak into meta-prompts, and accepts either accuracy dominance or `>= 15%` efficiency dominance at non-regressing accuracy.
- **Statistical & Paper Tooling (`src/rsilab/stats.py`, `paper/`, `scripts/`):** Pure-stdlib `bootstrap_ci`, `paired_bootstrap_diff_ci`, `math.fsum`-hardened `paired_permutation_pvalue`, `cliffs_delta`, `holm_bonferroni`, booktabs LaTeX table generators, Okabe-Ito vector SVG figures, and `scripts/build_overleaf_zip.py`.

### Reproduce `rsilab` Checks Offline
```sh
# 1. Verify all 44 frozen tasks (starters fail, reference solutions pass)
PYTHONPATH=src python3 -m rsilab verify-tasks --suite all

# 2. Run the full unit & offline E2E test suite
PYTHONPATH=src python3 -m unittest discover -s tests -v

# 3. Run offline mock evolution + 3-way ablation + paper tables on hard_v2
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

See [`paper/README.md`](paper/README.md) for compiling the LaTeX manuscript or building an Overleaf-ready `.zip` bundle.

---

## Safety Invariants

- **Zero third-party runtime dependencies:** Python 3.11+ standard library only (`dependencies = []`).
- **Zero `shell=True`:** Every subprocess call (`verify_cmd`, `setup_cmd`, CLI drivers, `git`) uses explicit `list[str]` arguments with `shell=False`.
- **Source repository immutability:** Every `audit`, `prune`, and `compile` attempt materializes an isolated temp snapshot (`git archive` with manual tar entry/symlink/hardlink validation or safe copytree fallback) and strips peer instruction files (`CLAUDE.md`, `.cursorrules`, etc.) only inside the temp copy.
- **Symlink & path hardening:** Rejects `..` traversals, absolute/drive paths, escaping symlinks, multi-hop/chained symlink tar escapes, hardlinks to/via symlinks, and cyclic symlinks (including in `target_file` and `patch_file`).
- **Zero-Regression overwrite guard:** `agentmd prune` never modifies the source instruction file unless `--in-place` is explicitly set **and** the mandatory confirmation pass finishes with `0` regressions.

---

## Contributing & License

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) for engineering invariants, local verification commands, and PR hygiene checks.

MIT License — see [LICENSE](LICENSE).
