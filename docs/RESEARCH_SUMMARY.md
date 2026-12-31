# Research Summary: Why Turn-Budget Prompts Beat Verbose Checklists

> **2-Minute Visual Brief** — Distilled from our controlled empirical study ([`paper/main.tex`](../paper/main.tex), v1.1): **40.89M clean tokens** (`40,894,990`), **5 live evolutions**, and **656 evaluation runs** spanning **5 models across 2 families** (`Gemini` 4-tier ladder + `Claude Sonnet 5.5`) on **44 frozen Python stdlib engineering tasks**.

---

## TL;DR — 3 Laws for Writing `AGENTS.md` & `CLAUDE.md`

1. **Law 1 — Turn-Budget Compression is the causal engine:** Telling an agent *how to budget its turns* (4–6 turns total, single-turn parallel intake, batched edits, one-shot verification, stop-when-green) drives nearly all of the gain. Alone, `session_only` lifted Gemini Carbon accuracy by **`+40.0pp`** (`45.0% -> 85.0%`, `p_Holm = 0.0308`), cut tokens **`-31.6%` to `-50.5%`** across all 4 Gemini tiers (`p_Holm <= 0.0005`), eliminated Claude's checklist tax (`-19.3%` tokens, `-27.2%` duration vs textbook, `p_Holm = 0.0234`), and collapsed Claude's `n=20` 95% CI width by **`-53.0%` in tokens** and **`-40.7%` in duration**.
2. **Law 2 — Human checklists impose a two-faced tax:** Hand-crafted sequential audit checklists (`textbook_baseline`) imposed a consistent **Token Tax on Claude Sonnet 5.5** (`+9.8%` to `+25.1%` tokens across **5/5** independent replications, all `p <= 0.0156`, plus `+11.5%` to `+34.2%` duration) and a consistent **Latency Tax on Gemini** (`+1.9%` to `+34.4%` duration across **4/4** `n=20` tiers despite lower tokens).
3. **Law 3 — Extra scaffolding adds hidden cost on 5/5 models:** The lean `session_only` protocol (`2,715` chars) strictly beat the full multi-surface evolved harness `h_r2` (`4,586` chars + richer wrapper) on tokens across **all 5 evaluated models across both families** (`+0.8k` to `+5.5k` extra tokens/task on Gemini; `+5.0k` tokens/task and **`+13.1%` vs `seed`** on Claude `n=8`, `p_Holm = 0.0234`). **Causal pruning after evolution is a direct efficiency multiplier.**

---

## Visual Evidence (4 Vector Charts)

### 1. Causal Surface Ablation (`hard_v2`, `n = 20`, Gemini Carbon)

![Six-variant causal surface ablation on Gemini Carbon (n=20)](../paper/figures/fig1_causal_ablation_n20.svg)

**What to look at:** Isolating only the 2.7 KB workflow protocol (`Session Only`) captures nearly the entire accuracy jump (`45% -> 85%`, `+40.0pp`, `p_H = 0.0308`) and delivers the largest token (`-50.5%`) and duration (`-33.2%`) savings — whereas evolved rules alone (`45%`, `+0.0pp`) and tool wrappers alone (`65%`, `p_H = 0.6506`) fail to reach significance. Both `Session Only` and `Evolved` solve **`11/12` (`91.7%`)** on strictly out-of-distribution tasks (`hh09--hh20`) written after `h_r2` was frozen (vs `6/12 = 50.0%` for `Seed`).

---

### 2. Zero-Shot Transfer Across the 4-Tier Gemini Capability Ladder (`n = 20` each)

![Four-tier Gemini capability ladder zero-shot transfer (n=20)](../paper/figures/fig2_four_tier_ladder.svg)

**What to look at:** Without re-evolving a single word, `Session Only` compresses every Gemini tier into a tight `30.3k–34.5k` tokens/task band (`-31.6%` to `-50.5%`, all `p_H <= 0.0005`), even on Neon at `100%` ceiling accuracy — while the purple brackets show full `Evolved` (`h_r2`) paying a `+0.8k` to `+5.5k` token/task scaffolding tax on every single tier.

---

### 3. Two Faces of the Human Checklist Tax (Claude vs. Gemini)

![Two Faces of the Human Checklist Tax across Claude and Gemini](../paper/figures/fig3_checklist_tax_two_faces.svg)

**What to look at:** Comparing the exact same curated checklist (`textbook_baseline`) against a 2-line seed splits cleanly into two quadrants — Claude Sonnet 5.5 lands in the **Double Tax** quadrant (`+9.8%` to `+25.1%` tokens and `+11.5%` to `+34.2%` latency on 5/5 replications), while all 4 Gemini `n=20` tiers land in the **Latency Tax** quadrant (`+1.9%` to `+34.4%` slower despite `-8.6%` to `-20.6%` fewer tokens).

---

### 4. Cross-Family Transfer to Claude Sonnet 5.5 & Baseline Verbosity Headroom

![Cross-family zero-shot transfer to Claude Sonnet 5.5 and Baseline Verbosity Headroom](../paper/figures/fig4_cross_family_transfer.svg)

**What to look at:** On Claude `n=8` (left), `Session Only` keeps `100%` accuracy while wiping out the textbook checklist tax (`-19.3%` tokens, `-27.2%` duration, both `p_H = 0.0234`) and avoiding full `Evolved`'s `+13.1%` token overhead; on `n=20` (right), where Claude's seed is already concise (`41.5k` tokens), turn budgeting clips outlier repair spirals and halves 95% CI width (`-53.0%` tokens, `-40.7%` duration) while lifting strictly OOD accuracy from `10/12` to `11/12`.

---

## Cross-Model Summary Table (5 Models · 2 Families)

| Model (Family) | Suite (`n`) | Seed Acc / Tok / Dur | Textbook vs Seed (Tok / Dur) | `Session Only` vs Seed (Acc / Tok / Dur) | Full `Evolved` vs `Session Only` (Tok Overhead) |
| --- | :---: | --- | --- | --- | --- |
| **Gemini Carbon** (Gemini) | `hard_v2` (20) | 45% · 69.7k · 177.0s | `-15.7%` / **`+1.9%`** | **85%** (`+40.0pp`) · **`-50.5%`** · **`-33.2%`** | `+5.5k` / task (`40.0k` vs `34.5k`) |
| **Gemini Helium** (Gemini) | `hard_v2` (20) | 85% · 46.7k · 37.9s | `-20.6%` / **`+34.4%`** | **95%** (`+10.0pp`) · **`-34.9%`** · `-9.1%` | `+0.8k` / task (`31.2k` vs `30.4k`) |
| **Gemini Hydrogen** (Gemini) | `hard_v2` (20) | 95% · 49.4k · 47.4s | `-18.6%` / **`+8.1%`** | 90% (`-5.0pp`) · **`-38.7%`** · **`-19.0%`** | `+2.1k` / task (`32.4k` vs `30.3k`) |
| **Gemini Neon** (Gemini) | `hard_v2` (20) | 100% · 50.4k · 89.8s | `-8.6%` / **`+9.1%`** | **100%** (`+0.0pp`) · **`-31.6%`** · **`-11.9%`** | `+2.9k` / task (`37.3k` vs `34.4k`) |
| **Claude Sonnet 5.5** (Claude) | `hard` (8) | 87.5% · 41.5k · 50.6s | **`+25.1%`** / **`+34.2%`** | **100%** (`+12.5pp`) · `+1.0%` (`-19.3%` vs TB) · `-2.3%` (`-27.2%` vs TB) | `+5.0k` / task (`46.9k` vs `41.9k`; `+13.1%` vs seed) |
| **Claude Sonnet 5.5** (Claude) | `hard_v2` (20) | 90% · 41.5k · 47.3s | *(n=8 panel above)* | **90%** (`11/12` OOD) · `-2.6%` (**`-53.0%` CI width**) · `-10.2%` (**`-40.7%` CI width**) | *(2-arm scaled transfer)* |

> **Bonus — Constructive Steering (`SteerGen` A/B):** Disclosing static AST constraints and leak-guarded train-only prior-round rejections raised meta-proposal AST validity from **`1/6` (`16.7%`)** to **`5/6` (`83.3%`)** and unlocked promotion (`0/6 -> 2/3` on Gemini Carbon).

---

## Apply This Today in 3 Steps (`agentmd`)

Turn these research laws into an automated loop on your own `AGENTS.md` or `CLAUDE.md` — using pure Python 3.11+ standard library with zero repo mutations:

### Step 1 — Start with a Turn-Budget Protocol (`agentmd pack`)
Export a concise (`< 2.5 KB`), repo-agnostic 4–6 turn workflow instead of a 6-step sequential checklist:
```sh
agentmd pack --list
agentmd pack --export turn-budget-agents --out ./AGENTS.md
# or for Claude Code:
agentmd pack --export turn-budget-claude --out ./CLAUDE.md
```

### Step 2 — Measure Your Checklist Tax (`agentmd audit`)
Benchmark your current instruction file against a 2-line `seed` baseline and the `turn-budget-core` pack on your real repo tasks:
```sh
agentmd init --repo . --from-git 3
agentmd audit --tasks .agentmd/tasks.json --driver codex --compare-turn-budget --repeats 2
```

### Step 3 — Causally Cut Dead Weight & Tax Sections (`agentmd prune`)
Drop sections that inflate cost or latency without helping accuracy, protected by a mandatory Zero-Regression & efficiency-parity confirmation gate:
```sh
agentmd prune --tasks .agentmd/tasks.json --driver agy --strategy leave-one-out
```

---

## Full Paper & Reproduction

- **Full LaTeX manuscript (v1.1):** [`paper/main.tex`](../paper/main.tex) — includes exact 95% bootstrap CIs, exact/MC paired permutation `p`-values, Holm-Bonferroni adjustments, Cliff's `δ`, full 44-task catalog, verbatim evolved `h_r2/coding_session.md`, and complete limitation disclosures.
- **Compile PDF / Overleaf `.zip` bundle:** [`paper/README.md`](../paper/README.md).
- **Tooling & quickstart:** [`README.md`](../README.md).
