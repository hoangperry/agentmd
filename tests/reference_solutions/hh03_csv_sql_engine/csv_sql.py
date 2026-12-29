"""Reference implementation: pure-Python SQL query engine over CSV files (no sqlite3/eval)."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_INT_RE = re.compile(r"^-?\d+$")
_FLOAT_RE = re.compile(r"^-?\d+\.\d+$")

_KEYWORDS = frozenset(
    {
        "SELECT",
        "FROM",
        "AS",
        "INNER",
        "LEFT",
        "OUTER",
        "JOIN",
        "ON",
        "WHERE",
        "AND",
        "OR",
        "NOT",
        "IS",
        "NULL",
        "IN",
        "LIKE",
        "GROUP",
        "BY",
        "HAVING",
        "ORDER",
        "ASC",
        "DESC",
        "NULLS",
        "FIRST",
        "LAST",
        "LIMIT",
        "OFFSET",
    }
)
_AGG_FUNCS = frozenset({"COUNT", "SUM", "AVG", "MIN", "MAX"})


@dataclass(frozen=True)
class _Tok:
    kind: str  # KW, IDENT, NUM, STR, OP, PUNCT, EOF
    val: Any
    pos: int


def _tokenize(sql: str) -> list[_Tok]:
    tokens: list[_Tok] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "'":
            start = i
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        buf.append("'")
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                buf.append(sql[i])
                i += 1
            if not closed:
                raise ValueError(f"Unterminated string literal at {start}")
            tokens.append(_Tok("STR", "".join(buf), start))
            continue
        if ch.isdigit() or (ch == "-" and i + 1 < n and sql[i + 1].isdigit() and (not tokens or tokens[-1].kind in {"KW", "OP", "PUNCT"} and tokens[-1].val != ")")):
            start = i
            if ch == "-":
                i += 1
            while i < n and sql[i].isdigit():
                i += 1
            if i < n and sql[i] == ".":
                i += 1
                if i >= n or not sql[i].isdigit():
                    raise ValueError(f"Malformed float literal at {start}")
                while i < n and sql[i].isdigit():
                    i += 1
                tokens.append(_Tok("NUM", float(sql[start:i]), start))
            else:
                tokens.append(_Tok("NUM", int(sql[start:i]), start))
            continue
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (sql[i].isalnum() or sql[i] == "_"):
                i += 1
            raw = sql[start:i]
            up = raw.upper()
            if up in _KEYWORDS:
                tokens.append(_Tok("KW", up, start))
            else:
                tokens.append(_Tok("IDENT", raw, start))
            continue
        if sql[i : i + 2] in ("!=", "<>", "<=", ">="):
            tokens.append(_Tok("OP", sql[i : i + 2], i))
            i += 2
            continue
        if ch in "=<>+-*/":
            tokens.append(_Tok("OP", ch, i))
            i += 1
            continue
        if ch in "(),.;":
            tokens.append(_Tok("PUNCT", ch, i))
            i += 1
            continue
        raise ValueError(f"Unexpected character {ch!r} at {i}")
    tokens.append(_Tok("EOF", None, n))
    return tokens


# AST node types
@dataclass(frozen=True)
class _Lit:
    value: Any


@dataclass(frozen=True)
class _ColRef:
    table: str | None
    name: str


@dataclass(frozen=True)
class _Star:
    table: str | None = None


@dataclass(frozen=True)
class _Agg:
    func: str
    arg: Any  # _Star or expr


@dataclass(frozen=True)
class _Unary:
    op: str
    expr: Any


@dataclass(frozen=True)
class _BinOp:
    op: str
    left: Any
    right: Any


@dataclass(frozen=True)
class _IsNull:
    expr: Any
    negated: bool


@dataclass(frozen=True)
class _InList:
    expr: Any
    items: tuple[Any, ...]
    negated: bool


@dataclass(frozen=True)
class _Like:
    expr: Any
    pattern: Any
    negated: bool


@dataclass(frozen=True)
class _SelectItem:
    expr: Any
    alias: str | None
    label: str


@dataclass(frozen=True)
class _JoinClause:
    kind: str  # "INNER" or "LEFT"
    table: str
    alias: str
    left_col: _ColRef
    right_col: _ColRef


@dataclass(frozen=True)
class _OrderItem:
    expr: Any
    desc: bool
    nulls_first: bool


@dataclass(frozen=True)
class _QueryAST:
    select_items: tuple[_SelectItem, ...]
    from_table: str
    from_alias: str
    joins: tuple[_JoinClause, ...]
    where_expr: Any
    group_by: tuple[_ColRef, ...]
    having_expr: Any
    order_by: tuple[_OrderItem, ...]
    limit: int | None
    offset: int | None


class _SQLParser:
    def __init__(self, tokens: list[_Tok]) -> None:
        self.tokens = tokens
        self.pos = 0

    def _cur(self) -> _Tok:
        return self.tokens[self.pos]

    def _peek(self, offset: int = 1) -> _Tok:
        idx = self.pos + offset
        return self.tokens[idx] if idx < len(self.tokens) else self.tokens[-1]

    def _eat(self, kind: str | None = None, val: Any = None) -> _Tok:
        tok = self._cur()
        if kind is not None and tok.kind != kind:
            raise ValueError(f"Expected {kind} ({val}), got {tok.kind} ({tok.val!r}) at {tok.pos}")
        if val is not None and tok.val != val:
            raise ValueError(f"Expected {val!r}, got {tok.val!r} at {tok.pos}")
        self.pos += 1
        return tok

    def _match_kw(self, kw: str) -> bool:
        if self._cur().kind == "KW" and self._cur().val == kw:
            self.pos += 1
            return True
        return False

    def parse(self) -> _QueryAST:
        self._eat("KW", "SELECT")
        select_items = self._parse_select_list()
        self._eat("KW", "FROM")
        from_table = self._eat("IDENT").val
        from_alias = self._parse_optional_alias(default=from_table)

        joins: list[_JoinClause] = []
        while True:
            if self._match_kw("INNER"):
                self._eat("KW", "JOIN")
                joins.append(self._parse_join("INNER"))
            elif self._match_kw("LEFT"):
                self._match_kw("OUTER")
                self._eat("KW", "JOIN")
                joins.append(self._parse_join("LEFT"))
            elif self._match_kw("JOIN"):
                joins.append(self._parse_join("INNER"))
            else:
                break

        where_expr = self._parse_expr() if self._match_kw("WHERE") else None

        group_by: list[_ColRef] = []
        if self._match_kw("GROUP"):
            self._eat("KW", "BY")
            while True:
                group_by.append(self._parse_col_ref())
                if self._cur().kind == "PUNCT" and self._cur().val == ",":
                    self.pos += 1
                    continue
                break

        having_expr = self._parse_expr() if self._match_kw("HAVING") else None

        order_by: list[_OrderItem] = []
        if self._match_kw("ORDER"):
            self._eat("KW", "BY")
            while True:
                expr = self._parse_expr()
                desc = False
                if self._match_kw("ASC"):
                    desc = False
                elif self._match_kw("DESC"):
                    desc = True
                nulls_first = False  # default NULLS LAST
                if self._match_kw("NULLS"):
                    if self._match_kw("FIRST"):
                        nulls_first = True
                    elif self._match_kw("LAST"):
                        nulls_first = False
                    else:
                        raise ValueError(f"Expected FIRST or LAST after NULLS at {self._cur().pos}")
                order_by.append(_OrderItem(expr, desc, nulls_first))
                if self._cur().kind == "PUNCT" and self._cur().val == ",":
                    self.pos += 1
                    continue
                break

        limit: int | None = None
        offset: int | None = None
        if self._match_kw("LIMIT"):
            tok = self._eat("NUM")
            if not isinstance(tok.val, int) or tok.val < 0:
                raise ValueError("LIMIT must be a non-negative integer")
            limit = tok.val
        if self._match_kw("OFFSET"):
            tok = self._eat("NUM")
            if not isinstance(tok.val, int) or tok.val < 0:
                raise ValueError("OFFSET must be a non-negative integer")
            offset = tok.val

        if self._cur().kind == "PUNCT" and self._cur().val == ";":
            self.pos += 1
        if self._cur().kind != "EOF":
            raise ValueError(f"Unexpected trailing token {self._cur().val!r} at {self._cur().pos}")

        return _QueryAST(
            select_items=tuple(select_items),
            from_table=from_table,
            from_alias=from_alias,
            joins=tuple(joins),
            where_expr=where_expr,
            group_by=tuple(group_by),
            having_expr=having_expr,
            order_by=tuple(order_by),
            limit=limit,
            offset=offset,
        )

    def _parse_optional_alias(self, *, default: str) -> str:
        if self._match_kw("AS"):
            return str(self._eat("IDENT").val)
        if self._cur().kind == "IDENT":
            return str(self._eat("IDENT").val)
        return default

    def _parse_join(self, kind: str) -> _JoinClause:
        tbl = str(self._eat("IDENT").val)
        alias = self._parse_optional_alias(default=tbl)
        self._eat("KW", "ON")
        left = self._parse_col_ref()
        self._eat("OP", "=")
        right = self._parse_col_ref()
        return _JoinClause(kind, tbl, alias, left, right)

    def _parse_select_list(self) -> list[_SelectItem]:
        items: list[_SelectItem] = []
        while True:
            if self._cur().kind == "OP" and self._cur().val == "*":
                self.pos += 1
                items.append(_SelectItem(_Star(), None, "*"))
            else:
                expr = self._parse_expr()
                alias: str | None = None
                if self._match_kw("AS"):
                    alias = str(self._eat("IDENT").val)
                elif self._cur().kind == "IDENT":
                    alias = str(self._eat("IDENT").val)
                label = alias or _default_label(expr)
                items.append(_SelectItem(expr, alias, label))
            if self._cur().kind == "PUNCT" and self._cur().val == ",":
                self.pos += 1
                continue
            break
        return items

    def _parse_col_ref(self) -> _ColRef:
        first = str(self._eat("IDENT").val)
        if self._cur().kind == "PUNCT" and self._cur().val == ".":
            self.pos += 1
            second = str(self._eat("IDENT").val)
            return _ColRef(first, second)
        return _ColRef(None, first)

    def _parse_expr(self) -> Any:
        return self._parse_or()

    def _parse_or(self) -> Any:
        node = self._parse_and()
        while self._match_kw("OR"):
            node = _BinOp("OR", node, self._parse_and())
        return node

    def _parse_and(self) -> Any:
        node = self._parse_not()
        while self._match_kw("AND"):
            node = _BinOp("AND", node, self._parse_not())
        return node

    def _parse_not(self) -> Any:
        if self._match_kw("NOT"):
            return _Unary("NOT", self._parse_not())
        return self._parse_predicate()

    def _parse_predicate(self) -> Any:
        node = self._parse_add()
        if self._match_kw("IS"):
            neg = self._match_kw("NOT")
            self._eat("KW", "NULL")
            return _IsNull(node, neg)

        neg_pred = False
        if self._cur().kind == "KW" and self._cur().val == "NOT" and self._peek().kind == "KW" and self._peek().val in {"IN", "LIKE"}:
            self.pos += 1
            neg_pred = True

        if self._match_kw("IN"):
            self._eat("PUNCT", "(")
            vals: list[Any] = []
            if not (self._cur().kind == "PUNCT" and self._cur().val == ")"):
                while True:
                    vals.append(self._parse_add())
                    if self._cur().kind == "PUNCT" and self._cur().val == ",":
                        self.pos += 1
                        continue
                    break
            self._eat("PUNCT", ")")
            return _InList(node, tuple(vals), neg_pred)

        if self._match_kw("LIKE"):
            pat = self._parse_add()
            return _Like(node, pat, neg_pred)

        if self._cur().kind == "OP" and self._cur().val in {"=", "!=", "<>", "<", "<=", ">", ">="}:
            op = str(self._eat("OP").val)
            if op == "<>":
                op = "!="
            rhs = self._parse_add()
            return _BinOp(op, node, rhs)

        return node

    def _parse_add(self) -> Any:
        node = self._parse_mul()
        while self._cur().kind == "OP" and self._cur().val in ("+", "-"):
            op = str(self._eat("OP").val)
            node = _BinOp(op, node, self._parse_mul())
        return node

    def _parse_mul(self) -> Any:
        node = self._parse_unary()
        while self._cur().kind == "OP" and self._cur().val in ("*", "/"):
            op = str(self._eat("OP").val)
            node = _BinOp(op, node, self._parse_unary())
        return node

    def _parse_unary(self) -> Any:
        if self._cur().kind == "OP" and self._cur().val == "-":
            self.pos += 1
            return _Unary("-", self._parse_unary())
        return self._parse_primary()

    def _parse_primary(self) -> Any:
        tok = self._cur()
        if tok.kind == "PUNCT" and tok.val == "(":
            self.pos += 1
            expr = self._parse_expr()
            self._eat("PUNCT", ")")
            return expr
        if tok.kind == "NUM" or tok.kind == "STR":
            self.pos += 1
            return _Lit(tok.val)
        if tok.kind == "KW" and tok.val == "NULL":
            self.pos += 1
            return _Lit(None)
        if tok.kind == "IDENT":
            up = tok.val.upper()
            if up in _AGG_FUNCS and self._peek().kind == "PUNCT" and self._peek().val == "(":
                self.pos += 1
                self._eat("PUNCT", "(")
                if self._cur().kind == "OP" and self._cur().val == "*":
                    if up != "COUNT":
                        raise ValueError(f"{up}(*) is not valid")
                    self.pos += 1
                    arg: Any = _Star()
                else:
                    arg = self._parse_expr()
                self._eat("PUNCT", ")")
                return _Agg(up, arg)
            return self._parse_col_ref()
        raise ValueError(f"Unexpected token {tok.kind} ({tok.val!r}) at {tok.pos}")


def _default_label(expr: Any) -> str:
    if isinstance(expr, _ColRef):
        return expr.name
    if isinstance(expr, _Agg):
        inner = "*" if isinstance(expr.arg, _Star) else _default_label(expr.arg)
        return f"{expr.func.lower()}({inner})"
    return str(expr)


def _has_aggregate(expr: Any) -> bool:
    if isinstance(expr, _Agg):
        return True
    if isinstance(expr, _Unary):
        return _has_aggregate(expr.expr)
    if isinstance(expr, _BinOp):
        return _has_aggregate(expr.left) or _has_aggregate(expr.right)
    if isinstance(expr, _IsNull):
        return _has_aggregate(expr.expr)
    if isinstance(expr, _InList):
        return _has_aggregate(expr.expr) or any(_has_aggregate(x) for x in expr.items)
    if isinstance(expr, _Like):
        return _has_aggregate(expr.expr) or _has_aggregate(expr.pattern)
    return False


def _coerce_cell(raw: str) -> Any:
    if raw == "" or raw == "NULL":
        return None
    if _INT_RE.match(raw):
        return int(raw)
    if _FLOAT_RE.match(raw):
        return float(raw)
    return raw


def _load_csv(path: Path | str) -> tuple[list[str], list[dict[str, Any]]]:
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"CSV file not found: {p}")
    with p.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        cols = list(reader.fieldnames or [])
        rows = [{c: _coerce_cell(row.get(c, "")) for c in cols} for row in reader]
    return cols, rows


def _like_match(value: Any, pattern: Any) -> bool:
    if value is None or pattern is None:
        return False
    s = str(value)
    pat = str(pattern)
    rx_parts = ["^"]
    for ch in pat:
        if ch == "%":
            rx_parts.append(".*")
        elif ch == "_":
            rx_parts.append(".")
        else:
            rx_parts.append(re.escape(ch))
    rx_parts.append("$")
    return re.match("".join(rx_parts), s, re.DOTALL) is not None


class _RowEnv:
    def __init__(self, qualified: dict[tuple[str, str], Any], alias_order: list[str], extra: dict[str, Any] | None = None) -> None:
        self.qualified = qualified
        self.alias_order = alias_order
        self.extra = extra or {}

    def resolve(self, col: _ColRef) -> Any:
        if col.table is not None:
            key = (col.table, col.name)
            if key not in self.qualified:
                raise ValueError(f"Unknown column {col.table}.{col.name}")
            return self.qualified[key]
        if col.name in self.extra:
            return self.extra[col.name]
        matches = [k for k in self.qualified if k[1] == col.name]
        if len(matches) == 1:
            return self.qualified[matches[0]]
        if len(matches) > 1:
            raise ValueError(f"Ambiguous column reference: {col.name!r}")
        raise ValueError(f"Unknown column: {col.name!r}")


def _eval_expr(expr: Any, row: _RowEnv | None, group_rows: list[_RowEnv] | None = None) -> Any:
    if isinstance(expr, _Lit):
        return expr.value
    if isinstance(expr, _ColRef):
        if row is not None:
            return row.resolve(expr)
        if group_rows:
            return group_rows[0].resolve(expr)
        raise ValueError(f"Cannot resolve column {expr.name!r} on empty aggregate group")
    if isinstance(expr, _Agg):
        if group_rows is None:
            raise ValueError("Aggregate function used outside aggregation context")
        if expr.func == "COUNT":
            if isinstance(expr.arg, _Star):
                return len(group_rows)
            return sum(1 for r in group_rows if _eval_expr(expr.arg, r) is not None)
        vals = [v for r in group_rows if (v := _eval_expr(expr.arg, r)) is not None]
        if not vals:
            return None
        if expr.func == "SUM":
            return sum(vals)
        if expr.func == "AVG":
            return sum(vals) / len(vals)
        if expr.func == "MIN":
            return min(vals)
        if expr.func == "MAX":
            return max(vals)
        raise ValueError(f"Unknown aggregate: {expr.func}")
    if isinstance(expr, _Unary):
        val = _eval_expr(expr.expr, row, group_rows)
        if expr.op == "NOT":
            return not bool(val)
        if expr.op == "-":
            return None if val is None else -val
    if isinstance(expr, _IsNull):
        val = _eval_expr(expr.expr, row, group_rows)
        return (val is not None) if expr.negated else (val is None)
    if isinstance(expr, _InList):
        val = _eval_expr(expr.expr, row, group_rows)
        if val is None:
            return False
        items = [_eval_expr(it, row, group_rows) for it in expr.items]
        found = any(val == it for it in items if it is not None)
        return (not found) if expr.negated else found
    if isinstance(expr, _Like):
        val = _eval_expr(expr.expr, row, group_rows)
        pat = _eval_expr(expr.pattern, row, group_rows)
        matched = _like_match(val, pat)
        return (not matched) if expr.negated else matched
    if isinstance(expr, _BinOp):
        if expr.op == "AND":
            return bool(_eval_expr(expr.left, row, group_rows)) and bool(_eval_expr(expr.right, row, group_rows))
        if expr.op == "OR":
            return bool(_eval_expr(expr.left, row, group_rows)) or bool(_eval_expr(expr.right, row, group_rows))
        lv = _eval_expr(expr.left, row, group_rows)
        rv = _eval_expr(expr.right, row, group_rows)
        if expr.op in {"=", "!=", "<", "<=", ">", ">="}:
            if lv is None or rv is None:
                return False
            if expr.op == "=":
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
        if lv is None or rv is None:
            return None
        if expr.op == "+":
            return lv + rv
        if expr.op == "-":
            return lv - rv
        if expr.op == "*":
            return lv * rv
        if expr.op == "/":
            if rv == 0:
                raise ValueError("Division by zero")
            return lv / rv
    raise ValueError(f"Unsupported expression node: {expr!r}")


def execute_sql(query: str, tables: dict[str, Path | str]) -> list[dict[str, Any]]:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("SQL query must be a non-empty string")
    ast_q = _SQLParser(_tokenize(query)).parse()

    if ast_q.from_table not in tables:
        raise ValueError(f"Unknown table: {ast_q.from_table!r}")
    base_cols, base_raw_rows = _load_csv(tables[ast_q.from_table])
    alias_order = [ast_q.from_alias]
    table_cols: dict[str, list[str]] = {ast_q.from_alias: base_cols}

    rows: list[_RowEnv] = [
        _RowEnv({(ast_q.from_alias, c): r[c] for c in base_cols}, list(alias_order))
        for r in base_raw_rows
    ]

    for jc in ast_q.joins:
        if jc.table not in tables:
            raise ValueError(f"Unknown joined table: {jc.table!r}")
        if jc.alias in table_cols:
            raise ValueError(f"Duplicate table alias: {jc.alias!r}")
        r_cols, r_raw_rows = _load_csv(tables[jc.table])
        alias_order.append(jc.alias)
        table_cols[jc.alias] = r_cols

        new_rows: list[_RowEnv] = []
        for left_env in rows:
            matched_any = False
            for r_row in r_raw_rows:
                combined = dict(left_env.qualified)
                for c in r_cols:
                    combined[(jc.alias, c)] = r_row[c]
                cand_env = _RowEnv(combined, list(alias_order))
                lv = cand_env.resolve(jc.left_col)
                rv = cand_env.resolve(jc.right_col)
                if lv is not None and rv is not None and lv == rv:
                    new_rows.append(cand_env)
                    matched_any = True
            if jc.kind == "LEFT" and not matched_any:
                combined = dict(left_env.qualified)
                for c in r_cols:
                    combined[(jc.alias, c)] = None
                new_rows.append(_RowEnv(combined, list(alias_order)))
        rows = new_rows

    if ast_q.where_expr is not None:
        rows = [r for r in rows if bool(_eval_expr(ast_q.where_expr, r))]

    is_grouped = bool(ast_q.group_by) or any(_has_aggregate(it.expr) for it in ast_q.select_items) or (
        ast_q.having_expr is not None and _has_aggregate(ast_q.having_expr)
    )

    projected: list[tuple[dict[str, Any], _RowEnv | None, list[_RowEnv] | None]] = []

    if is_grouped:
        groups: dict[tuple[Any, ...], list[_RowEnv]] = {}
        if ast_q.group_by:
            for r in rows:
                key = tuple(r.resolve(col) for col in ast_q.group_by)
                groups.setdefault(key, []).append(r)
        else:
            groups[()] = rows

        for _, grp in groups.items():
            rep_row = grp[0] if grp else None
            if ast_q.having_expr is not None:
                if not bool(_eval_expr(ast_q.having_expr, rep_row, grp)):
                    continue
            out_row: dict[str, Any] = {}
            for item in ast_q.select_items:
                if isinstance(item.expr, _Star):
                    raise ValueError("SELECT * is not allowed in grouped/aggregate query")
                out_row[item.label] = _eval_expr(item.expr, rep_row, grp)
            projected.append((out_row, rep_row, grp))
    else:
        for r in rows:
            out_row = {}
            for item in ast_q.select_items:
                if isinstance(item.expr, _Star):
                    for al in alias_order:
                        for c in table_cols[al]:
                            out_row[c] = r.qualified[(al, c)]
                else:
                    out_row[item.label] = _eval_expr(item.expr, r)
            projected.append((out_row, r, None))

    if ast_q.order_by:
        # Python's sort is stable; apply keys from least-significant to most-significant.
        for oi in reversed(ast_q.order_by):
            def _extract_val(entry: tuple[dict[str, Any], _RowEnv | None, list[_RowEnv] | None]) -> Any:
                out_row, rep_row, grp = entry
                if isinstance(oi.expr, _ColRef) and oi.expr.table is None and oi.expr.name in out_row:
                    return out_row[oi.expr.name]
                env = _RowEnv(rep_row.qualified, rep_row.alias_order, extra=out_row) if rep_row else None
                return _eval_expr(oi.expr, env, grp)

            non_nulls = []
            nulls = []
            for entry in projected:
                val = _extract_val(entry)
                if val is None:
                    nulls.append(entry)
                else:
                    non_nulls.append((val, entry))
            non_nulls.sort(key=lambda pair: pair[0], reverse=oi.desc)
            ordered_non_nulls = [entry for _, entry in non_nulls]
            projected = (nulls + ordered_non_nulls) if oi.nulls_first else (ordered_non_nulls + nulls)

    result = [entry[0] for entry in projected]
    start = ast_q.offset or 0
    if ast_q.limit is not None:
        result = result[start : start + ast_q.limit]
    elif start > 0:
        result = result[start:]
    return result
