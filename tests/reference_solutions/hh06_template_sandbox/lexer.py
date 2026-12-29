"""Reference implementation: Jinja-like template lexer."""

from __future__ import annotations

from dataclasses import dataclass


class TemplateSyntaxError(ValueError):
    """Raised on malformed template syntax."""


@dataclass(frozen=True)
class Token:
    kind: str  # "TEXT", "VAR", "BLOCK"
    value: str
    pos: int


def tokenize(template: str) -> list[Token]:
    if not isinstance(template, str):
        raise TemplateSyntaxError("Template must be a string")

    tokens: list[Token] = []
    i = 0
    n = len(template)
    text_buf: list[str] = []
    text_start = 0

    def flush_text() -> None:
        if text_buf:
            tokens.append(Token("TEXT", "".join(text_buf), text_start))
            text_buf.clear()

    while i < n:
        two = template[i : i + 2]
        if two in ("{{", "{%", "{#"):
            flush_text()
            tag_start = i
            close_delim = "}}" if two == "{{" else ("%}" if two == "{%" else "#}")
            end = template.find(close_delim, i + 2)
            if end == -1:
                raise TemplateSyntaxError(f"Unclosed tag '{two}' starting at {tag_start}")
            inner = template[i + 2 : end].strip()
            if two == "{{":
                tokens.append(Token("VAR", inner, tag_start))
            elif two == "{%":
                tokens.append(Token("BLOCK", inner, tag_start))
            # comments {# ... #} are skipped
            i = end + 2
            text_start = i
        else:
            if not text_buf:
                text_start = i
            text_buf.append(template[i])
            i += 1

    flush_text()
    return tokens
