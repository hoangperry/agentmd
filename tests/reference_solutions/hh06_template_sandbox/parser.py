"""Reference implementation: AST parser for sandboxed Jinja-like templates and expressions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from lexer import TemplateSyntaxError, Token


# --- Template Block AST Nodes ---
@dataclass(frozen=True)
class TextNode:
    text: str


@dataclass(frozen=True)
class FilterCall:
    name: str
    args: tuple[Any, ...]


@dataclass(frozen=True)
class VarNode:
    expr: Any
    filters: tuple[FilterCall, ...]


@dataclass(frozen=True)
class IfNode:
    branches: tuple[tuple[Any, tuple[Any, ...]], ...]  # ((cond_expr, body), ...)
    else_body: tuple[Any, ...]


@dataclass(frozen=True)
class ForNode:
    target: str
    iterable_expr: Any
    body: tuple[Any, ...]


# --- Expression AST Nodes ---
@dataclass(frozen=True)
class LitExpr:
    value: Any


@dataclass(frozen=True)
class NameExpr:
    name: str


@dataclass(frozen=True)
class AttrExpr:
    obj: Any
    attr: str


@dataclass(frozen=True)
class SubscriptExpr:
    obj: Any
    index: Any


@dataclass(frozen=True)
class CallExpr:
    callee: Any
    args: tuple[Any, ...]


@dataclass(frozen=True)
class UnaryExpr:
    op: str
    operand: Any


@dataclass(frozen=True)
class BinExpr:
    op: str
    left: Any
    right: Any


# --- Expression Lexer & Parser ---
@dataclass(frozen=True)
class _ETok:
    kind: str  # IDENT, NUM, STR, OP, PUNCT, EOF
    val: Any
    pos: int


def _lex_expr(src: str) -> list[_ETok]:
    out: list[_ETok] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch.isspace():
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            start = i
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                if src[i] == "\\" and i + 1 < n:
                    esc = src[i + 1]
                    buf.append({"n": "\n", "t": "\t", "r": "\r"}.get(esc, esc))
                    i += 2
                    continue
                if src[i] == quote:
                    i += 1
                    closed = True
                    break
                buf.append(src[i])
                i += 1
            if not closed:
                raise TemplateSyntaxError(f"Unterminated string literal at {start}")
            out.append(_ETok("STR", "".join(buf), start))
            continue
        if ch.isdigit():
            start = i
            while i < n and src[i].isdigit():
                i += 1
            out.append(_ETok("NUM", int(src[start:i]), start))
            continue
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (src[i].isalnum() or src[i] == "_"):
                i += 1
            out.append(_ETok("IDENT", src[start:i], start))
            continue
        if src[i : i + 2] in ("==", "!=", "<=", ">="):
            out.append(_ETok("OP", src[i : i + 2], i))
            i += 2
            continue
        if ch in "<>":
            out.append(_ETok("OP", ch, i))
            i += 1
            continue
        if ch in ".|()[],":
            out.append(_ETok("PUNCT", ch, i))
            i += 1
            continue
        raise TemplateSyntaxError(f"Unexpected character {ch!r} in expression {src!r}")
    out.append(_ETok("EOF", None, n))
    return out


class _ExprParser:
    def __init__(self, tokens: list[_ETok]) -> None:
        self.tokens = tokens
        self.pos = 0

    def _cur(self) -> _ETok:
        return self.tokens[self.pos]

    def _peek(self, off: int = 1) -> _ETok:
        idx = self.pos + off
        return self.tokens[idx] if idx < len(self.tokens) else self.tokens[-1]

    def _eat(self, kind: str | None = None, val: Any = None) -> _ETok:
        tok = self._cur()
        if kind is not None and tok.kind != kind:
            raise TemplateSyntaxError(f"Expected {kind} ({val}), got {tok.kind} ({tok.val!r})")
        if val is not None and tok.val != val:
            raise TemplateSyntaxError(f"Expected {val!r}, got {tok.val!r}")
        self.pos += 1
        return tok

    def parse_var_with_filters(self) -> tuple[Any, tuple[FilterCall, ...]]:
        expr = self.parse_or()
        filters: list[FilterCall] = []
        while self._cur().kind == "PUNCT" and self._cur().val == "|":
            self.pos += 1
            fname = str(self._eat("IDENT").val)
            args: list[Any] = []
            if self._cur().kind == "PUNCT" and self._cur().val == "(":
                self.pos += 1
                if not (self._cur().kind == "PUNCT" and self._cur().val == ")"):
                    while True:
                        args.append(self.parse_or())
                        if self._cur().kind == "PUNCT" and self._cur().val == ",":
                            self.pos += 1
                            continue
                        break
                self._eat("PUNCT", ")")
            filters.append(FilterCall(fname, tuple(args)))
        if self._cur().kind != "EOF":
            raise TemplateSyntaxError(f"Unexpected trailing token {self._cur().val!r}")
        return expr, tuple(filters)

    def parse_full_expr(self) -> Any:
        expr = self.parse_or()
        if self._cur().kind != "EOF":
            raise TemplateSyntaxError(f"Unexpected trailing token {self._cur().val!r}")
        return expr

    def parse_or(self) -> Any:
        node = self.parse_and()
        while self._cur().kind == "IDENT" and self._cur().val == "or":
            self.pos += 1
            node = BinExpr("or", node, self.parse_and())
        return node

    def parse_and(self) -> Any:
        node = self.parse_not()
        while self._cur().kind == "IDENT" and self._cur().val == "and":
            self.pos += 1
            node = BinExpr("and", node, self.parse_not())
        return node

    def parse_not(self) -> Any:
        if self._cur().kind == "IDENT" and self._cur().val == "not":
            self.pos += 1
            return UnaryExpr("not", self.parse_not())
        return self.parse_compare()

    def parse_compare(self) -> Any:
        node = self.parse_postfix()
        if self._cur().kind == "OP":
            op = str(self._eat("OP").val)
            return BinExpr(op, node, self.parse_postfix())
        if self._cur().kind == "IDENT" and self._cur().val == "in":
            self.pos += 1
            return BinExpr("in", node, self.parse_postfix())
        if self._cur().kind == "IDENT" and self._cur().val == "not" and self._peek().kind == "IDENT" and self._peek().val == "in":
            self.pos += 2
            return BinExpr("not in", node, self.parse_postfix())
        return node

    def parse_postfix(self) -> Any:
        node = self.parse_primary()
        while True:
            if self._cur().kind == "PUNCT" and self._cur().val == ".":
                self.pos += 1
                attr = str(self._eat("IDENT").val)
                node = AttrExpr(node, attr)
            elif self._cur().kind == "PUNCT" and self._cur().val == "[":
                self.pos += 1
                idx_expr = self.parse_or()
                self._eat("PUNCT", "]")
                node = SubscriptExpr(node, idx_expr)
            elif self._cur().kind == "PUNCT" and self._cur().val == "(":
                self.pos += 1
                args: list[Any] = []
                if not (self._cur().kind == "PUNCT" and self._cur().val == ")"):
                    while True:
                        args.append(self.parse_or())
                        if self._cur().kind == "PUNCT" and self._cur().val == ",":
                            self.pos += 1
                            continue
                        break
                self._eat("PUNCT", ")")
                node = CallExpr(node, tuple(args))
            else:
                break
        return node

    def parse_primary(self) -> Any:
        tok = self._cur()
        if tok.kind == "PUNCT" and tok.val == "(":
            self.pos += 1
            expr = self.parse_or()
            self._eat("PUNCT", ")")
            return expr
        if tok.kind in ("NUM", "STR"):
            self.pos += 1
            return LitExpr(tok.val)
        if tok.kind == "IDENT":
            self.pos += 1
            if tok.val in ("true", "True"):
                return LitExpr(True)
            if tok.val in ("false", "False"):
                return LitExpr(False)
            if tok.val in ("none", "None"):
                return LitExpr(None)
            return NameExpr(tok.val)
        raise TemplateSyntaxError(f"Unexpected token {tok.kind} ({tok.val!r}) in expression")


def parse_expression(src: str) -> Any:
    return _ExprParser(_lex_expr(src)).parse_full_expr()


def parse_var_expression(src: str) -> tuple[Any, tuple[FilterCall, ...]]:
    return _ExprParser(_lex_expr(src)).parse_var_with_filters()


def parse(tokens: list[Token]) -> list[Any]:
    pos = 0
    n = len(tokens)

    def parse_block(stop_tags: set[str]) -> tuple[list[Any], str | None, str]:
        nonlocal pos
        nodes: list[Any] = []
        while pos < n:
            tok = tokens[pos]
            if tok.kind == "TEXT":
                nodes.append(TextNode(tok.value))
                pos += 1
            elif tok.kind == "VAR":
                if not tok.value:
                    raise TemplateSyntaxError(f"Empty variable tag at {tok.pos}")
                expr, filters = parse_var_expression(tok.value)
                nodes.append(VarNode(expr, filters))
                pos += 1
            elif tok.kind == "BLOCK":
                parts = tok.value.split(None, 1)
                if not parts:
                    raise TemplateSyntaxError(f"Empty block tag at {tok.pos}")
                kw = parts[0]
                rest = parts[1].strip() if len(parts) > 1 else ""
                if kw in stop_tags:
                    pos += 1
                    return nodes, kw, rest
                if kw == "if":
                    if not rest:
                        raise TemplateSyntaxError(f"Missing condition in if at {tok.pos}")
                    pos += 1
                    branches: list[tuple[Any, tuple[Any, ...]]] = []
                    cur_cond = parse_expression(rest)
                    body, end_kw, end_rest = parse_block({"elif", "else", "endif"})
                    branches.append((cur_cond, tuple(body)))
                    while end_kw == "elif":
                        if not end_rest:
                            raise TemplateSyntaxError("Missing condition in elif")
                        c = parse_expression(end_rest)
                        b, end_kw, end_rest = parse_block({"elif", "else", "endif"})
                        branches.append((c, tuple(b)))
                    else_body: list[Any] = []
                    if end_kw == "else":
                        else_body, end_kw, _ = parse_block({"endif"})
                    if end_kw != "endif":
                        raise TemplateSyntaxError("Unclosed {% if %} block (missing {% endif %})")
                    nodes.append(IfNode(tuple(branches), tuple(else_body)))
                elif kw == "for":
                    if " in " not in rest:
                        raise TemplateSyntaxError(f"Invalid for loop syntax: {tok.value!r}")
                    target_raw, iter_raw = rest.split(" in ", 1)
                    target = target_raw.strip()
                    if not target.isidentifier() or target.startswith("_"):
                        raise TemplateSyntaxError(f"Invalid for loop target variable: {target!r}")
                    iter_expr = parse_expression(iter_raw.strip())
                    pos += 1
                    body, end_kw, _ = parse_block({"endfor"})
                    if end_kw != "endfor":
                        raise TemplateSyntaxError("Unclosed {% for %} block (missing {% endfor %})")
                    nodes.append(ForNode(target, iter_expr, tuple(body)))
                else:
                    raise TemplateSyntaxError(f"Unexpected block tag '{kw}' at {tok.pos}")
            else:
                raise TemplateSyntaxError(f"Unknown token kind: {tok.kind!r}")
        return nodes, None, ""

    root_nodes, end_kw, _ = parse_block(set())
    if end_kw is not None:
        raise TemplateSyntaxError(f"Unexpected block tag '{end_kw}'")
    return root_nodes
