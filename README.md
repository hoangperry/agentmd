# `agentmd`

**Stop guessing what goes into `AGENTS.md` and `CLAUDE.md`. Lint in 0.1s. Auto-fix with 0 LLM tokens. Sync across tools. Mine real git tasks. Prune the dead weight.**

`Python 3.11+ stdlib only` · `Claude Code · Codex · OpenCode · Gemini CLI · AGY · Custom` · `Read-only by default` · `MIT`

**Interactive Showcase:** [**`https://hoang.tech/agentmd/`**](https://hoang.tech/agentmd/) · **Paper v2.1:** [**Preview PDF (Release `v0.6.0`)**](https://github.com/hoangperry/agentmd/releases/download/v0.6.0/agentmd-paper-v2.1-preview.pdf) · [**Overleaf `.zip` Bundle**](https://github.com/hoangperry/agentmd/releases/download/v0.6.0/agentmd-paper-v2.1-overleaf.zip)

```sh
# Zero-install, zero-API-key instant lint & dry-run fix on any repository (< 0.5s)
uvx --from 'git+https://github.com/hoangperry/agentmd@v0.6.0' agentmd lint .
uvx --from 'git+https://github.com/hoangperry/agentmd@v0.6.0' agentmd fix . --dry-run
```

### The Closed-Loop `v0.6.0` Workflow: `lint` → `fix` → `sync` → `mine` → `prune`

1. **`agentmd lint .` (`< 10ms`, `$0`):** Instant static audit across `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursorrules`, `.cursor/rules/*.mdc`, and `.github/copilot-instructions.md` (`AMD001..AMD008`; `text|markdown|json|sarif|github` formats).
2. **`agentmd fix .` (`< 5ms`, `$0`):** Deterministic, fence-aware, 100% idempotent 0-LLM-token auto-fixer (`--dry-run` default, atomic `--write` / `--out`, selective `--rules`). Recovers **`93.1%`** of causal `prune`'s uncached token savings across 3 real repositories without a single API call.
3. **`agentmd sync --all` (`< 5ms`, `$0`):** Compiles one canonical `AGENTS.md` into `CLAUDE.md`, `GEMINI.md`, `.cursor/rules/agentmd-synced.mdc` (preserving YAML frontmatter), and `.github/copilot-instructions.md` via managed blocks (`<!-- agentmd:sync:start -->`), with `--check` for CI drift gating and `.pre-commit-hooks.yaml` support.
4. **`agentmd mine --repo .` (`~5–15s`, `$0`):** Extracts real bugfix commits from git history, isolates test-only patches onto `<sha>~1`, and verifies dual invariants (`<sha>~1 + test.patch` FAILS, `<sha>` PASSES) into a ready-to-run `tasks.json`.
5. **`agentmd audit` / `agentmd prune`:** Measures real Checklist Tax vs a 2-line seed baseline and causally prunes subtle runtime traps behind a Zero-Regression & efficiency-parity confirmation gate.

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

Next: run `agentmd fix . --dry-run` for instant 0-token fixes, or `agentmd mine --repo .` + `agentmd prune` for causal pruning.
```

---

## CI & Pre-Commit Integration (`v0.6.0`)

### Pre-Commit Hooks (`.pre-commit-hooks.yaml`)

Add both zero-cost gates to your repository's `.pre-commit-config.yaml`:

```yaml
repos:
  - repo: https://github.com/hoangperry/agentmd
    rev: v0.6.0
    hooks:
      - id: agentmd-lint        # agentmd lint . --fail-on warn --format text
      - id: agentmd-sync-check  # agentmd sync --check --all
```

### GitHub Actions Annotations (`--format github`)

```yaml
- name: Lint agent instructions & verify multi-tool sync
  run: |
    agentmd lint . --format github --fail-on warning
    agentmd sync --all --check
```

---

## Live Multi-Repo Proof: 0-Token `fix` vs Causal `prune` (`N = 3` Real Repos)

Paired 3-way live evaluation across **3 untouched real repositories** (`12` verified tasks, `agy` / `gemini-4-hydrogen-low`, all SHA-256 `source_repo_untouched=True`):

| Repository (Scope) | Condition | Cost / Speed | Chars (Δ%) | Acc | Uncached Tok (Δ%) | Gross Tok (Δ%) | Dur s (Δ%) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| **`tech-sentiment-radar`** (4 unittest) | `baseline` | lint `1.47ms` (`56/D`) | `3,328` | `100%` (4/4) | `56,133` | `459,144` | `52.39` |
| | `agentmd fix` | **`3.63ms`, `0` tok** | `2,957` (`-11.2%`) | `100%` (4/4) | **`51,074` (`-9.0%`)** | `422,703` (`-7.9%`) | **`47.09` (`-10.1%`)** |
| | `agentmd prune` | `620k` tok (24 calls) | **`920` (`-72.4%`)** | `100%` (4/4) | `67,573` (`+20.4%`) | **`400,253` (`-12.8%`)** | `48.64` (`-7.2%`) |
| **`agy-rsi-lab`** (4 mined, 134s step) | `baseline` | lint `1.16ms` (`75/C`) | `2,118` | `0%` (0/4 TO) | `71,494` | `564,191` | `600.21` |
| | `agentmd fix` | **`2.45ms`, `0` tok** | `1,908` (`-9.9%`) | `0%` (0/4 TO) | `82,623` (`+15.6%`) | `540,964` (`-4.1%`) | `600.28` (`+0.0%`) |
| | `agentmd prune` | `466k` tok (20 calls) | **`1,133` (`-46.5%`)** | **`25%` (`+25pp`)** | **`60,625` (`-15.2%`)** | **`318,130` (`-43.6%`)** | **`481.13` (`-19.8%`)** |
| **`2nd-cam`** (4 mined, real `AGENTS.md`) | `baseline` | lint `0.50ms` (`98/A`) | `1,550` | `100%` (4/4) | `136,009` | `825,612` | `263.43` |
| | `agentmd fix` | **`1.34ms`, `0` tok** | `1,837` (`+18.5%`) | **`100%` (4/4)** | **`80,937` (`-40.5%`)** | `524,120` (`-36.5%`) | **`161.65` (`-38.6%`)** |
| | `agentmd prune` | `444k` tok (16 calls) | **`308` (`-80.1%`)** | `75%` (3/4) | `82,797` (`-39.1%`) | **`520,615` (`-36.9%`)** | `181.86` (`-31.0%`) |
| **AGGREGATE (`N = 3`, 12 tasks)** | `agentmd fix` | **`7.41ms`, `0` tok** | `6,702` (`-4.2%`) | `66.7%` (8/12) | **`-18.6%` (93.1% rec)** | **`-19.5%` (59.2% rec)** | **`-11.7%` (52.4% rec)** |
| | `agentmd prune` | `1.53M` tok (60 calls) | **`2,361` (`-66.3%`)** | `66.7%` (8/12) | **`-20.0%`** | **`-33.0%`** | **`-22.3%`** |

- **Complementarity:** 0-token `agentmd fix` recovers **`93.1%`** of `prune`'s uncached token savings (`59.2%` gross, `52.4%` duration) and **beats `prune` outright on `2nd-cam`** by injecting a Turn Budget (`AMD007`), while causal `prune` rescues `agy-rsi-lab` (`0% -> 25%` acc, `-43.6%` gross) by deleting an expensive 134s pre-edit test command missed by conservative static rules. Static `lint` achieves **`75.0%`** precision / **`60.0%`** recall (**`100.0%`** `AMD002` precision) against causal `prune` labels.

---

## Try It in 3 Seconds (Zero API Keys)

Install locally (pure Python 3.11+ stdlib, `dependencies = []`) and run the self-contained offline demo in [`examples/quickstart/`](examples/quickstart/):

```sh
git clone https://github.com/hoangperry/agentmd.git
cd agentmd
pip install -e . --no-build-isolation

# 1. Lint, preview deterministic 0-token fixes, and check multi-target sync
agentmd lint examples/quickstart
agentmd fix examples/quickstart/AGENTS.md --dry-run
agentmd sync --repo examples/quickstart --source AGENTS.md --targets claude,gemini,cursor,copilot --dry-run

# 2. Verify quickstart tasks (4/4 PASS), audit, and causally prune offline
agentmd verify-tasks --tasks examples/quickstart/tasks.json
agentmd audit --tasks examples/quickstart/tasks.json --driver mock --compare-turn-budget --out .agentmd/quickstart/audit
agentmd prune --tasks examples/quickstart/tasks.json --driver mock --out .agentmd/quickstart/prune
```

---

## Core Commands

| Command | What It Does | Example |
| --- | --- | --- |
| `lint` | Zero-cost static linter (`AMD001..AMD008`, `text\|markdown\|json\|sarif\|github`) | `agentmd lint . --format github --fail-on warning` |
| `fix` | Deterministic, fence-aware, 0-token auto-fixer (`--dry-run\|--write\|--out`, `--rules`) | `agentmd fix . --rules AMD002,AMD003,AMD006,AMD007 --write` |
| `sync` | Compile canonical source into `claude`, `gemini`, `cursor`, `copilot` w/ `--check` | `agentmd sync --all --write && agentmd sync --all --check` |
| `mine` | Mine dual-invariant verified regression tasks from real git commits | `agentmd mine --repo . --limit 6 --out .agentmd/mined` |
| `audit` | Measure Checklist Tax vs 2-line `seed` (+ optional `turn-budget` pack) | `agentmd audit --tasks .agentmd/tasks.json --driver codex --compare-turn-budget` |
| `prune` | Causally drop dead-weight & tax sections behind a Zero-Regression gate | `agentmd prune --tasks .agentmd/tasks.json --driver agy --strategy leave-one-out` |
| `pack` | List, inspect, or export concise (`< 2.5 KB`) turn-budget protocols | `agentmd pack --export turn-budget-agents --out ./AGENTS.md` |
| `compile` | Bounded train-only evolution + auto-prune + sealed held-out verification | `agentmd compile --tasks .agentmd/tasks.json --driver claude --rounds 2` |
| `drivers` / `init` / `verify-tasks` | Detect installed CLIs, scaffold `.agentmd/tasks.json`, validate manifest safety | `agentmd drivers && agentmd verify-tasks --tasks .agentmd/tasks.json` |

*(Research tooling also includes `scripts/audit_wild_corpus.py` for zero-clone read-only GitHub corpus auditing across pinned manifests like [`paper/data/wild_corpus_manifest.json`](paper/data/wild_corpus_manifest.json).)*

---

## Paper v2.1 Research Highlights (`6 × 4 × 20` Matrix + `100` OSS Repos + `N = 3` Real Repos)

`agentmd` distills a controlled empirical study spanning **52.54M normalized uncached + 207.30M cached = 259.84M gross benchmark tokens** (`140.46M` driver-logged equivalent across **5 live evolutions** and **779 evaluation runs** completing a **symmetric `6 × 4 × 20` matrix** over **6 models, 3 families [`Gemini`, `Claude`, `OpenAI Codex`], and 2 independent runtimes [`agy`, `codex`]**), a **100-repository Wild OSS Corpus audit** (`533` files, `0` LLM tokens), and **3-repository real-world validation**:

1. **Turn-Budget Compression dominates across 6/6 models (`480` held-out runs):** Isolating a concise 4–6 turn workflow (`session_only`) lifted Gemini Carbon accuracy `+40.0pp`, cut uncached tokens **`-31.6%` to `-50.5%`** across all 4 Gemini tiers (`p_H <= 0.0005`), eliminated Claude's checklist tax (`-13.2%` tokens `p_H = 0.0003`, `-21.1%` dur `p_H = 0.0120` vs textbook; `-53.0%` token CI width), and on **OpenAI Codex CLI `n = 20`** achieved **`100%` accuracy (`20/20`, `0` timeouts)** with **`-62.7%`** gross tokens (`p_H = 0.0003`), **`-43.6%`** duration (`p_H = 0.0003`), **`-45.0%`** turns (`8.45 -> 4.65`, `r = 0.9364` with gross tokens), and **`-6.8%`** normalized uncached tokens (`p_H = 0.0015`, `δ = -1.00`) on zero-timeout strictly OOD tasks (`hh09..hh20`).
2. **Universal Checklist Tax (`6/6`) & Scaffolding Overhead Paradox (`6/6`):** Under exact normalized token accounting, `textbook_baseline` increases duration (`+1.9%` to `+34.4%`), gross tokens (`+4.0%` to `+15.0%`), and output tokens (`+6.6%` to `+12.7%`) on **all 6/6 models**, while full monolithic `h_r2` consumes strictly more normalized uncached tokens than lean `session_only` on **all 6/6 models** (`+2.8%` to `+15.9%` Gemini; `+7.1%` Claude `p = 0.0003`; `+2.6%` Codex `n = 20` `p = 0.0043`). Baseline KV-cache verbosity obeys a **perfect monotonic headroom law (`ρ = -1.000`)** across all 6 models.
3. **Wild OSS Corpus (`N = 100` Flagship GitHub Repos, `533` Files):** `61.74%` (`92/149`) of screened top-starred active repos ship agent instructions (median `13,283` chars/repo, max `270,232` chars). **`96%`** lack turn budgets (`AMD007`), **`82%`** exceed `3,000` chars (`AMD001`), **`63%`** trigger Checklist Tax (`AMD002`), **`15%`** have duplication (`AMD006`), **`13%`** reference broken scripts/targets (`AMD005`), and **`100%`** of multi-tool prose repos (`38/38`; `63/63` flat) suffer peer-file drift.
4. **Static-to-Causal Validity (`N = 3` Real Repos, `12` Verified Tasks):** 0-token `agentmd fix` (`7.41ms`) recovers **`93.1%`** of causal `agentmd prune`'s uncached token reduction (`59.2%` gross, `52.4%` duration) with `100.0%` `AMD002` precision.

**Interactive showcase:** [**`https://hoang.tech/agentmd/`**](https://hoang.tech/agentmd/) · **Read the visual brief:** [**`docs/RESEARCH_SUMMARY.md`**](docs/RESEARCH_SUMMARY.md) *(2-minute developer brief with all 6 vector SVG charts)* · **Paper v2.1 (`v0.6.0` release assets):** [**Preview PDF**](https://github.com/hoangperry/agentmd/releases/download/v0.6.0/agentmd-paper-v2.1-preview.pdf) · [**Overleaf `.zip`**](https://github.com/hoangperry/agentmd/releases/download/v0.6.0/agentmd-paper-v2.1-overleaf.zip) · **LaTeX source:** [`paper/main.tex`](paper/main.tex) (`v2.1`, 10 tables, 6 figures, Algorithm 1) · [`paper/README.md`](paper/README.md).

---

## Supported CLIs

| Driver | Invocation (`shell=False`) | Telemetry Parsed | Validation Status |
| --- | --- | --- | --- |
| `agy` | `agy -p --sandbox --output-format json` | Uncached tokens, cache reads, thinking, turns, duration | **Live-tested** (`N = 3` real repos + `5` `n=20` suites & evolutions) + unit-tested |
| `codex` | `codex exec --json --ephemeral --sandbox ... --ignore-user-config --ignore-rules -` | Input/output/cached tokens, agentic turns, duration | **Live-tested** (`tech-sentiment-radar` + full `n = 20` transfer) + unit-tested |
| `claude` | `claude -p --output-format json --no-session-persistence --disable-slash-commands --safe-mode` | Tokens, cache reads, thinking, turns, duration, USD cost | Unit-tested (command builder, JSON parser, `--safe-mode` default, denied-action retry) |
| `opencode` | `opencode run --format json --archived` | Tokens, cache reads, reasoning, turns, USD cost | Unit-tested (command builder, stream/flat JSON parsers) |
| `gemini` | `gemini -p --output-format json` | Prompt/candidate/thought/cached tokens, requests, latency | Unit-tested (command builder, JSON parser, missing-binary error path) |
| `custom` | User `--driver-cmd` via `shlex.split` | Optional JSON telemetry or graceful `n/a` fallback | Unit-tested (JSON + plain-text subprocesses) |
| `mock` | Built-in Markdown-aware offline simulator | Deterministic synthetic tokens, duration, pass/fail | Unit-tested & E2E quickstart |

---

## Safety Guarantees

- **Zero third-party runtime dependencies:** Pure Python 3.11+ standard library (`dependencies = []`) and zero `shell=True` anywhere.
- **Read-only by default:** `agentmd fix` and `agentmd sync` default to `--dry-run`; `audit`, `prune`, and `compile` execute inside isolated temp snapshots (`git archive` or safe copytree) and strip peer instruction files only inside temp copies.
- **Hardened archive, symlink & path validation (B1–B5):** Rejects `..` traversals, absolute/drive paths, escaping symlinks, chained multi-hop symlink escapes, cyclic symlinks, hardlinks to/via symlinks, non-UTF8/binary overwrite traps, and unsafe Cursor `.mdc` frontmatter injection.
- **Zero-Regression overwrite gate:** `agentmd prune` never overwrites your source file unless `--in-place` is explicitly passed **and** the mandatory confirmation pass finishes with `0` accuracy and efficiency regressions.

---

## Full Evidence & Reproduction Details

<details>
<summary><code>rsilab</code> Benchmark Architecture &amp; Offline Paper Reproduction Commands</summary>

- **Locked Mutable Boundary (`src/rsilab/harness.py`):** Meta-evolution may only edit `coding_session.md`, `prompt_rules.md`, and `tool_wrapper.py` (path-traversal guards, `6,000`-char bloat cap, stdlib-only AST check blocking network imports/`eval`/`exec`/`shell=True`, `py_compile`).
- **44 Frozen Tasks Across 3 Suites (`--suite standard|hard|hard_v2|all`):** `standard` (8 train + 8 heldout), `hard` (8 train + 8 heldout), `hard_v2` (8 train + 20 balanced sealed heldout across 4 families), with `--task-ids` targeted subset support in `rsilab ablate`.
- **Pareto Zero-Regression Gate & Leak Isolation (`src/rsilab/gate.py`):** Rejects any `1.0 -> <1.0` regression, blocks held-out task ID leaks into meta-prompts, and accepts accuracy lift or `>= 15%` efficiency dominance at non-regressing accuracy.
- **Pure-Stdlib Statistics & Paper Tooling (`src/rsilab/stats.py`, `paper/`, `scripts/`):** `bootstrap_ci`, `paired_bootstrap_diff_ci`, `math.fsum`-hardened `paired_permutation_pvalue`, `cliffs_delta`, `holm_bonferroni`, `build_paper_digest_v21.py`, `generate_paper_tables.py` (`10` tables), `generate_paper_figures.py` (`6` SVGs), `audit_wild_corpus.py`, and `build_overleaf_zip.py`.

```sh
# 1. Verify all 44 frozen tasks (starters fail, reference solutions pass)
PYTHONPATH=src python3 -m rsilab verify-tasks --suite all

# 2. Run the full unit & offline E2E test suite
PYTHONPATH=src python3 -m unittest discover -s tests -v

# 3. Run offline mock evolution + ablation + paper tables on hard_v2
PYTHONPATH=src python3 -m rsilab evolve \
  --driver mock --suite hard_v2 --gate-mode pareto \
  --rounds 2 --repeats 1 --parallel 2 --out runs/rsilab-demo/exp

PYTHONPATH=src python3 -m rsilab ablate \
  --seed-harness harnesses/h0_minimal \
  --evolved-harness runs/rsilab-demo/exp/h_final \
  --textbook-harness harnesses/textbook_baseline \
  --suite hard_v2 --split heldout --driver mock \
  --repeats 1 --parallel 2 --out runs/rsilab-demo/ablation
```

See [`paper/README.md`](paper/README.md) for compiling `paper/main.tex` to PDF or building an Overleaf-ready `.zip` bundle.

</details>

---

## Contributing, Changelog & License

Contributions are welcome — see [`CONTRIBUTING.md`](CONTRIBUTING.md) for engineering invariants and verification checks, and [`CHANGELOG.md`](CHANGELOG.md) for release notes.

MIT License — see [`LICENSE`](LICENSE).
