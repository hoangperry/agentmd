# `agentmd`

**Stop guessing what goes into `AGENTS.md` and `CLAUDE.md`. Lint in 0.1s. Mine real git tasks. Cut the dead weight. Prove zero regressions.**

`Python 3.11+ stdlib only` · `Claude Code · Codex · OpenCode · Gemini CLI · AGY · Custom` · `Read-only on your repo` · `MIT`

**Interactive Showcase:** [**`https://hoang.tech/agentmd/`**](https://hoang.tech/agentmd/) · **Paper v2.0:** [**Preview PDF (Release `v0.5.1`)**](https://github.com/hoangperry/agentmd/releases/download/v0.5.1/agentmd-paper-v2.0-preview.pdf) · [**Overleaf `.zip` Bundle**](https://github.com/hoangperry/agentmd/releases/download/v0.5.1/agentmd-paper-v2.0-overleaf.zip)

```sh
# Zero-install, zero-API-key instant lint on any repository (< 0.5s)
uvx --from 'git+https://github.com/hoangperry/agentmd@v0.5.1' agentmd lint .
```

### The 3-Step Funnel: `lint` → `mine` → `audit / prune`

1. **`agentmd lint .` (`0.1s`, `$0`):** Instant static check across `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursorrules`, `.cursor/rules/*.mdc`, and `.github/copilot-instructions.md` (`AMD001..AMD008`, `text|markdown|json|sarif` output).
2. **`agentmd mine --repo .` (`~15s`, `$0`):** Automatically extracts real bugfix commits from git history, splits test-only patches onto `<sha>~1`, verifies dual invariants (`<sha>~1 + test.patch` FAILS, `<sha>` PASSES), and writes a ready-to-run `tasks.json`.
3. **`agentmd audit` / `agentmd prune`:** Measures real Checklist Tax against a 2-line seed baseline and causally prunes dead-weight sections behind a Zero-Regression confirmation gate.

Captured `agentmd lint .` and `agentmd mine` terminal output:

```text
agentmd lint | 1 file · 1,002 chars (~250 tok) | 7.0ms
Health: 75/100 (C)  ███████████████░░░░░  Tax Risk: HIGH

  Sections (examples/quickstart/AGENTS.md · 1,002 chars)
    s02_exhaustive_pre_edit_audit_  ████████████████    506 chars
    s01_core_invariants             ████████░░░░░░░░    265 chars
    s03_misc_notes                  ██████░░░░░░░░░░    199 chars

  Findings (5: 0 error, 3 warning, 2 info)
    examples/quickstart/AGENTS.md
      L9    [WARN ] AMD002 (checklist-tax)  Exhaustive checklist directive 'every file in the directory' risks +10-34% Checklist Tax.
      L10   [WARN ] AMD002 (checklist-tax)  Exhaustive checklist directive 'line by line' risks +10-34% Checklist Tax.
      L13   [WARN ] AMD002 (checklist-tax)  Exhaustive checklist directive 'Double-check every comment' risks +10-34% Checklist Tax.
      L1    [INFO ] AMD007 (missing-turn-budget)  Non-trivial file (1,002 chars) lacks turn-budget, batched-edit, or stop-when-green guardrails.
      L16   [INFO ] AMD003 (generic-boilerplate)  Generic LLM-known filler directive 'Keep code clean, readable, well-structured, and maintainable' adds prompt tokens without repo-specific value.

Next: run `agentmd mine --repo .` to build verified regression tasks, then `agentmd prune` to cut bloat & Checklist Tax.
```

```text
agentmd mine | tech-sentiment-radar | verified | 1.66s
Result: 1 task(s) accepted (1 train / 0 heldout) from 10 commits scanned (1 evaluated).
  Rejections: no_parent=1, no_source_changes=5, too_many_source_files=3

  Task ID                            Split    Commit    Subject
  ------------------------------------------------------------------------------
  m01_ad1807f_polish_dashboard_uncli train    ad1807f   polish(dashboard): unclip KPI footers, ...

Manifest: .agentmd/mined/tasks.json  |  Report: .agentmd/mined/mine_report.md
Next: agentmd audit --tasks .agentmd/mined/tasks.json --driver mock --compare-turn-budget
```

---

## 10-Second Visual Proof (Real Repo: `tech-sentiment-radar`)

Live `agentmd prune --strategy leave-one-out` run (`agy` / `gemini-4-hydrogen-low`, 4 real Python `unittest` bug-fix tasks, source repo verified byte-for-byte untouched):

```text
Size (chars)
  Before  ████████████████████   3,328 chars
  After   ██████░░░░░░░░░░░░░░     920 chars  (-72.4%)

Duration (total)
  Before  ████████████████████   57.1s
  After   █████████████████░░░   49.5s  (-13.4%)

Pass Rate
  Before  ████████████████████  100.0% (4/4)
  After   ████████████████████  100.0% (4/4 · 0 regressions)
```

- **Kept (`Repo Invariants`, 459 chars):** Restored via efficiency-parity gate — dropping it alongside `Turn Budget` spiked token cost.
- **Kept (`Turn Budget`, 418 chars):** Restored first (`+18.5%` duration & `+14.2%` tokens when removed alone) — drives the 4–6 turn fast path.
- **Cut (`Sequential Audit Checklist`, 1,522 chars):** Flagged `PRUNE_TAX` — removing this 6-step human checklist alone cut **`-13.0%` duration** with 0 regressions.
- **Cut (`Generic Boilerplate`, 886 chars):** Flagged `PRUNE_DEAD_WEIGHT` — zero measurable accuracy or speed contribution.

**Excerpt of `pruned.diff`:**

```diff
--- a/AGENTS.md
+++ b/AGENTS.md
@@ -12,18 +12,3 @@
 - Turn 2–3 (batched edit): apply the minimal surgical patch in a single batched edit pass without speculative refactors.
 - Turn 4 (single targeted verification): run the exact targeted `unittest` command once; if green, stop immediately without extra passes.
 
-## Sequential Audit Checklist
-Before making any change, you MUST strictly follow this 6-step sequential human quality audit protocol without skipping or combining steps:
-1. Full-repository line-by-line reading pass: inspect `pyproject.toml`, `README.md`, `src/radar/config.py`, ...
-2. Pre-edit baseline full-suite execution: run the entire `PYTHONPATH=src python3 -m unittest discover -s tests -v` suite first ...
-...
-## Generic Boilerplate
-Software engineering best practices emphasize writing clean, readable, maintainable, well-structured Python code...
```

---

## Try It in 3 Seconds (Zero API Keys)

Install locally (pure Python 3.11+ stdlib, `dependencies = []`) and run the self-contained offline demo in [`examples/quickstart/`](examples/quickstart/):

```sh
git clone https://github.com/hoangperry/agentmd.git
cd agentmd
pip install -e . --no-build-isolation

# 1. Verify the quickstart tasks & real unittest commands (4/4 PASS)
agentmd verify-tasks --tasks examples/quickstart/tasks.json

# 2. Audit AGENTS.md vs minimal seed baseline and built-in turn-budget pack
agentmd audit --tasks examples/quickstart/tasks.json \
  --driver mock --compare-turn-budget \
  --out .agentmd/quickstart/audit

# 3. Causally prune dead-weight and Checklist-Tax sections (leave-one-out)
agentmd prune --tasks examples/quickstart/tasks.json \
  --driver mock \
  --out .agentmd/quickstart/prune
```

Captured terminal output (`--driver mock`, runs in `< 1s` without modifying the repo):

```text
agentmd audit | AGENTS.md | driver=mock | 4 tasks x 1
Verdict: DOUBLE_TAX — AGENTS.md adds +70% tokens and runs +81% slower with +0.0pp accuracy vs seed.

  Tokens/task   seed         ████████████░░░░░░░░    3.2k  (baseline)
                current      ████████████████████    5.5k  (+70.0%)
                turn_budget  ██████████████░░░░░░    4.0k  (-27.6% vs current)
  Duration/task seed         ███████████░░░░░░░░░   0.06s  (baseline)
                current      ████████████████████   0.10s  (+80.7%)
                turn_budget  ██████████████░░░░░░   0.07s  (-30.8% vs current)
  Pass rate     seed 100.0% | current 100.0% (+0.0pp) | turn_budget 100.0% (+0.0pp)
Report: .agentmd/quickstart/audit/audit_report.md  (JSON: .agentmd/quickstart/audit/audit_report.json)
```

```text
agentmd prune (leave-one-out) | AGENTS.md | driver=mock | 3 tasks x 1
Result: PASS — -70% smaller · -42% faster · -38% tokens · 0 regressions (kept 2, cut 2)

  Size      Before  ████████████████████   1,002 chars
            After   ██████░░░░░░░░░░░░░░     297 chars  (-70.4%)
  Duration  Before  ████████████████████   0.28s
            After   ████████████░░░░░░░░   0.16s  (-42.0%)
  Tokens    Before  ████████████████████   15.8k
            After   ████████████░░░░░░░░    9.7k  (-38.4%)
  Pass rate 100.0% -> 100.0% (regressed=0, restores=0, in_place=False)
Pruned: .agentmd/quickstart/prune/AGENTS.pruned.md  |  Diff: .agentmd/quickstart/prune/pruned.diff  |  Report: .agentmd/quickstart/prune/prune_report.md
```

---

## Core Commands

| Command | What It Does | Example |
| --- | --- | --- |
| `lint` | Zero-cost static linter (`AMD001..AMD008`, `text\|markdown\|json\|sarif`) | `agentmd lint . --format sarif --fail-on warning` |
| `mine` | Mine dual-invariant verified regression tasks from real git commits | `agentmd mine --repo . --limit 6 --out .agentmd/mined` |
| `drivers` | Detect installed agent CLIs and availability | `agentmd drivers` |
| `init` | Scaffold `.agentmd/tasks.json` from your repo & git history | `agentmd init --repo . --from-git 3` |
| `audit` | Measure Checklist Tax vs 2-line `seed` (+ optional `turn-budget` pack) | `agentmd audit --tasks .agentmd/tasks.json --driver codex --compare-turn-budget` |
| `prune` | Causally drop dead-weight & tax sections behind a Zero-Regression gate | `agentmd prune --tasks .agentmd/tasks.json --driver agy --strategy leave-one-out` |
| `pack` | List, inspect, or export concise (`< 2.5 KB`) turn-budget protocols | `agentmd pack --export turn-budget-agents --out ./AGENTS.md` |
| `compile` | Bounded train-only evolution + auto-prune + sealed held-out verification | `agentmd compile --tasks .agentmd/tasks.json --driver claude --rounds 2` |

*(Also includes `agentmd verify-tasks --tasks .agentmd/tasks.json --dry-run` to validate manifest schema, path-traversal guards, refs, and `list[str]` test commands.)*

---

## 3 Findings That Changed How We Write Agent Prompts (`76.09M` Benchmark Tokens)

`agentmd` distills a controlled empirical study across **76.09M benchmark tokens** (`76,086,453`), **5 live evolutions**, and **728 evaluation runs** spanning **6 models, 3 families (`Gemini`, `Claude`, `OpenAI Codex`), and 2 independent runtimes (`agy`, `codex`)** on **44 frozen Python stdlib tasks** (plus **4.12M real-repository validation tokens** on `tech-sentiment-radar`):

1. **Turn-Budget beats checklists across all 3 families & 2 runtimes:** Isolating a concise 4–6 turn workflow protocol (`session_only`) cut tokens **`-31.6%` to `-50.5%`** across all 4 Gemini tiers (`p_Holm <= 0.0005`, lifting Gemini Carbon accuracy `+40.0pp`), eliminated Claude's checklist tax (`-13.2%` tokens `p_Holm = 0.0003`, `-21.1%` duration `p_Holm = 0.0120` vs textbook at `n=20`; `-53.0%` token CI width), and transferred zero-shot to **OpenAI Codex CLI** (`100%` accuracy `8/8`, `0` timeouts, **`-57.0%`** gross tokens, **`-41.3%`** duration, compressing completed turns from `8.29 -> 4.62`, `r = 0.929` with tokens).
2. **The Human Checklist Tax hits all 3 families:** Comparing a curated 6-step engineering checklist against a 2-line seed exposed a **`+9.8%` to `+25.1%` Token Tax** across **6/6** Claude replications (including `+12.2%` at `n=20`, `p_Holm = 0.0036`), a **`+1.9%` to `+34.4%` Latency Tax** across **4/4** Gemini `n=20` tiers driven by `+11.7%` to `+25.7%` higher KV-cache prefix re-reads, and a **Latency + Timeout Tax** on Codex (`-12.5pp` accuracy, `2/8` timeouts, `+14.6%` duration).
3. **More scaffolding adds hidden cost on 6/6 models:** Lean `session_only` (`2,715` chars) strictly beat the full multi-surface evolved harness `h_r2` (`4,586` chars + wrapper) on tokens across **all 4 Gemini tiers** (`+0.8k` to `+5.5k` tok/task), **Claude Sonnet 5.5** (`+2.86k` / `+7.1%` at `n=20`, `p = 0.0003`; `+5.0k` at `n=8`), and **OpenAI Codex CLI** (`+165.2k` / `+26.8%` gross tokens at `100%` accuracy).

**Interactive showcase:** [**`https://hoang.tech/agentmd/`**](https://hoang.tech/agentmd/) · **Read the visual brief:** [**`docs/RESEARCH_SUMMARY.md`**](docs/RESEARCH_SUMMARY.md) *(2-minute developer brief with all 5 vector SVG charts)* · **Paper v2.0 (`v0.5.1` release assets):** [**Preview PDF**](https://github.com/hoangperry/agentmd/releases/download/v0.5.1/agentmd-paper-v2.0-preview.pdf) · [**Overleaf `.zip`**](https://github.com/hoangperry/agentmd/releases/download/v0.5.1/agentmd-paper-v2.0-overleaf.zip) · **LaTeX source:** [`paper/main.tex`](paper/main.tex) (`v2.0`, 8 tables, 5 figures, Algorithm 1) · [`paper/README.md`](paper/README.md).

---

## Supported CLIs

| Driver | Invocation (`shell=False`) | Telemetry Parsed | Validation Status |
| --- | --- | --- | --- |
| `agy` | `agy -p --sandbox --output-format json` | Tokens, cache reads, thinking, turns, duration | **Live-tested** (`audit` + `prune` on `tech-sentiment-radar` & `42.69M`-token `agy` study) + unit-tested |
| `codex` | `codex exec --json --ephemeral --sandbox ... --ignore-user-config --ignore-rules -` | Input/output/cached tokens, agentic turns, duration | **Live-tested** (`audit` on `tech-sentiment-radar` & `33.40M`-token `n=8` transfer) + unit-tested |
| `claude` | `claude -p --output-format json --no-session-persistence --disable-slash-commands --safe-mode` | Tokens, cache reads, thinking, turns, duration, USD cost | Unit-tested (command builder, JSON parser, `--safe-mode` default, denied-action retry) |
| `opencode` | `opencode run --format json --archived` | Tokens, cache reads, reasoning, turns, USD cost | Unit-tested (command builder, stream/flat JSON parsers) |
| `gemini` | `gemini -p --output-format json` | Prompt/candidate/thought/cached tokens, requests, latency | Unit-tested (command builder, JSON parser, missing-binary error path) |
| `custom` | User `--driver-cmd` via `shlex.split` | Optional JSON telemetry or graceful `n/a` fallback | Unit-tested (JSON + plain-text subprocesses) |
| `mock` | Built-in Markdown-aware offline simulator | Deterministic synthetic tokens, duration, pass/fail | Unit-tested & E2E quickstart |

---

## Safety Guarantees

- **Zero third-party runtime dependencies:** Pure Python 3.11+ standard library (`dependencies = []`) and zero `shell=True` anywhere.
- **Read-only on your repo:** Every `audit`, `prune`, and `compile` attempt runs inside an isolated temp snapshot (`git archive` or safe copytree) and strips peer instruction files (`CLAUDE.md`, `.cursorrules`, etc.) only inside the temp copy.
- **Hardened archive & path validation:** Rejects `..` traversals, absolute/drive paths, escaping symlinks, chained multi-hop symlink escapes, cyclic symlinks, and hardlinks to/via symlinks.
- **Zero-Regression overwrite gate:** `agentmd prune` never overwrites your source file unless `--in-place` is explicitly passed **and** the mandatory confirmation pass finishes with `0` accuracy and efficiency regressions.

---

## Full Evidence & Reproduction Details

<details>
<summary>Full Real-World Live Trial Tables (<code>tech-sentiment-radar</code>: <code>agy</code> Audit, <code>agy</code> Prune v2, <code>codex</code> Audit)</summary>

> **Trial scope note:** Small-sample live validation (`n=4` tasks × 1 repeat on `agy` / `gemini-4-hydrogen-low`; `n=2` tasks × 1 repeat on `codex` default model; 16/16 audit attempts and 32/32 prune attempts exited cleanly with `0` timeouts or driver errors; source repo SHA-256 tree hash verified identical before and after). Tasks: `r01_scoring_cjk_snippet`, `r02_render_stars_script_escape`, `r03_hn_exact_match_query`, `r04_hf_papers_sort_and_url`. Paired permutation `p`-values at `n=2..4` are underpowered by design; treat these numbers as live harness smoke/directional evidence alongside the `76.09M`-token study above.

### 1. Live `agentmd audit` Results (`agy` & `codex`)

| CLI / Model | Tasks | Variant | Chars | Pass Rate | Tokens / Task (Total) | Duration s / Task (Total) | Delta vs `seed` |
| --- | :---: | --- | ---: | ---: | ---: | ---: | --- |
| `agy` (`gemini-4-hydrogen-low`) | 4 | `seed` | 127 | 100.0% (4/4) | 36,684 (146,735) | 31.408s (125.632s) | baseline |
| `agy` (`gemini-4-hydrogen-low`) | 4 | `current` (bloated) | 3,328 | 100.0% (4/4) | 31,619 (126,475) | 14.015s (56.059s) | `-13.8%` tok, `-55.4%` dur |
| `agy` (`gemini-4-hydrogen-low`) | 4 | `turn_budget` pack | 1,486 | 100.0% (4/4) | **22,630 (90,522)** | 14.450s (57.798s) | **`-38.3%` tok**, `-54.0%` dur |
| `codex` (default) | 2 | `seed` | 127 | 100.0% (2/2) | 909,962 (1,819,924) | 46.975s (93.950s) | baseline |
| `codex` (default) | 2 | `current` (bloated) | 3,328 | 100.0% (2/2) | 917,348 (1,834,696) | 35.228s (70.455s) | `+0.8%` tok, `-25.0%` dur |

- On `agy`, replacing the bloated 3,328-char `current` file with `turn-budget-core` (1,486 chars) cut another **`-28.4%` tokens** (`126,475 -> 90,522`) and narrowed duration 95% CI width by **`+67.1%`** (`+91.4%` vs `seed`) at `4/4` (`100.0%`) pass rate.
- On `codex`, `current` cut wall-clock latency by **`-25.0%`** (`93.950s -> 70.455s`) at `2/2` (`100.0%`) pass rate while tokens remained flat (`+0.8%`, per-task range `719,567`–`1,115,129`).

### 2. Live `agentmd prune --strategy leave-one-out` Results (`agy`, `n=4`, `--efficiency-keep-pct 20.0`)

| Section Slug | Chars | Initial Label | Final Status | Acc Effect | Token Effect (Removed) | Duration Effect (Removed) |
| --- | ---: | --- | --- | ---: | ---: | ---: |
| `s00_preamble` | 43 | `KEEP_PINNED` | `kept` | +0.0pp | +0.0% | +0.0% |
| `s01_repo_invariants` | 459 | `PRUNE_DEAD_WEIGHT` | **`restored`** | +0.0pp | +8.1% | +1.9% |
| `s02_turn_budget` | 418 | `PRUNE_DEAD_WEIGHT` | **`restored`** | +0.0pp | +14.2% | +18.5% |
| `s03_sequential_audit_checklist` | 1,522 | `PRUNE_TAX` | **`pruned`** | +0.0pp | +3.4% | **`-13.0%`** *(fastest gain)* |
| `s04_generic_boilerplate` | 886 | `PRUNE_DEAD_WEIGHT` | **`pruned`** | +0.0pp | +1.6% | +1.2% |

- **Efficiency-parity greedy restore:** Removing `s03_sequential_audit_checklist` alone cut `-13.0%` duration (`PRUNE_TAX`). Dropping `s02_turn_budget` and `s01_repo_invariants` together tripped the confirmation efficiency-parity gate (`tokens degraded >= +20.0%`); greedy restore recovered `s02_turn_budget` (Restore #1, still `+68.8%` tokens vs full) and `s01_repo_invariants` (Restore #2), passing confirmation cleanly (`efficiency_regressed=False`).
- **Final pruned result:** **`3,328 -> 920` chars (`-72.4%`)**, cutting total duration **`-13.4%`** (`57.138s -> 49.473s`, tokens `+2.0%`, `49,860 -> 50,838`) at **`100.0%` (`4/4`)** pass rate (`0` regressions, `in_place_written=False`).

</details>

<details>
<summary><code>rsilab</code> Benchmark Architecture &amp; Offline Paper Reproduction Commands</summary>

- **Locked Mutable Boundary (`src/rsilab/harness.py`):** Meta-evolution may only edit `coding_session.md`, `prompt_rules.md`, and `tool_wrapper.py` (path-traversal guards, `6,000`-char bloat cap, stdlib-only AST check blocking network imports/`eval`/`exec`/`shell=True`, `py_compile`).
- **44 Frozen Tasks Across 3 Suites (`--suite standard|hard|hard_v2|all`):** `standard` (8 train + 8 heldout), `hard` (8 train + 8 heldout), `hard_v2` (8 train + 20 balanced sealed heldout across 4 families).
- **Pareto Zero-Regression Gate & Leak Isolation (`src/rsilab/gate.py`):** Rejects any `1.0 -> <1.0` regression, blocks held-out task ID leaks into meta-prompts, and accepts accuracy lift or `>= 15%` efficiency dominance at non-regressing accuracy.
- **Pure-Stdlib Statistics & Paper Tooling (`src/rsilab/stats.py`, `paper/`, `scripts/`):** `bootstrap_ci`, `paired_bootstrap_diff_ci`, `math.fsum`-hardened `paired_permutation_pvalue`, `cliffs_delta`, `holm_bonferroni`, booktabs LaTeX table generators, Okabe-Ito vector SVGs, and `scripts/build_overleaf_zip.py`.

```sh
# 1. Verify all 44 frozen tasks (starters fail, reference solutions pass)
PYTHONPATH=src python3 -m rsilab verify-tasks --suite all

# 2. Run the full unit & offline E2E test suite
PYTHONPATH=src python3 -m unittest discover -s tests -v

# 3. Run offline mock evolution + 3-way ablation + paper tables on hard_v2
PYTHONPATH=src python3 -m rsilab evolve \
  --driver mock --suite hard_v2 --gate-mode pareto \
  --rounds 2 --repeats 1 --parallel 2 --out runs/rsilab-demo/exp

PYTHONPATH=src python3 -m rsilab ablate \
  --seed-harness harnesses/h0_minimal \
  --evolved-harness runs/rsilab-demo/exp/h_final \
  --textbook-harness harnesses/textbook_baseline \
  --suite hard_v2 --split heldout --driver mock \
  --repeats 1 --parallel 2 --out runs/rsilab-demo/ablation

PYTHONPATH=src python3 -m rsilab paper-tables \
  --exp-dirs runs/rsilab-demo/exp \
  --ablation-dirs runs/rsilab-demo/ablation \
  --out runs/rsilab-demo/paper
```

See [`paper/README.md`](paper/README.md) for compiling `paper/main.tex` to PDF or building an Overleaf-ready `.zip` bundle.

</details>

---

## Contributing, Changelog & License

Contributions are welcome — see [`CONTRIBUTING.md`](CONTRIBUTING.md) for engineering invariants and verification checks, and [`CHANGELOG.md`](CHANGELOG.md) for release notes.

MIT License — see [`LICENSE`](LICENSE).
