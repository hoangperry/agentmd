# Workshop Paper Bundle (`paper/`, v1.1)

This directory contains the self-contained arXiv / Overleaf-ready LaTeX source, bibliography, programmatic booktabs tables, and pure-stdlib Okabe-Ito vector SVG figures for **v1.1** (including Claude Sonnet 5.5 cross-family transfer across **40.89M clean tokens**, 5 live evolutions, and 656 evaluation runs across 5 models and 2 families):

> **Turn-Budget Compression Dominates Self-Improving Coding Harnesses: Multi-Tier Causal Evidence and the Two Faces of the Human Checklist Tax**

## Directory Layout

- `main.tex` — Complete standard-package LaTeX manuscript (`article`, 11pt, standard TeX Live packages only; no `listings` dependency).
- `refs.bib` — BibTeX bibliography for all cited works.
- `tables/table1_evolution_steering.tex` .. `tables/table6_cross_family_claude.tex` — Six programmatically generated booktabs tables from `scripts/generate_paper_tables.py` (all numbers and footnotes computed dynamically from `all_metrics_digest.json`).
- `figures/fig1_causal_ablation_n20.svg` .. `figures/fig4_cross_family_transfer.svg` — Four programmatically generated pure-SVG vector figures from `scripts/generate_paper_figures.py`.

## Building an Overleaf-Ready `.zip` Bundle (Recommended)

Use `scripts/build_overleaf_zip.py` (Python 3.11+ standard library + `rsvg-convert -f pdf`) to convert all four vector SVGs to vector PDFs inside a clean temporary staging directory, verify `%PDF-` headers and path hygiene, and emit a flat archive with `main.tex` at the zip root (keeping `.pdf` and `.zip` artifacts out of git):

```sh
python3 scripts/build_overleaf_zip.py \
  --paper-dir paper \
  --out /tmp/agy-rsi-lab-workshop-paper-v1.1-overleaf.zip
```

Upload the resulting `.zip` directly to Overleaf (**New Project -> Upload Project**), set compiler to `pdfLaTeX`, and compile `main.tex` immediately with zero `--shell-escape` required.

## Compiling Locally to PDF (TeX Live or arXiv)

`pdflatex` cannot directly embed raw `.svg` files with `graphicx`. Convert the four vector SVGs to vector PDFs first (`main.tex` uses extensionless `\includegraphics[width=\linewidth]{figures/fig...}`, so `pdflatex` automatically picks up `.pdf` once converted):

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

- Codebase baseline: `agy-rsi-lab v0.3` (data commit `d332db39f48540272bda91d4071fb3f0d6c36b42`; manuscript upgraded to `v1.1`).
- Verify all 44 frozen tasks (starters fail, reference solutions pass):
  `PYTHONPATH=src python3 -m rsilab verify-tasks --suite all`
- Run unit and offline end-to-end tests:
  `PYTHONPATH=src python3 -m unittest discover -s tests -v`
