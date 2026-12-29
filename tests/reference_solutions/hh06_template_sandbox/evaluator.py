"""Reference implementation: strictly sandboxed template evaluator."""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from typing import Any

from lexer import TemplateSyntaxError, tokenize
from parser import (
    AttrExpr,
    BinExpr,
    CallExpr,
    FilterCall,
    ForNode,
    IfNode,
    LitExpr,
    NameExpr,
    SubscriptExpr,
    TextNode,
    UnaryExpr,
    VarNode,
    parse,
)


class SandboxSecurityError(PermissionError):
    """Raised when a template attempts dunder/private access or forbidden calls."""


class RecursionLimitError(RuntimeError):
    """Raised when template block/expression nesting exceeds max_depth."""


class _SafeMarkup(str):
    """Marks a string as already HTML-escaped to prevent double-escaping."""


def _assert_safe_member(name: Any) -> None:
    if isinstance(name, str) and name.startswith("_"):
        raise SandboxSecurityError(f"Disallowed private/dunder member access: {name!r}")


def _eval_expr(expr: Any, env: dict[str, Any], depth: int, max_depth: int) -> Any:
    if depth > max_depth:
        raise RecursionLimitError(f"Expression depth exceeded max_depth={max_depth}")

    if isinstance(expr, LitExpr):
        return expr.value

    if isinstance(expr, NameExpr):
        _assert_safe_member(expr.name)
        return env.get(expr.name, None)

    if isinstance(expr, CallExpr):
        raise SandboxSecurityError("Calling arbitrary functions inside templates is forbidden")

    if isinstance(expr, AttrExpr):
        _assert_safe_member(expr.attr)
        target = _eval_expr(expr.obj, env, depth + 1, max_depth)
        if target is None:
            return None
        if isinstance(target, Mapping):
            return target.get(expr.attr, None)
        return getattr(target, expr.attr, None)

    if isinstance(expr, SubscriptExpr):
        target = _eval_expr(expr.obj, env, depth + 1, max_depth)
        key = _eval_expr(expr.index, env, depth + 1, max_depth)
        _assert_safe_member(key)
        if target is None:
            return None
        if isinstance(target, Mapping):
            return target.get(key, None)
        if isinstance(target, Sequence) and not isinstance(target, (str, bytes)):
            if isinstance(key, int) and -len(target) <= key < len(target):
                return target[key]
            return None
        if isinstance(key, str):
            return getattr(target, key, None)
        return None

    if isinstance(expr, UnaryExpr):
        val = _eval_expr(expr.operand, env, depth + 1, max_depth)
        if expr.op == "not":
            return not bool(val)
        raise TemplateSyntaxError(f"Unsupported unary op: {expr.op!r}")

    if isinstance(expr, BinExpr):
        if expr.op == "and":
            left = _eval_expr(expr.left, env, depth + 1, max_depth)
            return _eval_expr(expr.right, env, depth + 1, max_depth) if left else left
        if expr.op == "or":
            left = _eval_expr(expr.left, env, depth + 1, max_depth)
            return left if left else _eval_expr(expr.right, env, depth + 1, max_depth)
        lv = _eval_expr(expr.left, env, depth + 1, max_depth)
        rv = _eval_expr(expr.right, env, depth + 1, max_depth)
        if expr.op == "==":
            return lv == rv
        if expr.op == "!=":
            return lv != rv
        if expr.op == "<":
            return lv < rv
        if expr.op == "<=":
            return lv <= rv
        if expr.op == ">":
            return lv > rv
        if expr.op == ">=":
            return lv >= rv
        if expr.op == "in":
            return lv in rv if rv is not None else False
        if expr.op == "not in":
            return (lv not in rv) if rv is not None else True
        raise TemplateSyntaxError(f"Unsupported binary op: {expr.op!r}")

    raise TemplateSyntaxError(f"Unsupported expression node: {expr!r}")


def _apply_filter(
    val: Any,
    flt: FilterCall,
    env: dict[str, Any],
    depth: int,
    max_depth: int,
) -> Any:
    args = [_eval_expr(a, env, depth + 1, max_depth) for a in flt.args]
    name = flt.name
    if name == "upper":
        return str("" if val is None else val).upper()
    if name == "lower":
        return str("" if val is None else val).lower()
    if name == "escape":
        if isinstance(val, _SafeMarkup):
            return val
        return _SafeMarkup(html.escape("" if val is None else str(val), quote=True))
    if name == "default":
        fallback = args[0] if args else ""
        return fallback if (val is None or val == "") else val
    if name == "length":
        return len(val) if val is not None else 0
    raise TemplateSyntaxError(f"Unknown template filter: {name!r}")


def _render_nodes(
    nodes: Sequence[Any],
    env: dict[str, Any],
    *,
    autoescape: bool,
    depth: int,
    max_depth: int,
) -> str:
    if depth > max_depth:
        raise RecursionLimitError(f"Template nesting depth exceeded max_depth={max_depth}")

    out: list[str] = []
    for node in nodes:
        if isinstance(node, TextNode):
            out.append(node.text)
        elif isinstance(node, VarNode):
            val = _eval_expr(node.expr, env, depth + 1, max_depth)
            for flt in node.filters:
                val = _apply_filter(val, flt, env, depth + 1, max_depth)
            if val is None:
                rendered = ""
            elif isinstance(val, _SafeMarkup):
                rendered = str(val)
            elif autoescape:
                rendered = html.escape(str(val), quote=True)
            else:
                rendered = str(val)
            out.append(rendered)
        elif isinstance(node, IfNode):
            matched = False
            for cond_expr, body in node.branches:
                if bool(_eval_expr(cond_expr, env, depth + 1, max_depth)):
                    out.append(_render_nodes(body, env, autoescape=autoescape, depth=depth + 1, max_depth=max_depth))
                    matched = True
                    break
            if not matched and node.else_body:
                out.append(_render_nodes(node.else_body, env, autoescape=autoescape, depth=depth + 1, max_depth=max_depth))
        elif isinstance(node, ForNode):
            iterable = _eval_expr(node.iterable_expr, env, depth + 1, max_depth)
            items = list(iterable) if iterable is not None else []
            total = len(items)
            child_env = dict(env)
            for idx, item in enumerate(items):
                child_env[node.target] = item
                child_env["loop"] = {
                    "index": idx + 1,
                    "index0": idx,
                    "first": idx == 0,
                    "last": idx == total - 1,
                    "length": total,
                }
                out.append(_render_nodes(node.body, child_env, autoescape=autoescape, depth=depth + 1, max_depth=max_depth))
        else:
            raise TemplateSyntaxError(f"Unknown AST node: {node!r}")
    return "".join(out)


def render(
    template: str,
    context: dict[str, Any] | None = None,
    *,
    autoescape: bool = True,
    max_depth: int = 20,
) -> str:
    tokens = tokenize(template)
    ast_nodes = parse(tokens)
    env = dict(context or {})
    return _render_nodes(ast_nodes, env, autoescape=autoescape, depth=0, max_depth=max_depth)
