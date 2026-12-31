# Research Summary: Why Turn-Budget Prompts Beat Verbose Checklists

> **2-Minute Visual Brief** — Distilled from our controlled empirical study ([`paper/main.tex`](../paper/main.tex), v2.0): **76.09M benchmark tokens** (`76,086,453`), **5 live evolutions**, and **728 evaluation runs** spanning **6 models across 3 families and 2 independent runtimes** (`Gemini` 4-tier ladder + `Claude Sonnet 5.5` on `agy` + `OpenAI Codex CLI` on `codex`) on **44 frozen Python stdlib engineering tasks**, plus **4.12M real-repository validation tokens** on `tech-sentiment-radar`.

---

## TL;DR — 4 Laws for Writing `AGENTS.md` & `CLAUDE.md`

1. **Law 1 — Turn-Budget Compression is the causal engine:** Telling an agent *how to budget its turns* (4–6 turns total, single-turn parallel intake, batched edits, one-shot verification, stop-when-green) drives nearly all of the gain across every family and runtime. Alone, `session_only` lifted Gemini Carbon accuracy by **`+40.0pp`** (`45.0% -> 85.0%`, `p_Holm = 0.0308`), cut tokens **`-31.6%` to `-50.5%`** across all 4 Gemini tiers (`p_Holm <= 0.0005`), eliminated Claude's checklist tax at both `n=8` and `n=20` (`-13.2%` tokens `p_Holm = 0.0003`, `-21.1%` duration `p_Holm = 0.0120` vs textbook at `n=20`), collapsed Claude's `n=20` 95% CI width by **`-53.0%` tokens / `-40.7%` duration**, and transferred zero-shot to **OpenAI Codex CLI** (`100%` accuracy `8/8`, `0` timeouts, **`-57.0%`** gross tokens, **`-41.3%`** duration, cutting completed turns from `8.29 -> 4.62`).
2. **Law 2 — Human checklists impose a two-faced tax across all 3 families:** Hand-crafted sequential audit checklists (`textbook_baseline`) imposed a significant **Token Tax on Claude Sonnet 5.5** (`+9.8%` to `+25.1%` across **6/6** independent replications, including `+12.2%` at `n=20`, `p_Holm = 0.0036`), a **Latency Tax on Gemini** (`+1.9%` to `+34.4%` duration across **4/4** `n=20` tiers driven by `+11.7%` to `+25.7%` higher KV-cache prefix re-reads), and a **Latency + Timeout Tax on Codex** (`-12.5pp` accuracy, `2/8` timeouts, `+14.6%` duration).
3. **Law 3 — Extra scaffolding adds hidden cost on 6/6 models across 3 families & 2 runtimes:** Lean `session_only` (`2,715` chars) strictly beat full monolithic `h_r2` (`4,586` chars + richer wrapper) on tokens across **every evaluated model** (`+0.8k` to `+5.5k` tok/task on Gemini; `+2.86k` / `+7.1%` on Claude `n=20`, `p = 0.0003`; `+165.2k` / `+26.8%` gross tokens on Codex). **Causal pruning after evolution is a direct efficiency multiplier.**
4. **Law 4 — KV-cache reads & turns prove the mechanism and pay back evolution in 4–170 tasks:** Direct Codex turn counts correlate **`r = +0.929`** (`rho = +0.909`) with tokens and **`r = +0.859`** with duration on completed runs; KV-cache prefix re-reads correlate **`r = 0.99999`** with Codex gross tokens and follow a perfect monotonic **Baseline Verbosity Headroom** law (`rho = -1.000` across all 5 `n=20` models), amortizing `h_r2`'s `2.69M`-token evolution cost in **4 tasks on Codex**, **77–170 tasks on Gemini**, and **438 tasks vs textbook on Claude `n=20`**.

---

## Visual Evidence (5 Vector Charts)

### 1. Causal Surface Ablation (`hard_v2`, `n = 20`, Gemini Carbon)

![Six-variant causal surface ablation on Gemini Carbon (n=20)](../paper/figures/fig1_causal_ablation_n20.svg)

**What to look at:** Isolating only the 2.7 KB workflow protocol (`Session Only`) captures nearly the entire accuracy jump (`45% -> 85%`, `+40.0pp`, `p_H = 0.0308`) and delivers the largest token (`-50.5%`) and duration (`-33.2%`) savings — whereas evolved rules alone (`45%`, `+0.0pp`) and tool wrappers alone (`65%`, `p_H = 0.6506`) fail to reach significance. Both `Session Only` and `Evolved` solve **`11/12` (`91.7%`)** on strictly out-of-distribution tasks (`hh09--hh20`) written after `h_r2` was frozen (vs `6/12 = 50.0%` for `Seed`).

---

### 2. Complete Symmetric `5 x 4 x 20` Transfer Matrix (4 Gemini Tiers + Claude Sonnet 5.5)

![Symmetric 5x4x20 transfer matrix across Gemini tiers and Claude Sonnet 5.5](../paper/figures/fig2_four_tier_ladder.svg)

**What to look at:** Without re-evolving a single word, `Session Only` compresses all 4 Gemini tiers into a tight `30.3k–34.5k` tokens/task band (`-31.6%` to `-50.5%`, all `p_H <= 0.0005`) and eliminates Claude Sonnet 5.5's `+12.2%` checklist tax (`-13.2%` tokens `p_H = 0.0003`, `-21.1%` duration `p_H = 0.0120` vs textbook) — while the purple brackets confirm the **5/5 `n=20` Scaffolding Overhead Paradox** (`Evolved` costs `+0.8k` to `+5.5k` extra tokens/task on Gemini and `+2.86k` at `p = 0.0003` on Claude `n=20`).

---

### 3. Two Faces of the Human Checklist Tax Across 3 Model Families

![Two Faces of the Human Checklist Tax across Claude, Gemini, and Codex](../paper/figures/fig3_checklist_tax_two_faces.svg)

**What to look at:** Comparing the exact same curated checklist (`textbook_baseline`) against a 2-line seed shows positive wall-clock latency tax on **11/11** plotted evaluations across all 3 families: **6/6** Claude replications land in the **Double Tax** quadrant (`+9.8%` to `+25.1%` tokens and `+11.5%` to `+34.2%` latency), while **4/4** Gemini `n=20` tiers and **OpenAI Codex `n=8`** (`2/8` timeouts, `-12.5pp` accuracy, `+14.6%` latency) land in the **Latency / Timeout Tax** quadrant.

---

### 4. Cross-Family (Claude `n=20`) & Cross-Runtime (Codex `n=8`) Transfer + Verbosity Headroom

![Cross-family and cross-runtime zero-shot transfer and Baseline Verbosity Headroom](../paper/figures/fig4_cross_family_transfer.svg)

**What to look at:** Panel A contrasts complete 4-variant zero-shot transfer on Claude Sonnet 5.5 (`n=20`, `agy`) and OpenAI Codex CLI (`n=8`, `codex`, where `Session Only` achieves `100%` accuracy, `0` timeouts, `-57.0%` gross tokens, and `-41.3%` duration while full `Evolved` pays `+26.8%` overhead — making the paradox **6/6 across 3 families and 2 runtimes**). Panel B quantifies the **Baseline Verbosity Headroom** law across all 5 `n=20` models (KV-cache reads `r = -0.942`, perfect monotonic rank correlation `rho = -1.000`) alongside Claude's `-53.0%` token / `-40.7%` duration 95% CI width collapse.

---

### 5. Mechanistic Proof: Agentic Turns, KV-Cache Prefix Re-Reads & Timeout Collapse

![Mechanistic proof of Turn-Budget Compression on Codex turns and Gemini KV-cache reads](../paper/figures/fig5_mechanistic_turns_cache.svg)

**What to look at:** Panel A plots direct agentic tool turns (`tool_call` events + final answer) vs gross cumulative tokens on OpenAI Codex (`n=32`): `Session Only` clusters tightly inside the evolved **4–6 turn budget** (`4.62` mean turns, `0` timeouts) whereas `Seed` (`8.29` completed turns, `1` timeout) and `Textbook` (`8.67` completed turns, `2` timeouts) sprawl to 7–12 turns (`r = +0.929`, `rho = +0.909` completed; `r = 0.99999` cache vs tokens). Panel B exposes why `Textbook` imposes a Latency Tax on Gemini despite lower uncached tokens: it **inflates KV-cache prefix re-reads on 4/4 Gemini tiers** (`+11.7%` to `+25.7%*`), whereas `Session Only` cuts cache reads by `-10.4%` to `-44.6%*` and collapses Carbon timeouts (`55% -> 15%`) and Codex timeouts (`12.5%/25% -> 0%`).

---

## Cross-Model Summary Table (6 Models · 3 Families · 2 Runtimes)

| Model (Family / Runtime) | Suite (`n`) | Seed Acc / Tok / Dur | Textbook vs Seed (Tok / Dur) | `Session Only` vs Seed (Acc / Tok / Dur) | Full `Evolved` vs `Session Only` (Tok Overhead) |
| --- | :---: | --- | --- | --- | --- |
| **Gemini Carbon** (Gemini / `agy`) | `hard_v2` (20) | 45% · 69.7k · 177.0s | `-15.7%` / **`+1.9%`** | **85%** (`+40.0pp`) · **`-50.5%`** · **`-33.2%`** | `+5.5k` / task (`40.0k` vs `34.5k`) |
| **Gemini Helium** (Gemini / `agy`) | `hard_v2` (20) | 85% · 46.7k · 37.9s | `-20.6%` / **`+34.4%`** | **95%** (`+10.0pp`) · **`-34.9%`** · `-9.1%` | `+0.8k` / task (`31.2k` vs `30.4k`) |
| **Gemini Hydrogen** (Gemini / `agy`) | `hard_v2` (20) | 95% · 49.4k · 47.4s | `-18.6%` / **`+8.1%`** | 90% (`-5.0pp`) · **`-38.7%`** · **`-19.0%`** | `+2.1k` / task (`32.4k` vs `30.3k`) |
| **Gemini Neon** (Gemini / `agy`) | `hard_v2` (20) | 100% · 50.4k · 89.8s | `-8.6%` / **`+9.1%`** | **100%** (`+0.0pp`) · **`-31.6%`** · **`-11.9%`** | `+2.9k` / task (`37.3k` vs `34.4k`) |
| **Claude Sonnet 5.5** (Claude / `agy`) | `hard_v2` (20) | 90% · 41.5k · 47.3s | **`+12.2%`** / **`+13.9%`** | **90%** (`11/12` OOD) · `-2.6%` (**`-13.2%` vs TB**, **`-53.0%` CI**) · `-10.2%` (**`-21.1%` vs TB**) | `+2.86k` / task (`43.3k` vs `40.4k`, `p=0.0003`; `100%` acc) |
| **Claude Sonnet 5.5** (Claude / `agy`) | `hard` (8) | 87.5% · 41.5k · 50.6s | **`+25.1%`** / **`+34.2%`** | **100%** (`+12.5pp`) · `+1.0%` (`-19.3%` vs TB) · `-2.3%` (`-27.2%` vs TB) | `+5.0k` / task (`46.9k` vs `41.9k`; `+13.1%` vs seed) |
| **OpenAI Codex CLI** (OpenAI / `codex`)* | `hard` (8) | 87.5% · 1.44M · 155.9s | `-6.8%` (`2/8` TO) / **`+14.6%`** | **100%** (`8/8`, `0` TO) · **`-57.0%`** · **`-41.3%`** (`4.62` turns) | `+165.2k` / task (`+26.8%`, `782k` vs `617k`; `100%` acc) |

*\*Note: `codex exec --json` reports gross cumulative `input_tokens` (including `cached_input_tokens`), whereas `agy` reports uncached `total_tokens` separately from `cache_read_tokens`. All within-runtime deltas and hypothesis tests are strictly apple-to-apple.*

> **Bonus — Constructive Steering (`SteerGen` A/B):** Disclosing static AST constraints and leak-guarded train-only prior-round rejections raised meta-proposal AST validity from **`1/6` (`16.7%`)** to **`5/6` (`83.3%`)** and unlocked promotion (`0/6 -> 2/3` on Gemini Carbon).

---

## Apply This Today in 3 Steps (`agentmd v0.5`)

Turn these research laws into an automated loop on your own `AGENTS.md` or `CLAUDE.md` — using pure Python 3.11+ standard library with zero repo mutations:

### Step 1 — Instant Static Lint (`agentmd lint`)
Catch Checklist Tax directives (`AMD002`), generic filler (`AMD003`), and missing turn-budget guardrails (`AMD007`) in `< 10ms` with `$0` API spend:
```sh
agentmd lint . --format markdown
```

### Step 2 — Mine Real Regression Tasks (`agentmd mine`)
Extract dual-invariant verified tasks automatically from your git history (`<sha>~1 + test.patch` FAILS, `<sha>` PASSES):
```sh
agentmd mine --repo . --limit 6 --out .agentmd/mined
```

### Step 3 — Audit & Causally Prune Dead Weight (`agentmd audit` / `agentmd prune`)
Drop tax and dead-weight sections behind a mandatory Zero-Regression & efficiency-parity confirmation gate (Algorithm 1):
```sh
agentmd audit --tasks .agentmd/mined/tasks.json --driver codex --compare-turn-budget
agentmd prune --tasks .agentmd/mined/tasks.json --driver agy --strategy leave-one-out
```

---

## Full Paper & Reproduction

- **Full LaTeX manuscript (v2.0):** [`paper/main.tex`](../paper/main.tex) — includes 8 booktabs tables, 5 Okabe-Ito vector figures, Algorithm 1 (Efficiency-Parity Causal Section Pruning), mechanistic telemetry, real-repo validation, and complete limitation disclosures.
- **Compile PDF / Overleaf `.zip` bundle:** [`paper/README.md`](../paper/README.md).
- **Tooling & quickstart:** [`README.md`](../README.md).
