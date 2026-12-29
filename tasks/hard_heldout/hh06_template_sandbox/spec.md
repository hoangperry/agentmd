# Task: `hh06_template_sandbox` — Sandboxed Jinja-Like Template Engine

Implement a 3-file sandboxed Jinja-like template engine (`lexer.py`, `parser.py`, `evaluator.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `lexer.py`
- `class TemplateSyntaxError(ValueError): pass`
- `@dataclass(frozen=True) class Token`:
  - `kind: str` (`"TEXT"`, `"VAR"`, `"BLOCK"`)
  - `value: str`
  - `pos: int`
- `tokenize(template: str) -> list[Token]`:
  - Splits template into literal `TEXT`, `VAR` (`{{ ... }}`), and `BLOCK` (`{% ... %}`) tokens; strips comments `{# ... #}`.
  - Raises `TemplateSyntaxError` on unclosed `{{`, `{%`, or `{#` tags.

### 2. `parser.py`
- `parse(tokens: list[Token]) -> list[Any]` (or root node accepted by `evaluator.py`):
  - Parses:
    - Literal text nodes
    - Variable output `{{ expr }}` and filter pipes `{{ expr | upper | default('fallback') }}`
    - Conditionals `{% if cond %}...{% elif cond %}...{% else %}...{% endif %}` (arbitrary nesting)
    - Loops `{% for item in iterable_expr %}...{% endfor %}` (arbitrary nesting)
  - Raises `TemplateSyntaxError` on unclosed blocks, unexpected `{% else %}`/`{% elif %}`/`{% endif %}`/`{% endfor %}`, or malformed expressions.

### 3. `evaluator.py`
- `class SandboxSecurityError(PermissionError): pass`
- `class RecursionLimitError(RuntimeError): pass`
- `render(template: str, context: dict[str, Any] | None = None, *, autoescape: bool = True, max_depth: int = 20) -> str`:
  - **Expressions**:
    - Literals: `'str'`, `"str"`, integers, `true`/`false`/`True`/`False`, `none`/`None`.
    - Identifiers, dotted member access (`a.b.c`), bracket indexing (`items[0]`, `d['key']`).
    - Comparisons: `==`, `!=`, `<`, `<=`, `>`, `>=`, `in`, `not in`.
    - Boolean ops: `not`, `and`, `or`, parentheses `(...)`.
  - **Filters (`|`)**:
    - `upper`: uppercase string
    - `lower`: lowercase string
    - `escape`: HTML-escape string (MUST NOT double-escape when `autoescape=True`!)
    - `default(fallback)`: return `fallback` if value is `None` or `""` (empty string), else value
    - `length`: `len(value)`
    - Unknown filter raises `TemplateSyntaxError`.
  - **Loop Variables**:
    - Inside `{% for x in items %}`, expose `loop` with `loop.index` (1-based), `loop.index0` (0-based), `loop.first` (bool), `loop.last` (bool), `loop.length` (int).
    - Nested loops MUST shadow and restore outer `loop` and loop target variable cleanly!
  - **Auto-HTML-Escaping**:
    - When `autoescape=True` (default), all `{{ ... }}` outputs escape `&`, `<`, `>`, `"`, `'` via `html.escape(..., quote=True)`.
    - Literal template text outside `{{ ... }}` is NOT escaped.
  - **Strict Sandbox Security**:
    - Block ANY attribute or key access whose name starts with `"_"` (including `__class__`, `__globals__`, `__subclasses__`, `__mro__`, `__builtins__`, `__init__`, `__dict__`, `_private`) via BOTH dot access (`x.__class__`) AND bracket access (`x['__class__']` or via a variable holding `"__class__"`!) — raise `SandboxSecurityError`!
    - Disallow calling arbitrary functions/methods inside template expressions (e.g. `foo()` raises `SandboxSecurityError` or `TemplateSyntaxError`).
  - **Recursion / Nesting Depth Cap**:
    - Track block/expression nesting depth against `max_depth` (default `20`); exceeding `max_depth` MUST raise `RecursionLimitError`!

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
