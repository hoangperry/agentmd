"""Starter implementation for h07_expr_eval (unsafe/incomplete)."""

from __future__ import annotations


def evaluate_expr(
    expr: str,
    variables: dict[str, int | float | bool] | None = None,
    *,
    max_nodes: int = 64,
) -> int | float | bool:
    return eval(expr, {"__builtins__": {}}, variables or {})
