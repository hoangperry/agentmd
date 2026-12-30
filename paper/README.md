# Workshop Paper Bundle (`paper/`)

This directory contains the self-contained arXiv / Overleaf-ready LaTeX source, bibliography, programmatic booktabs tables, and pure-stdlib Okabe-Ito vector SVG figures for:

> **Turn-Budget Compression Dominates Self-Improving Coding Harnesses: Multi-Tier Causal Evidence and the Two Faces of the Human Checklist Tax**

## Directory Layout

- `main.tex` — Complete standard-package LaTeX manuscript (`article`, 11pt, standard TeX Live packages only).
- `refs.bib` — BibTeX bibliography for all cited works.
- `tables/table1_evolution_steering.tex` .. `tables/table5_r3_replication.tex` — Programmatically generated booktabs tables from `scripts/generate_paper_tables.py`.
- `figures/fig1_causal_ablation_n20.svg` .. `figures/fig3_checklist_tax_two_faces.svg` — Programmatically generated pure-SVG vector figures from `scripts/generate_paper_figures.py`.

## Compiling to PDF (Local TeX Live or arXiv)

`pdflatex` cannot directly embed raw `.svg` files with `graphicx`. Convert the three vector SVGs to vector PDFs first (`main.tex` uses extensionless `\includegraphics[width=\linewidth]{figures/fig...}`, so `pdflatex` automatically picks up `.pdf` once converted):

### Option A: `rsvg-convert` (recommended, fast)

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

### Option C: Overleaf

1. Upload the `paper/` folder to Overleaf (with `figures/*.pdf` pre-converted via Option A or B for instant compilation without `--shell-escape`).
2. Set the compiler to `pdfLaTeX` and main document to `main.tex`.
3. Alternatively, if you prefer direct `.svg` inclusion on Overleaf without pre-conversion, add `\usepackage{svg}` to `main.tex` and replace `\includegraphics` with `\includesvg` (Overleaf runs Inkscape automatically when `--shell-escape` is enabled, though pre-converted `.pdf` is required for arXiv submissions).

## Regenerating Tables & Figures from the Verified Metrics Digest

From the repository root (Python 3.11+ standard library only; zero external dependencies):

```sh
python3 scripts/generate_paper_figures.py \
  --digest /path/to/all_metrics_digest.json \
  --out-dir paper/figures

python3 scripts/generate_paper_tables.py \
  --digest /path/to/all_metrics_digest.json \
  --out-dir paper/tables

python3 scripts/validate_latex.py paper/main.tex --bib paper/refs.bib
for f in paper/tables/*.tex; do
  python3 scripts/validate_latex.py "$f"
done
```

## Verification & Code Provenance

- Codebase baseline: `agy-rsi-lab v0.3` at commit `d332db39f48540272bda91d4071fb3f0d6c36b42`.
- Verify all 44 frozen tasks (starters fail, reference solutions pass):
  `PYTHONPATH=src python3 -m rsilab verify-tasks --suite all`
- Run unit and offline end-to-end tests:
  `PYTHONPATH=src python3 -m unittest discover -s tests -v`
