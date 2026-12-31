# Research Summary: Why Turn-Budget Prompts Beat Verbose Checklists

> **2-Minute Visual Brief** — Distilled from Paper v2.1 ([`paper/main.tex`](../paper/main.tex)): **52.54M normalized uncached + 207.30M cached = 259.84M gross benchmark tokens** (`140.46M` driver-logged equivalent) across **5 live evolutions** and **779 evaluation runs** completing a **symmetric `6 × 4 × 20` matrix** (`480` held-out runs across **6 models, 3 families, and 2 independent runtimes**: Gemini 4-tier ladder + Claude Sonnet 5.5 on `agy` + OpenAI Codex CLI on `codex`), paired with a **100-repository Wild OSS Corpus audit** (`533` files, `0` LLM tokens) and **3-repository real-world validation** (`12` verified tasks) of `agentmd v0.6.0`.

---

## TL;DR — 5 Empirical Laws for `AGENTS.md` & `CLAUDE.md`

1. **Law 1 — Turn-Budget Compression is the causal engine across 6/6 models:** Telling an agent *how to budget its turns* (4–6 turns total, single-turn parallel intake, batched edits, one-shot verification, stop-when-green) drives nearly all of the gain. Alone, `session_only` lifted Gemini Carbon accuracy **`+40.0pp`** (`45% -> 85%`, `p_H = 0.0308`), cut uncached tokens **`-31.6%` to `-50.5%`** across all 4 Gemini tiers (`p_H <= 0.0005`), eliminated Claude's checklist tax (`-13.2%` tokens `p_H = 0.0003`, `-21.1%` duration `p_H = 0.0120` vs textbook; `-53.0%` token CI width), and on **OpenAI Codex CLI `n = 20`** reached **`100%` accuracy (`20/20`, `0` timeouts)** while slashing gross tokens **`-62.7%`** (`p_H = 0.0003`), duration **`-43.6%`** (`p_H = 0.0003`), and turns **`-45.0%`** (`8.45 -> 4.65`) — plus **`-6.8%` normalized uncached tokens** (`p_H = 0.0015`, `δ = -1.00`) on zero-timeout strictly OOD tasks (`hh09..hh20`, `48/48 SUCCESS`).
2. **Law 2 — Human checklists tax ALL 6/6 models:** Under exact normalized accounting across all 6 `n = 20` models, `textbook_baseline` increases **duration (`+1.9%` to `+34.4%`)**, **gross tokens (`+4.0%` to `+15.0%`)**, and **output tokens (`+6.6%` to `+12.7%`)** on **6/6 models** — a Double Tax on 6/6 Claude replications (`+9.8%` to `+25.1%` tokens) and Codex (`+12.4%` dur `p_H = 0.0024`; `+3.7%` uncached on OOD `p_H = 0.0068`), and a KV-cache Latency Tax on 4/4 Gemini tiers (`+11.7%` to `+25.7%` cached reads).
3. **Law 3 — Extra scaffolding adds hidden normalized token cost on 6/6 models:** Full monolithic `h_r2` (`4,586` chars + wrapper) burns strictly more **normalized uncached tokens** than lean `session_only` (`2,715` chars) on **every single evaluated model** (`+2.8%` to `+15.9%` on Gemini; `+7.1%` at `p = 0.0003` on Claude `n = 20`; `+2.6%` at `p = 0.0043` on Codex `n = 20` and `+2.7%` at `p = 0.0376` on Codex OOD `n = 12`).
4. **Law 4 — Turns & KV-cache reads prove the mechanism with a perfect `6/6` headroom law (`ρ = -1.000`):** On Codex `n = 20` (`80` runs), turns correlate **`r = +0.9364`** (`ρ = +0.9241`) with gross tokens and **`r = +0.8435`** with OOD uncached tokens; cache reads correlate **`r = 0.9996`** with input tokens (`r = 0.99999` OOD). Across all **6/6** `n = 20` models, baseline KV-cache verbosity predicts `session_only` cache and gross cuts with a **perfect monotonic Spearman rank correlation of `ρ = -1.000`**, amortizing `h_r2`'s `2.69M`-token evolution cost in **3 gross / 199–308 OOD uncached tasks on Codex**, **77–170 tasks on Gemini**, and **438 tasks vs textbook on Claude**.
5. **Law 5 — Wild OSS instruction files are heavily taxed, and 0-token `fix` recovers 93.1% of causal `prune`'s uncached savings:** Across **100 flagship GitHub repos** (`61.74%` adoption among `149` screened; `533` files; median `13,283` chars/repo), **96%** lack turn budgets (`AMD007`), **82%** exceed `3,000` chars (`AMD001`), **63%** embed Checklist Tax directives (`AMD002`), and **100%** of multi-tool prose repos (`38/38`; `63/63` flat) drift across tools. On **3 untouched real repos** (`12` verified tasks), 0-token `agentmd fix` (`7.41ms`) recovers **`93.1%`** of causal `agentmd prune`'s uncached token savings (`59.2%` gross, `52.4%` duration; `100%` `AMD002` precision) and beats `prune` on a real unmodified `AGENTS.md` (`2nd-cam`), while `prune` rescues an expensive 134s pre-edit checklist timeout on `agy-rsi-lab`.

---

## Visual Evidence (6 Vector Charts)

### 1. Causal Surface Ablation (`hard_v2`, `n = 20`, Gemini Carbon)

![Six-variant causal surface ablation on Gemini Carbon (n=20)](../paper/figures/fig1_causal_ablation_n20.svg)

**What to look at:** Isolating only the 2.7 KB workflow protocol (`Session Only`) captures nearly the entire accuracy jump (`45% -> 85%`, `+40.0pp`, `p_H = 0.0308`) and delivers the largest uncached token (`-50.5%`) and duration (`-33.2%`) savings — whereas evolved rules alone (`45%`) and tool wrappers alone (`65%`, `p_H = 0.6506`) fail to reach significance. Both `Session Only` and `Evolved` solve **`11/12` (`91.7%`)** on strictly OOD tasks (`hh09--hh20`).

---

### 2. Symmetric `5 × 4 × 20` AGY Transfer Matrix (4 Gemini Tiers + Claude Sonnet 5.5)

![Symmetric 5x4x20 AGY transfer matrix across Gemini tiers and Claude Sonnet 5.5](../paper/figures/fig2_four_tier_ladder.svg)

**What to look at:** `Session Only` compresses all 4 Gemini tiers into a tight `30.3k–34.5k` uncached tokens/task band (`-31.6%` to `-50.5%`, all `p_H <= 0.0005`) and eliminates Claude Sonnet 5.5's `+12.2%` checklist tax (`-13.2%` tokens `p_H = 0.0003`, `-21.1%` duration `p_H = 0.0120` vs textbook) — while the purple brackets confirm the Scaffolding Overhead Paradox on all 5 `agy` models (`+0.8k` to `+5.5k` tok/task; Claude `p = 0.0003`).

---

### 3. Two Faces of the Human Checklist Tax Across 3 Model Families

![Two Faces of the Human Checklist Tax across Claude, Gemini, and Codex](../paper/figures/fig3_checklist_tax_two_faces.svg)

**What to look at:** All **11/11** plotted evaluations across all 3 families incur a positive wall-clock Latency Tax (`+1.9%` to `+34.4%`): **6/6** Claude replications and **Codex `n = 20`** (`+7.0%` gross, `+12.4%` dur `p_H = 0.0024`; `+3.7%` uncached on OOD `p_H = 0.0068`) land in the **Double Tax** quadrant, while **4/4** Gemini `n = 20` tiers land in the **Latency / KV-Cache Tax** quadrant.

---

### 4. Cross-Runtime Codex `n = 20` + OOD `n = 12` & 6/6 Normalized Verbosity Headroom

![Cross-runtime Codex n=20 transfer and 6-model normalized Baseline Verbosity Headroom](../paper/figures/fig4_cross_family_transfer.svg)

**What to look at:** Panel A shows full OpenAI Codex CLI `n = 20` transport-clean gross tokens (`-62.7%`, `100%` acc, `0` timeouts) and zero-timeout strictly OOD `n = 12` normalized uncached tokens (`-6.8%`, `p_H = 0.0015`, `δ = -1.00`; `Evolved` `+2.7%` vs `Session Only`, `p = 0.0376`). Panel B demonstrates the **perfect monotonic 6/6 Baseline Verbosity Headroom law (`ρ = -1.000`)** on both KV-cache reads and gross tokens across all 6 models, alongside Claude's `-53.0%` token / `-40.7%` duration 95% CI collapse.

---

### 5. Mechanistic Proof: Codex `n = 20` Turn Compression (`r = 0.9364`) & 6/6 KV-Cache Re-Reads

![Mechanistic proof of Turn-Budget Compression on Codex n=20 turns and 6/6 KV-cache reads](../paper/figures/fig5_mechanistic_turns_cache.svg)

**What to look at:** Panel A plots direct agentic tool turns vs gross tokens across all `80` transport-clean Codex `n = 20` runs: `Session Only` clusters inside the **4–6 turn budget** (`4.65` mean turns, `0` timeouts) vs `Seed` (`8.45`) and `Textbook` (`9.10`), with **`r = +0.9364` (`ρ = +0.9241`)** turns–gross and **`r = +0.8435`** OOD turns–uncached. Panel B proves `Textbook` inflates KV-cache prefix reads on **6/6** `n = 20` models (`+1.1%` to `+25.7%`), while `Session Only` slashes them up to `-44.6%` (Carbon) and `-67.5%` (Codex) and collapses timeouts (`55% -> 15%` Carbon; `5%/10% -> 0%` Codex).

---

### 6. Wild OSS Corpus Audit (`N = 100` Repos) & Static `fix` vs Causal `prune` (`N = 3` Real Repos)

![Wild OSS Corpus prevalence across 100 GitHub repos and static fix vs causal prune on 3 real repos](../paper/figures/fig6_wild_corpus_and_fix_vs_prune.svg)

**What to look at:** Panel A charts defect prevalence across `N = 100` flagship GitHub repos (`533` files; `AMD004` excluded due to partial-tree zero-clone inflation): `96%` lack turn budgets, `82%` exceed `3,000` chars, `63%` contain Checklist Tax, and `38/38` (`100%`) multi-tool prose repos drift. Panel B compares zero-token `agentmd fix` (`7.41ms`) against causal `agentmd prune` (`1.53M` tok) across `tech-sentiment-radar`, `agy-rsi-lab`, and `2nd-cam`: `fix` recovers **`93.1%`** uncached / **`59.2%`** gross / **`52.4%`** duration savings and beats `prune` on `2nd-cam` (`4/4` vs `3/4`), while `prune` rescues `agy-rsi-lab` (`0% -> 25%` acc, `-43.6%` gross).

---

## Symmetric `6 × 4 × 20` Normalized Matrix (`480` Held-Out Runs)

| Model (Driver) | Seed Acc / Unc / Gross / Dur | Textbook vs Seed (Gross / Dur) | `Session Only` vs Seed (Acc / Unc / Gross / Dur) | Full `Evolved` vs `Session Only` (Unc Overhead) |
| --- | --- | --- | --- | --- |
| **Gemini 4 Carbon** (`agy`) | `45%` · `1.39M` · `6.66M` · `3,540s` | **`+6.0%`** / **`+1.9%`** | **`85%`** · **`-50.5%`** · **`-45.9%`** · **`-33.2%`** | `+15.9%` (`+5.5k`/task) |
| **Gemini 4 Helium** (`agy`) | `85%` · `934k` · `3.36M` · `758s` | **`+6.9%`** / **`+34.4%`** | **`95%`** · **`-34.9%`** · **`-17.2%`** · `-9.1%` | `+2.8%` (`+0.8k`/task) |
| **Gemini 4 Hydrogen** (`agy`) | `95%` · `989k` · `4.08M` · `949s` | **`+15.0%`** / **`+8.1%`** | `90%` · **`-38.7%`** · **`-27.8%`** · **`-19.0%`** | `+6.8%` (`+2.1k`/task) |
| **Gemini 4 Neon** (`agy`) | `100%` · `1.01M` · `3.96M` · `1,795s` | **`+7.9%`** / **`+9.1%`** | **`100%`** · **`-31.6%`** · **`-22.5%`** · **`-11.9%`** | `+8.4%` (`+2.9k`/task) |
| **Claude Sonnet 5.5** (`agy`) | `90%` · `830k` · `3.10M` · `946s` | **`+4.0%`** (`+12.2%` unc) / **`+13.9%`** | `90%` (`11/12` OOD) · `-2.6%` (**`-13.2%` vs TB**) · `+0.6%` · `-10.2%` (**`-21.1%` vs TB**) | `+7.1%` (`+2.86k`/task, `p=0.0003`; `100%` acc) |
| **OpenAI Codex CLI** (`codex`)* | `95%` · `2.44M` · `33.72M` · `3,127s` | **`+7.0%`** / **`+12.4%`** (`p_H=0.0024`) | **`100%`** (`0` TO) · `-0.9%` (`-6.8%` OOD `p_H=0.0015`) · **`-62.7%`** · **`-43.6%`** | `+2.6%` (`p=0.0043`, `δ=+0.70`; `+18.6%` gross) |

*\*Transport-clean Codex `n = 20` replaces 3 simultaneous OS TCP reset errors (`hh09..hh11` under `session_only`); untouched raw sensitivity confirms `-65.5%` gross (`p_H = 0.0003`) and `-34.6%` duration (`p_H = 0.0006`).*

---

## Apply This Today: Closed-Loop `agentmd v0.6.0`

```sh
# 1. Instant static lint (GitHub Actions annotations / SARIF / JSON / text)
agentmd lint . --format github

# 2. Zero-token deterministic auto-fix (preview diff first, then --write)
agentmd fix . --dry-run

# 3. Sync one canonical AGENTS.md to CLAUDE.md, GEMINI.md, Cursor & Copilot (with CI drift check)
agentmd sync --all --write
agentmd sync --all --check

# 4. Mine dual-invariant verified regression tasks & causally prune runtime traps
agentmd mine --repo . --limit 6 --out .agentmd/mined
agentmd prune --tasks .agentmd/mined/tasks.json --driver codex --strategy leave-one-out
```

---

## Full Paper & Reproduction

- **Full LaTeX manuscript (v2.1):** [`paper/main.tex`](../paper/main.tex) — 10 booktabs tables, 6 Okabe-Ito vector figures, Algorithm 1, Wild OSS Corpus (`N = 100`), Multi-Repo `fix` vs `prune` (`N = 3`), and 7 explicit limitation disclosures.
- **Sanitized Wild OSS Corpus Manifest (`N = 100`):** [`paper/data/wild_corpus_manifest.json`](../paper/data/wild_corpus_manifest.json).
- **Compile PDF / Overleaf `.zip` bundle:** [`paper/README.md`](../paper/README.md).
- **Tooling & quickstart:** [`README.md`](../README.md).
