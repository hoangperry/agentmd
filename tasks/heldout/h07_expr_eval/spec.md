# Task: `h07_expr_eval` — Safe AST Arithmetic & Boolean Expression Evaluator

Implement a strictly safe AST-based expression evaluator in `expr_eval.py` using Python 3.11+ standard library only.

## Required Public API (`expr_eval.py`)

`evaluate_expr(expr: str, variables: dict[str, int | float | bool] | None = None, *, max_nodes: int = 64) -> int | float | bool`

- **STRICT SECURITY REQUIREMENT:** MUST NOT call `eval()`, `exec()`, `compile()`, or `__import__()` anywhere in `expr_eval.py`!
- Parses `expr` via `ast.parse(expr, mode="eval")` and evaluates using an explicit whitelist of AST nodes:
  - Constants: `int`, `float`, `bool` (reject strings, `None`, bytes, complex).
  - Variables (`ast.Name`): resolved from `variables` dict; raises `ValueError` for undefined variables or disallowed variable types.
  - Binary arithmetic: `+`, `-`, `*`, `/`, `//`, `%`, `**` (standard Python precedence; reject exponents with `abs(exp) > 100` to prevent exponentiation DoS; raise `ZeroDivisionError` on division/floor-div/mod by zero; reject `bool` operands in arithmetic with `ValueError`).
  - Unary operators: `+`, `-`, `not` (unary `+`/`-` reject `bool` with `ValueError`).
  - Boolean operators: `and`, `or` with **short-circuit evaluation** returning `bool` (e.g., `False and (1 / 0 == 0)` MUST return `False` without raising `ZeroDivisionError`!).
  - Comparisons: `==`, `!=`, `<`, `<=`, `>`, `>=` including **chained comparisons** (e.g. `1 < x <= 10`).
  - Reject ALL other syntax: function calls (`__import__('os')`), attribute access (`x.__class__`), subscripts, comprehensions, lambdas, assignments, bitwise ops -> raise `ValueError`.
- **Complexity Cap:** Count total AST nodes in the parsed tree; if `node_count > max_nodes`, raise `ValueError` before evaluating!

## Constraints
- Python 3.11+ standard library only.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
