#!/usr/bin/env python3
"""Pure-stdlib LaTeX static validator for agy-rsi-lab paper tables and manuscripts.

Escaping & syntax rules checked:
1. Balanced `{` and `}` braces (ignoring escaped `\\{`, `\\}` and LaTeX `%` comments).
2. Balanced `\\begin{env}` and `\\end{env}` environments with proper nesting.
3. Zero unescaped bare `%` (non-comment `%` preceded by non-whitespace and non-`\\`)
   and zero unescaped bare `_` in text mode (outside math mode `$...$`, `$$...$$`,
   `\\(...\\)`, `\\[...\\]`, and outside identifier/verbatim-style arguments of
   `\\label{}`, `\\ref{}`, `\\eqref{}`, `\\pageref{}`, `\\autoref{}`, `\\cref{}`,
   `\\cite{}`, `\\citep{}`, `\\citet{}`, `\\url{}`, `\\href{}{}`, `\\includegraphics{}`,
   `\\input{}`, `\\bibliography{}`, `\\verb|...|`).
4. Every `\\ref{key}` and `\\eqref{key}` matches a declared `\\label{key}` in the file.
5. When `--bib <path>` is passed, every `\\cite`/`\\citep`/`\\citet` key exists in the `.bib` file.
6. Zero personal absolute home paths (macOS/Linux/Windows home dirs) or local file URIs.
7. When `--summary <paper_summary.json>` is passed, verifies valid JSON structure.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_ENV_RE = re.compile(r"\\(begin|end)\{([A-Za-z0-9_*]+)\}")
_LABEL_RE = re.compile(r"\\label\{([^}]+)\}")
_REF_RE = re.compile(r"\\(?:eq)?ref\{([^}]+)\}")
_CITE_RE = re.compile(r"\\cite[pt]?(?:\[[^\]]*\])*\{([^}]+)\}")
_BIB_ENTRY_RE = re.compile(r"@\s*[A-Za-z]+\s*\{\s*([^,\s]+)\s*,")
_PERSONAL_PATH_RE = re.compile(
    r"(file:\x2f\x2f|(?<![A-Za-z0-9_])/(?:Users|home)/[A-Za-z0-9._-]+|[A-Za-z]:\\Users\\[A-Za-z0-9._-]+)"
)

# Commands whose brace argument is an identifier/path where bare `_` is valid in LaTeX.
_UNDERSCORE_EXEMPT_CMDS: frozenset[str] = frozenset(
    {
        "label",
        "ref",
        "eqref",
        "pageref",
        "autoref",
        "cref",
        "Cref",
        "cite",
        "citep",
        "citet",
        "citealp",
        "citeauthor",
        "citeyear",
        "url",
        "href",
        "includegraphics",
        "input",
        "include",
        "bibliography",
        "bibliographystyle",
    }
)


def _is_escaped(line: str, idx: int) -> bool:
    """Return True if character at line[idx] is preceded by an odd number of backslashes."""
    bs = 0
    j = idx - 1
    while j >= 0 and line[j] == "\\":
        bs += 1
        j -= 1
    return (bs % 2) == 1


def _strip_verbatim_contents(text: str) -> str:
    """Replace lines inside \\begin{verbatim}...\\end{verbatim} with empty lines (preserving line numbers)."""
    out_lines: list[str] = []
    in_verb = False
    for line in text.splitlines():
        if not in_verb:
            if r"\begin{verbatim}" in line:
                in_verb = True
                if r"\end{verbatim}" in line:
                    in_verb = False
                    out_lines.append(r"\begin{verbatim}\end{verbatim}")
                else:
                    out_lines.append(r"\begin{verbatim}")
            else:
                out_lines.append(line)
        else:
            if r"\end{verbatim}" in line:
                in_verb = False
                out_lines.append(r"\end{verbatim}")
            else:
                out_lines.append("")
    return "\n".join(out_lines)


def _split_comment_and_check_bare_percent(text: str) -> tuple[str, list[str]]:
    """Strip genuine LaTeX comments while flagging unescaped bare `%` attached to text/numbers."""
    cleaned_lines: list[str] = []
    errors: list[str] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        cut_idx: int | None = None
        i = 0
        n = len(line)
        while i < n:
            if line[i] == "%" and not _is_escaped(line, i):
                # Genuine comment: start of line or preceded by whitespace.
                if i == 0 or line[i - 1].isspace():
                    cut_idx = i
                    break
                # Attached directly to text/digit/punctuation -> accidental unescaped bare %.
                errors.append(
                    f"Line {lineno}: unescaped bare '%' in text mode (use '\\%'): {line.strip()[:80]}"
                )
                cut_idx = i
                break
            i += 1
        cleaned_lines.append(line if cut_idx is None else line[:cut_idx])
    return "\n".join(cleaned_lines), errors


def _check_braces(code: str) -> list[str]:
    errors: list[str] = []
    depth = 0
    for lineno, line in enumerate(code.splitlines(), start=1):
        for i, ch in enumerate(line):
            if ch == "{" and not _is_escaped(line, i):
                depth += 1
            elif ch == "}" and not _is_escaped(line, i):
                depth -= 1
                if depth < 0:
                    errors.append(f"Line {lineno}: unmatched closing brace '}}'")
                    return errors
    if depth != 0:
        errors.append(f"Unbalanced braces: {depth} unclosed '{{' remaining at EOF")
    return errors


def _check_environments(code: str) -> list[str]:
    errors: list[str] = []
    stack: list[tuple[str, int]] = []
    for lineno, line in enumerate(code.splitlines(), start=1):
        for m in _ENV_RE.finditer(line):
            kind, env = m.group(1), m.group(2)
            if kind == "begin":
                stack.append((env, lineno))
            else:
                if not stack:
                    errors.append(f"Line {lineno}: unmatched \\end{{{env}}} with no open environment")
                else:
                    open_env, open_line = stack.pop()
                    if open_env != env:
                        errors.append(
                            f"Line {lineno}: environment mismatch — expected \\end{{{open_env}}} "
                            f"(opened line {open_line}), found \\end{{{env}}}"
                        )
    for open_env, open_line in stack:
        errors.append(f"Line {open_line}: unclosed \\begin{{{open_env}}}")
    return errors


def _check_unescaped_underscores(code: str) -> list[str]:
    """Flag bare unescaped `_` in text mode while respecting math mode and exempt command args."""
    errors: list[str] = []
    in_dollar = False
    in_double_dollar = False
    in_paren_math = False
    in_bracket_math = False
    # Track brace nesting inside an exempt command argument (e.g. \label{tab:a_b})
    exempt_brace_depth = 0
    pending_exempt_args = 0

    for lineno, line in enumerate(code.splitlines(), start=1):
        i = 0
        n = len(line)
        while i < n:
            ch = line[i]

            # Handle backslash commands / math delimiters
            if ch == "\\" and not _is_escaped(line, i):
                if i + 1 < n:
                    nxt = line[i + 1]
                    if nxt == "(":
                        in_paren_math = True
                        i += 2
                        continue
                    if nxt == ")":
                        in_paren_math = False
                        i += 2
                        continue
                    if nxt == "[":
                        in_bracket_math = True
                        i += 2
                        continue
                    if nxt == "]":
                        in_bracket_math = False
                        i += 2
                        continue
                    if nxt in {"_", "%", "$", "{", "}", "\\", "&", "#"}:
                        i += 2
                        continue
                    if nxt.isalpha():
                        j = i + 1
                        while j < n and line[j].isalpha():
                            j += 1
                        cmd = line[i + 1 : j]
                        if cmd == "verb" and j < n:
                            delim = line[j]
                            end_v = line.find(delim, j + 1)
                            i = (end_v + 1) if end_v != -1 else n
                            continue
                        if cmd in _UNDERSCORE_EXEMPT_CMDS:
                            pending_exempt_args = 1
                        i = j
                        continue
                i += 1
                continue

            # Skip optional [...] argument directly preceding an exempt command's {...}
            if pending_exempt_args > 0 and exempt_brace_depth == 0:
                if ch == "[":
                    end_b = line.find("]", i + 1)
                    if end_b != -1:
                        i = end_b + 1
                        continue
                elif ch == "{":
                    exempt_brace_depth = 1
                    pending_exempt_args -= 1
                    i += 1
                    continue
                elif not ch.isspace():
                    pending_exempt_args = 0

            if exempt_brace_depth > 0:
                if ch == "{" and not _is_escaped(line, i):
                    exempt_brace_depth += 1
                elif ch == "}" and not _is_escaped(line, i):
                    exempt_brace_depth -= 1
                i += 1
                continue

            # Track $ and $$ math mode
            if ch == "$" and not _is_escaped(line, i):
                if i + 1 < n and line[i + 1] == "$" and not in_dollar:
                    in_double_dollar = not in_double_dollar
                    i += 2
                    continue
                if not in_double_dollar:
                    in_dollar = not in_dollar
                    i += 1
                    continue

            in_math = in_dollar or in_double_dollar or in_paren_math or in_bracket_math
            if ch == "_" and not in_math and not _is_escaped(line, i):
                errors.append(
                    f"Line {lineno}: unescaped bare '_' in text mode (use '\\_'): {line.strip()[:80]}"
                )
            i += 1

    return errors


def _check_refs_and_cites(
    code: str,
    bib_path: Path | None,
) -> list[str]:
    errors: list[str] = []
    labels = {m.group(1).strip() for m in _LABEL_RE.finditer(code)}
    for m in _REF_RE.finditer(code):
        key = m.group(1).strip()
        if key not in labels:
            errors.append(f"Unresolved reference \\ref{{{key}}} (no matching \\label{{{key}}})")

    if bib_path is not None:
        if not bib_path.is_file():
            errors.append(f"Bibliography file not found: {bib_path}")
        else:
            bib_text = bib_path.read_text(encoding="utf-8")
            bib_keys = {m.group(1).strip() for m in _BIB_ENTRY_RE.finditer(bib_text)}
            for m in _CITE_RE.finditer(code):
                raw_keys = m.group(1)
                for key in (k.strip() for k in raw_keys.split(",") if k.strip()):
                    if key not in bib_keys:
                        errors.append(f"Missing bibliography key '\\cite{{{key}}}' not in {bib_path.name}")
    return errors


def _check_personal_paths(raw_text: str) -> list[str]:
    errors: list[str] = []
    for lineno, line in enumerate(raw_text.splitlines(), start=1):
        match = _PERSONAL_PATH_RE.search(line)
        if match:
            errors.append(
                f"Line {lineno}: forbidden personal path or URI '{match.group(1)}'"
            )
    return errors


def validate_latex_file(
    tex_path: Path,
    *,
    bib_path: Path | None = None,
    summary_path: Path | None = None,
) -> list[str]:
    """Validate a LaTeX file and return a list of error strings (empty if valid)."""
    if not tex_path.is_file():
        return [f"LaTeX file not found: {tex_path}"]

    raw_text = tex_path.read_text(encoding="utf-8")
    errors: list[str] = []
    errors.extend(_check_personal_paths(raw_text))

    sanitized_text = _strip_verbatim_contents(raw_text)
    code, pct_errors = _split_comment_and_check_bare_percent(sanitized_text)
    errors.extend(pct_errors)
    errors.extend(_check_braces(code))
    errors.extend(_check_environments(code))
    errors.extend(_check_unescaped_underscores(code))
    errors.extend(_check_refs_and_cites(code, bib_path))

    if summary_path is not None:
        if not summary_path.is_file():
            errors.append(f"Summary JSON file not found: {summary_path}")
        else:
            try:
                parsed = json.loads(summary_path.read_text(encoding="utf-8"))
                if not isinstance(parsed, dict):
                    errors.append(f"Summary JSON must be an object: {summary_path}")
            except json.JSONDecodeError as exc:
                errors.append(f"Invalid summary JSON ({summary_path}): {exc}")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate LaTeX syntax, escaping, references, citations, and path hygiene."
    )
    parser.add_argument("tex_path", help="Path to .tex file to validate.")
    parser.add_argument("--bib", default=None, help="Optional path to .bib file for \\cite checks.")
    parser.add_argument(
        "--summary",
        default=None,
        help="Optional path to paper_summary.json.",
    )
    args = parser.parse_args(argv)

    tex_path = Path(args.tex_path)
    bib_path = Path(args.bib) if args.bib else None
    summary_path = Path(args.summary) if args.summary else None

    errors = validate_latex_file(tex_path, bib_path=bib_path, summary_path=summary_path)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    print(f"OK: {tex_path} passed all LaTeX validation checks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
