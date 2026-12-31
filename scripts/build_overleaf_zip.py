#!/usr/bin/env python3
"""Pure-stdlib Overleaf-ready .zip builder for the agy-rsi-lab workshop paper.

Converts paper/figures/*.svg -> figures/*.pdf inside a temporary staging
directory via `rsvg-convert -f pdf` (shell=False), copies main.tex, refs.bib,
README.md, tables/*.tex, and figures/*.svg, checks PDF headers, dot/stray files,
and text hygiene (zero personal home paths or local file URIs), and emits a flat
Overleaf-ready archive with main.tex at the zip root.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

_FORBIDDEN_TEXT_RE = re.compile(
    r"(file:\x2f\x2f|(?<![A-Za-z0-9_])/(?:Users|home|tmp)/[A-Za-z0-9._-]+|[A-Za-z]:\\Users\\[A-Za-z0-9._-]+)"
)
_TEXT_SUFFIXES = frozenset({".tex", ".bib", ".md", ".svg"})


def _check_text_hygiene(stage_root: Path) -> list[str]:
    errors: list[str] = []
    for path in sorted(stage_root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(stage_root).as_posix()
        if any(part.startswith(".") for part in path.relative_to(stage_root).parts):
            errors.append(f"Forbidden dotfile in staged bundle: {rel}")
            continue
        if path.suffix.lower() not in _TEXT_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            match = _FORBIDDEN_TEXT_RE.search(line)
            if match:
                errors.append(
                    f"Hygiene violation in {rel}:{lineno}: matched '{match.group(1)}'"
                )
    return errors


def _convert_svg_to_pdf(svg_path: Path, pdf_path: Path) -> None:
    rsvg = shutil.which("rsvg-convert")
    if not rsvg:
        raise RuntimeError("rsvg-convert binary not found in PATH")
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [rsvg, "-f", "pdf", "-o", str(pdf_path), str(svg_path)],
        shell=False,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"rsvg-convert failed on {svg_path.name} (exit {proc.returncode}): "
            f"{proc.stderr.strip()}"
        )
    if not pdf_path.is_file():
        raise RuntimeError(f"Expected PDF was not created: {pdf_path}")
    header = pdf_path.read_bytes()[:5]
    if header != b"%PDF-":
        raise RuntimeError(
            f"Invalid PDF header in {pdf_path.name}: expected b'%PDF-', got {header!r}"
        )


def build_overleaf_zip(paper_dir: Path, out_zip: Path) -> list[str]:
    """Stage, verify, and package an Overleaf-ready flat zip archive."""
    paper_dir = paper_dir.resolve()
    out_zip = out_zip.resolve()

    if not paper_dir.is_dir():
        raise FileNotFoundError(f"Paper directory not found: {paper_dir}")

    required_root_files = ("main.tex", "refs.bib", "README.md")
    for fname in required_root_files:
        if not (paper_dir / fname).is_file():
            raise FileNotFoundError(f"Required file missing: {paper_dir / fname}")

    tables_dir = paper_dir / "tables"
    figures_dir = paper_dir / "figures"
    tex_tables = sorted(
        p for p in tables_dir.glob("*.tex") if p.is_file() and not p.name.startswith(".")
    )
    svg_figures = sorted(
        p for p in figures_dir.glob("*.svg") if p.is_file() and not p.name.startswith(".")
    )
    if not tex_tables:
        raise FileNotFoundError(f"No .tex tables found in {tables_dir}")
    if not svg_figures:
        raise FileNotFoundError(f"No .svg figures found in {figures_dir}")

    with tempfile.TemporaryDirectory(prefix="overleaf_bundle_") as tmp:
        stage = Path(tmp)
        (stage / "tables").mkdir(parents=True, exist_ok=True)
        (stage / "figures").mkdir(parents=True, exist_ok=True)

        # Copy root manuscript files
        for fname in required_root_files:
            shutil.copy2(paper_dir / fname, stage / fname)

        # Copy tables
        for tbl in tex_tables:
            shutil.copy2(tbl, stage / "tables" / tbl.name)

        # Copy SVGs and render vector PDFs into staged figures/
        for svg in svg_figures:
            shutil.copy2(svg, stage / "figures" / svg.name)
            out_pdf = stage / "figures" / f"{svg.stem}.pdf"
            _convert_svg_to_pdf(svg, out_pdf)

        # Verify zero dotfiles, zero stray artifacts, and clean text hygiene
        hygiene_errors = _check_text_hygiene(stage)
        if hygiene_errors:
            raise ValueError("Staged bundle failed hygiene checks:\n" + "\n".join(hygiene_errors))

        # Collect deterministic archive entries (main.tex at zip root)
        staged_files = sorted(p for p in stage.rglob("*") if p.is_file())
        out_zip.parent.mkdir(parents=True, exist_ok=True)
        archived_names: list[str] = []
        with zipfile.ZipFile(out_zip, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for fpath in staged_files:
                arcname = fpath.relative_to(stage).as_posix()
                zf.write(fpath, arcname=arcname)
                archived_names.append(arcname)

    return archived_names


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build a flat Overleaf-ready .zip bundle with pre-converted vector PDF figures."
    )
    parser.add_argument(
        "--paper-dir",
        default="paper",
        help="Path to the paper source directory (default: paper).",
    )
    parser.add_argument(
        "--out",
        required=True,
        help="Output path for the Overleaf-ready .zip archive.",
    )
    args = parser.parse_args(argv)

    try:
        entries = build_overleaf_zip(Path(args.paper_dir), Path(args.out))
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(f"Built Overleaf zip: {args.out} ({len(entries)} files)")
    for name in entries:
        print(f"  - {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
