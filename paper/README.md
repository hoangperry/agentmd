# Research Paper Bundle (`paper/`, v2.0)

This directory contains the self-contained arXiv / Overleaf-ready LaTeX source, bibliography, programmatic booktabs tables, and pure-stdlib Okabe-Ito vector SVG figures for **v2.0** (**76.09M benchmark tokens** across 5 live evolutions and 728 evaluation runs spanning **6 models, 3 families---Gemini, Claude, and OpenAI Codex---and 2 independent runtimes**, plus **4.12M real-repository tokens** validating `agentmd v0.5`):

> **Turn-Budget Compression Dominates Self-Improving Coding Harnesses: Cross-Family Causal Evidence, Mechanistic Telemetry, and Automated Instruction Pruning**

## Directory Layout

- `main.tex` — Complete standard-package LaTeX manuscript (`article`, 11pt, standard TeX Live packages only; Algorithm 1 rendered cleanly with `booktabs`/`tabular` for zero extra Overleaf dependencies).
- `refs.bib` — 10 verified BibTeX references (`gloaguen2026evaluating`, `zhang2026rsibench`, `liu2026rsigalaxy`, `zhang2026obs2act`, `banerjee2026steergen`, `kim2025scaling`, `wei2026selfhpo`, `wang2026verse`, `holm1979simple`, `cliff1993dominance`).
- `tables/table1_evolution_steering.tex` .. `tables/table8_real_repo_and_comparison.tex` — Eight programmatically generated booktabs tables from `scripts/generate_paper_tables.py` (all numbers and footnotes computed dynamically from `all_metrics_digest_v2.json`).
- `figures/fig1_causal_ablation_n20.svg` .. `figures/fig5_mechanistic_turns_cache.svg` — Five programmatically generated pure-SVG Okabe-Ito vector figures from `scripts/generate_paper_figures.py`.

## Building an Overleaf-Ready `.zip` Bundle (Recommended)

Use `scripts/build_overleaf_zip.py` (Python 3.11+ standard library + `rsvg-convert -f pdf`) to convert all five vector SVGs to vector PDFs inside a clean temporary staging directory, verify `%PDF-` headers and path hygiene, and emit a flat archive with `main.tex` at the zip root (keeping `.pdf` and `.zip` artifacts out of git):

```sh
python3 scripts/build_overleaf_zip.py \
  --paper-dir paper \
  --out ./out/agentmd-paper-v2.0-overleaf.zip
```

Upload the resulting `.zip` directly to Overleaf (**New Project -> Upload Project**), set compiler to `pdfLaTeX`, and compile `main.tex` immediately with zero `--shell-escape` required.

## Compiling Locally to PDF (TeX Live or arXiv)

`pdflatex` cannot directly embed raw `.svg` files with `graphicx`. Convert the five vector SVGs to vector PDFs first (`main.tex` uses extensionless `\includegraphics[width=\linewidth]{figures/fig...}`, so `pdflatex` automatically picks up `.pdf` once converted):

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
python3 scripts/build_paper_digest_v2.py \
  --runs-dir /path/to/runs \
  --real-trial-dir /path/to/real-trial \
  --v05-trial-dir /path/to/v05-trial \
  --out /path/to/all_metrics_digest_v2.json

python3 scripts/generate_paper_tables.py \
  --digest /path/to/all_metrics_digest_v2.json \
  --out-dir paper/tables

python3 scripts/generate_paper_figures.py \
  --digest /path/to/all_metrics_digest_v2.json \
  --out-dir paper/figures

python3 scripts/validate_latex.py paper/main.tex --bib paper/refs.bib
for f in paper/tables/*.tex; do
  python3 scripts/validate_latex.py "$f"
done
```

## Verification & Code Provenance

- Codebase: [`agentmd v0.5.0`](https://github.com/hoangperry/agentmd) (`agy-rsi-lab`, Python 3.11+ stdlib only, `dependencies = []`).
- Verify all 44 frozen tasks (starters fail, reference solutions pass):
  `PYTHONPATH=src python3 -m rsilab verify-tasks --suite all`
- Run unit and offline end-to-end tests:
  `PYTHONPATH=src python3 -m unittest discover -s tests -v`
