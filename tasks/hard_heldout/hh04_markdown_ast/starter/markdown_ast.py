"""Markdown-to-HTML compiler (incomplete starter)."""

from __future__ import annotations

import re


def render_markdown(text: str) -> str:
    # BUG: naive regexes, no nesting, no reference links, no XSS sanitization!
    lines = text.splitlines()
    out: list[str] = []
    for line in lines:
        if line.startswith("# "):
            out.append(f"<h1>{line[2:]}</h1>")
        elif line.strip():
            s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", line)
            s = re.sub(r"\*(.+?)\*", r"<em>\1</em>", s)
            s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', s)
            out.append(f"<p>{s}</p>")
    return "\n".join(out)
