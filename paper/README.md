# Research Paper Bundle (`paper/`, v2.1)

This directory contains the self-contained arXiv / Overleaf-ready LaTeX source, bibliography, sanitized wild-corpus manifest, programmatic booktabs tables, and pure-stdlib Okabe-Ito vector SVG figures for **Paper v2.1** (**52.54M normalized uncached + 207.30M cached = 259.84M gross benchmark tokens** [`140.46M` driver-logged equivalent] across 5 live evolutions and 779 evaluation runs completing a **symmetric `6 × 4 × 20` matrix** over **6 models, 3 families---Gemini, Claude, and OpenAI Codex---and 2 independent runtimes**, plus a **100-repository Wild OSS Corpus audit** [`533` files, `0` LLM tokens] and **3-repository real-world validation** of `agentmd v0.6.0`):

> **Turn-Budget Compression Dominates Self-Improving Coding Harnesses: Symmetric Cross-Family Causal Evidence, Wild OSS Audit, and Static-to-Causal Instruction Optimization**

## Directory Layout

- `main.tex` — Complete standard-package LaTeX manuscript (`article`, 11pt, standard TeX Live packages only; Algorithm 1 rendered cleanly with `booktabs`/`tabular` for zero extra Overleaf dependencies; Appendix B/C rendered via standard `verbatim`).
- `refs.bib` — 10 verified BibTeX references (`gloaguen2026evaluating`, `zhang2026rsibench`, `liu2026rsigalaxy`, `zhang2026obs2act`, `banerjee2026steergen`, `kim2025scaling`, `wei2026selfhpo`, `wang2026verse`, `holm1979simple`, `cliff1993dominance`).
- `data/wild_corpus_manifest.json` — Sanitized metadata-only manifest for the `N = 100` active flagship GitHub repositories (`repo`, `default_branch`, `commit_sha`, `stars`, `language`, `category`, `discovery_stratum`; zero third-party instruction bodies).
- `tables/table1_evolution_steering.tex` .. `tables/table10_multirepo_fix_vs_prune.tex` — Ten programmatically generated booktabs tables from `scripts/generate_paper_tables.py` (all numbers and footnotes computed deterministically from `all_metrics_digest_v21.json`).
- `figures/fig1_causal_ablation_n20.svg` .. `figures/fig6_wild_corpus_and_fix_vs_prune.svg` — Six programmatically generated pure-SVG Okabe-Ito vector figures from `scripts/generate_paper_figures.py`.

## Building an Overleaf-Ready `.zip` Bundle (Recommended)

Use `scripts/build_overleaf_zip.py` (Python 3.11+ standard library + `rsvg-convert -f pdf`) to convert all six vector SVGs to vector PDFs inside a clean temporary staging directory, verify `%PDF-` headers and path hygiene, and emit a flat 25-entry archive with `main.tex` at the zip root (keeping `.pdf` and `.zip` artifacts out of git):

```sh
python3 scripts/build_overleaf_zip.py \
  --paper-dir paper \
  --out ./out/agentmd-paper-v2.1-overleaf.zip
```

Upload the resulting `.zip` directly to Overleaf (**New Project -> Upload Project**), set compiler to `pdfLaTeX`, and compile `main.tex` immediately with zero `--shell-escape` required.

## Compiling Locally to PDF (TeX Live or arXiv)

`pdflatex` cannot directly embed raw `.svg` files with `graphicx`. Convert the six vector SVGs to vector PDFs first (`main.tex` uses extensionless `\includegraphics[width=\linewidth]{figures/fig...}`, so `pdflatex` automatically picks up `.pdf` once converted):

### Option A: `rsvg-convert` (fast)

```sh
cd paper
for f in figures/*.svg; do
  rsvg-convert -f pdf -o "${f%.svg}.pdf" "$f"
done
latexmk -pdf -interaction=nonstopmode main.tex
```

### Option B: Inkscape

```sh
cd paper
for f in figures/*.svg; do
  inkscape "$f" --export-type=pdf --export-filename="${f%.svg}.pdf"
done
pdflatex main.tex && bibtex main && pdflatex main.tex && pdflatex main.tex
```

## Regenerating Digest, Tables & Figures

From the repository root (Python 3.11+ standard library only; zero external dependencies):

```sh
# Optional: re-audit the pinned N=100 Wild OSS manifest via read-only gh api (0 LLM tokens)
PYTHONPATH=src python3 scripts/audit_wild_corpus.py \
  --manifest paper/data/wild_corpus_manifest.json \
  --fetch-github \
  --cache-dir ./out/wild-cache \
  --out-dir ./out/wild-audit

# Build unified v2.1 digest with built-in accounting assertions
python3 scripts/build_paper_digest_v21.py \
  --runs-dir ./runs \
  --wild-corpus-digest ./out/wild-audit/wild_corpus_digest.json \
  --out ./out/all_metrics_digest_v21.json

# Regenerate all 10 booktabs tables and 6 Okabe-Ito vector SVGs
python3 scripts/generate_paper_tables.py \
  --digest ./out/all_metrics_digest_v21.json \
  --out-dir paper/tables

python3 scripts/generate_paper_figures.py \
  --digest ./out/all_metrics_digest_v21.json \
  --out-dir paper/figures

# Validate LaTeX syntax, escaping, references, citations, and path hygiene
python3 scripts/validate_latex.py paper/main.tex --bib paper/refs.bib
for f in paper/tables/*.tex; do
  python3 scripts/validate_latex.py "$f"
done
```

## Verification & Code Provenance

- Codebase: [`agentmd v0.6.0`](https://github.com/hoangperry/agentmd) (`agy-rsi-lab`, Python 3.11+ stdlib only, `dependencies = []`).
- Verify all 44 frozen tasks (starters fail, reference solutions pass):
  `PYTHONPATH=src python3 -m rsilab verify-tasks --suite all`
- Run unit and offline end-to-end tests:
  `PYTHONPATH=src python3 -m unittest discover -s tests -v`
