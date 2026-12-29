"""Reference solution for h07_expr_eval (strict AST evaluator, zero eval/exec)."""

from __future__ import annotations

import ast
from typing import Any

_MAX_ABS_EXPONENT = 100


def _ensure_number(val: Any) -> int | float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"Expected numeric operand, got {type(val).__name__}")
    return val


def _eval_node(node: ast.AST, env: dict[str, int | float | bool]) -> int | float | bool:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, bool)):
            return node.value
        raise ValueError(f"Disallowed literal type: {type(node.value).__name__}")

    if isinstance(node, ast.Name):
        if node.id not in env:
            raise ValueError(f"Unknown variable: {node.id!r}")
        val = env[node.id]
        if not isinstance(val, (int, float, bool)):
            raise ValueError(f"Disallowed variable type for {node.id!r}")
        return val

    if isinstance(node, ast.UnaryOp):
        operand = _eval_node(node.operand, env)
        if isinstance(node.op, ast.Not):
            return not bool(operand)
        num = _ensure_number(operand)
        if isinstance(node.op, ast.UAdd):
            return +num
        if isinstance(node.op, ast.USub):
            return -num
        raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")

    if isinstance(node, ast.BinOp):
        left = _ensure_number(_eval_node(node.left, env))
        right = _ensure_number(_eval_node(node.right, env))
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.FloorDiv):
            return left // right
        if isinstance(node.op, ast.Mod):
            return left % right
        if isinstance(node.op, ast.Pow):
            if abs(right) > _MAX_ABS_EXPONENT:
                raise ValueError(f"Exponent {right} exceeds safety limit {_MAX_ABS_EXPONENT}")
            return left ** right
        raise ValueError(f"Unsupported binary operator: {type(node.op).__name__}")

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            for val_node in node.values:
                if not bool(_eval_node(val_node, env)):
                    return False
            return True
        if isinstance(node.op, ast.Or):
            for val_node in node.values:
                if bool(_eval_node(val_node, env)):
                    return True
            return False
        raise ValueError(f"Unsupported boolean operator: {type(node.op).__name__}")

    if isinstance(node, ast.Compare):
        left_val = _eval_node(node.left, env)
        for op, comp_node in zip(node.ops, node.comparators):
            right_val = _eval_node(comp_node, env)
            if isinstance(op, ast.Eq):
                matched = (type(left_val) is bool) == (type(right_val) is bool) and left_val == right_val
            elif isinstance(op, ast.NotEq):
                matched = not ((type(left_val) is bool) == (type(right_val) is bool) and left_val == right_val)
            else:
                lnum = _ensure_number(left_val)
                rnum = _ensure_number(right_val)
                if isinstance(op, ast.Lt):
                    matched = lnum < rnum
                elif isinstance(op, ast.LtE):
                    matched = lnum <= rnum
                elif isinstance(op, ast.Gt):
                    matched = lnum > rnum
                elif isinstance(op, ast.GtE):
                    matched = lnum >= rnum
                else:
                    raise ValueError(f"Unsupported comparison operator: {type(op).__name__}")
            if not matched:
                return False
            left_val = right_val
        return True

    raise ValueError(f"Disallowed AST node: {type(node).__name__}")


def evaluate_expr(
    expr: str,
    variables: dict[str, int | float | bool] | None = None,
    *,
    max_nodes: int = 64,
) -> int | float | bool:
    if not isinstance(expr, str) or not expr.strip():
        raise ValueError("Expression must be a non-empty string")
    if max_nodes < 1:
        raise ValueError("max_nodes must be >= 1")

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid expression syntax: {exc.msg}") from exc

    node_count = sum(1 for _ in ast.walk(tree))
    if node_count > max_nodes:
        raise ValueError(f"Expression AST exceeds max_nodes ({node_count} > {max_nodes})")

    env = dict(variables) if variables else {}
    return _eval_node(tree, env)
