"""Strict safe YAML-subset parser with depth, node-count, tag, and alias-bomb defenses."""

from __future__ import annotations

import re
from typing import Any

_INT_RE = re.compile(r"^[+-]?(?:0|[1-9][0-9]*)$")
_FLOAT_RE = re.compile(r"^[+-]?(?:[0-9]+\.[0-9]+|[0-9]+(?:[eE][+-]?[0-9]+))$")
_ANCHOR_RE = re.compile(r"^&([A-Za-z_][A-Za-z0-9_-]*)(?:\s+(.*))?$")
_ALIAS_RE = re.compile(r"^\*([A-Za-z_][A-Za-z0-9_-]*)$")


class YamlError(ValueError):
    """Raised on malformed YAML syntax."""


class YamlSecurityError(YamlError):
    """Raised when YAML violates depth, node-count, alias-bomb, or tag security limits."""


def _strip_comment(line: str) -> str:
    in_single = False
    in_double = False
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "'" and not in_double:
            if in_single and i + 1 < n and line[i + 1] == "'":
                i += 2
                continue
            in_single = not in_single
        elif ch == '"' and not in_single:
            if in_double and ch == '"' and i > 0 and line[i - 1] == "\\":
                pass
            else:
                in_double = not in_double
        elif ch == "\\" and in_double:
            i += 2
            continue
        elif ch == "#" and not in_single and not in_double:
            if i == 0 or line[i - 1].isspace():
                return line[:i].rstrip()
        i += 1
    return line.rstrip()


def _find_key_colon(text: str) -> int:
    in_single = False
    in_double = False
    brace_depth = 0
    bracket_depth = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "'" and not in_double:
            if in_single and i + 1 < n and text[i + 1] == "'":
                i += 2
                continue
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "\\" and in_double:
            i += 2
            continue
        elif not in_single and not in_double:
            if ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth -= 1
            elif ch == "[":
                bracket_depth += 1
            elif ch == "]":
                bracket_depth -= 1
            elif ch == ":" and brace_depth == 0 and bracket_depth == 0:
                if i + 1 == n or text[i + 1].isspace():
                    return i
        i += 1
    return -1


def _split_flow_items(inner: str) -> list[str]:
    if not inner.strip():
        return []
    items: list[str] = []
    cur: list[str] = []
    in_single = False
    in_double = False
    depth = 0
    i = 0
    n = len(inner)
    while i < n:
        ch = inner[i]
        if ch == "'" and not in_double:
            if in_single and i + 1 < n and inner[i + 1] == "'":
                cur.append("''")
                i += 2
                continue
            in_single = not in_single
            cur.append(ch)
        elif ch == '"' and not in_single:
            in_double = not in_double
            cur.append(ch)
        elif ch == "\\" and in_double and i + 1 < n:
            cur.append(ch)
            cur.append(inner[i + 1])
            i += 2
            continue
        elif not in_single and not in_double:
            if ch in "[{":
                depth += 1
                cur.append(ch)
            elif ch in "]}":
                depth -= 1
                cur.append(ch)
            elif ch == "," and depth == 0:
                items.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
        else:
            cur.append(ch)
        i += 1
    if in_single or in_double or depth != 0:
        raise YamlError(f"Unbalanced flow collection: {inner!r}")
    items.append("".join(cur).strip())
    return items


class _Parser:
    def __init__(self, text: str, max_depth: int, max_nodes: int, max_alias_expansions: int) -> None:
        self.raw_lines = text.splitlines()
        self.max_depth = max_depth
        self.max_nodes = max_nodes
        self.max_alias_expansions = max_alias_expansions
        self.nodes = 0
        self.alias_expansions = 0
        self.anchors: dict[str, Any] = {}
        self.lines: list[tuple[int, str, str]] = []
        for idx, raw in enumerate(self.raw_lines):
            stripped_leading = raw.lstrip(" ")
            if stripped_leading.startswith("\t"):
                raise YamlError(f"Tab indentation forbidden on line {idx + 1}")
            indent = len(raw) - len(stripped_leading)
            if "\t" in raw[:indent]:
                raise YamlError(f"Tab indentation forbidden on line {idx + 1}")
            cleaned = _strip_comment(stripped_leading)
            self.lines.append((indent, cleaned, raw))
        self.pos = 0

    def _bump_node(self, count: int = 1) -> None:
        self.nodes += count
        if self.nodes > self.max_nodes:
            raise YamlSecurityError(f"Exceeded max_nodes limit ({self.max_nodes})")

    def _check_depth(self, depth: int) -> None:
        if depth > self.max_depth:
            raise YamlSecurityError(f"Exceeded max_depth limit ({self.max_depth})")

    def _clone_checked(self, obj: Any, depth: int) -> Any:
        self._check_depth(depth)
        self._bump_node(1)
        if isinstance(obj, list):
            return [self._clone_checked(item, depth + 1) for item in obj]
        if isinstance(obj, dict):
            return {k: self._clone_checked(v, depth + 1) for k, v in obj.items()}
        return obj

    def _skip_blank(self) -> None:
        while self.pos < len(self.lines) and self.lines[self.pos][1] == "":
            self.pos += 1

    def _parse_scalar(self, raw: str, depth: int) -> Any:
        val = raw.strip()
        if val.startswith("!"):
            raise YamlSecurityError(f"YAML tags are forbidden: {val!r}")

        m_anc = _ANCHOR_RE.match(val)
        if m_anc:
            anchor_name = m_anc.group(1)
            rest = (m_anc.group(2) or "").strip()
            parsed = self._parse_inline_value(rest, depth) if rest else None
            self.anchors[anchor_name] = parsed
            return parsed

        m_ali = _ALIAS_RE.match(val)
        if m_ali:
            alias_name = m_ali.group(1)
            if alias_name not in self.anchors:
                raise YamlError(f"Unknown YAML alias: *{alias_name}")
            self.alias_expansions += 1
            if self.alias_expansions > self.max_alias_expansions:
                raise YamlSecurityError(
                    f"Exceeded max_alias_expansions limit ({self.max_alias_expansions})"
                )
            return self._clone_checked(self.anchors[alias_name], depth)

        self._bump_node(1)
        if val in {"", "null", "~"}:
            return None
        if val == "true":
            return True
        if val == "false":
            return False
        if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
            return val[1:-1].replace("''", "'")
        if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
            inner = val[1:-1]
            out: list[str] = []
            i = 0
            while i < len(inner):
                if inner[i] == "\\" and i + 1 < len(inner):
                    esc = inner[i + 1]
                    mapping = {'"': '"', "\\": "\\", "n": "\n", "t": "\t", "r": "\r"}
                    out.append(mapping.get(esc, esc))
                    i += 2
                else:
                    out.append(inner[i])
                    i += 1
            return "".join(out)
        if _INT_RE.match(val):
            return int(val)
        if _FLOAT_RE.match(val):
            return float(val)
        return val

    def _parse_inline_value(self, text: str, depth: int) -> Any:
        val = text.strip()
        if val.startswith("!"):
            raise YamlSecurityError(f"YAML tags are forbidden: {val!r}")
        m_anc = _ANCHOR_RE.match(val)
        if m_anc:
            anchor_name = m_anc.group(1)
            rest = (m_anc.group(2) or "").strip()
            parsed = self._parse_inline_value(rest, depth) if rest else None
            self.anchors[anchor_name] = parsed
            return parsed
        if val.startswith("[") and val.endswith("]"):
            self._check_depth(depth + 1)
            self._bump_node(1)
            items = _split_flow_items(val[1:-1])
            return [self._parse_inline_value(it, depth + 1) for it in items]
        if val.startswith("{") and val.endswith("}"):
            self._check_depth(depth + 1)
            self._bump_node(1)
            items = _split_flow_items(val[1:-1])
            out: dict[str, Any] = {}
            for it in items:
                cidx = _find_key_colon(it)
                if cidx == -1:
                    raise YamlError(f"Invalid flow mapping entry: {it!r}")
                k = str(self._parse_scalar(it[:cidx].strip(), depth + 1))
                if k in out:
                    raise YamlError(f"Duplicate mapping key: {k!r}")
                v = self._parse_inline_value(it[cidx + 1 :].strip(), depth + 1)
                out[k] = v
            return out
        return self._parse_scalar(val, depth)

    def _parse_block_scalar(self, style: str, parent_indent: int) -> str:
        self._bump_node(1)
        folded = style.startswith(">")
        strip_end = style.endswith("-")

        collected: list[str] = []
        block_indent: int | None = None
        while self.pos < len(self.lines):
            indent, _, raw = self.lines[self.pos]
            if raw.strip() == "":
                collected.append("")
                self.pos += 1
                continue
            if block_indent is None:
                if indent <= parent_indent:
                    break
                block_indent = indent
            elif indent < block_indent:
                break
            collected.append(raw[block_indent:])
            self.pos += 1

        # Trim trailing empty lines for clip/strip semantics
        while collected and collected[-1] == "":
            collected.pop()

        if not collected:
            return ""

        if not folded:
            body = "\n".join(collected)
        else:
            out_parts: list[str] = []
            for idx, line in enumerate(collected):
                if line == "":
                    out_parts.append("\n")
                else:
                    if idx > 0 and collected[idx - 1] != "":
                        out_parts.append(" ")
                    out_parts.append(line)
            body = "".join(out_parts)

        return body if strip_end else (body + "\n")

    def parse_block(self, min_indent: int, depth: int) -> Any:
        self._check_depth(depth)
        self._skip_blank()
        if self.pos >= len(self.lines):
            return None

        indent, content, _ = self.lines[self.pos]
        if indent < min_indent:
            return None

        if content.startswith("- ") or content == "-":
            return self._parse_sequence(indent, depth)
        if _find_key_colon(content) != -1:
            return self._parse_mapping(indent, depth)
        self.pos += 1
        return self._parse_inline_value(content, depth)

    def _parse_sequence(self, seq_indent: int, depth: int) -> list[Any]:
        self._check_depth(depth)
        self._bump_node(1)
        items: list[Any] = []
        while True:
            self._skip_blank()
            if self.pos >= len(self.lines):
                break
            indent, content, _ = self.lines[self.pos]
            if indent != seq_indent or not (content == "-" or content.startswith("- ")):
                break
            rest = content[2:].strip() if content.startswith("- ") else ""
            self.pos += 1

            if rest in {"|", "|-", ">", ">-"}:
                items.append(self._parse_block_scalar(rest, seq_indent))
                continue

            if not rest:
                self._skip_blank()
                if self.pos < len(self.lines) and self.lines[self.pos][0] > seq_indent:
                    items.append(self.parse_block(self.lines[self.pos][0], depth + 1))
                else:
                    self._bump_node(1)
                    items.append(None)
                continue

            # Inline mapping item starting on the same line as `- key: val`
            cidx = _find_key_colon(rest)
            if cidx != -1 and not rest.startswith("{"):
                item_indent = seq_indent + 2
                item_map: dict[str, Any] = {}
                self._bump_node(1)
                self._check_depth(depth + 1)
                k = str(self._parse_scalar(rest[:cidx].strip(), depth + 1))
                v_raw = rest[cidx + 1 :].strip()
                item_map[k] = self._parse_mapping_value(v_raw, item_indent, depth + 1)
                # Parse additional sibling keys indented under this sequence item
                while True:
                    self._skip_blank()
                    if self.pos >= len(self.lines):
                        break
                    ni, nc, _ = self.lines[self.pos]
                    if ni != item_indent:
                        break
                    nc_idx = _find_key_colon(nc)
                    if nc_idx == -1:
                        break
                    self.pos += 1
                    nk = str(self._parse_scalar(nc[:nc_idx].strip(), depth + 1))
                    if nk in item_map:
                        raise YamlError(f"Duplicate mapping key: {nk!r}")
                    item_map[nk] = self._parse_mapping_value(
                        nc[nc_idx + 1 :].strip(), item_indent, depth + 1
                    )
                items.append(item_map)
            else:
                items.append(self._parse_inline_value(rest, depth + 1))
        return items

    def _parse_mapping_value(self, v_raw: str, key_indent: int, depth: int) -> Any:
        if v_raw.startswith("!"):
            raise YamlSecurityError(f"YAML tags are forbidden: {v_raw!r}")

        if v_raw in {"|", "|-", ">", ">-"}:
            return self._parse_block_scalar(v_raw, key_indent)

        # Anchor followed by nested block on next lines (e.g., `defaults: &def\n  a: 1`)
        m_anc = _ANCHOR_RE.match(v_raw)
        if m_anc and not (m_anc.group(2) or "").strip():
            anchor_name = m_anc.group(1)
            self._skip_blank()
            if self.pos < len(self.lines) and self.lines[self.pos][0] > key_indent:
                val = self.parse_block(self.lines[self.pos][0], depth + 1)
            else:
                self._bump_node(1)
                val = None
            self.anchors[anchor_name] = val
            return val

        if not v_raw:
            self._skip_blank()
            if self.pos < len(self.lines) and self.lines[self.pos][0] > key_indent:
                return self.parse_block(self.lines[self.pos][0], depth + 1)
            self._bump_node(1)
            return None

        return self._parse_inline_value(v_raw, depth + 1)

    def _parse_mapping(self, map_indent: int, depth: int) -> dict[str, Any]:
        self._check_depth(depth)
        self._bump_node(1)
        out: dict[str, Any] = {}
        while True:
            self._skip_blank()
            if self.pos >= len(self.lines):
                break
            indent, content, _ = self.lines[self.pos]
            if indent < map_indent:
                break
            if indent > map_indent:
                raise YamlError(f"Unexpected indentation at line {self.pos + 1}")
            cidx = _find_key_colon(content)
            if cidx == -1:
                raise YamlError(f"Expected mapping key:value at line {self.pos + 1}: {content!r}")
            self.pos += 1
            key = str(self._parse_scalar(content[:cidx].strip(), depth + 1))
            if key in out:
                raise YamlError(f"Duplicate mapping key: {key!r}")
            v_raw = content[cidx + 1 :].strip()
            out[key] = self._parse_mapping_value(v_raw, map_indent, depth)
        return out


def safe_load_yaml(
    text: str,
    *,
    max_depth: int = 16,
    max_nodes: int = 500,
    max_alias_expansions: int = 64,
) -> Any:
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    parser = _Parser(
        text,
        max_depth=max_depth,
        max_nodes=max_nodes,
        max_alias_expansions=max_alias_expansions,
    )
    result = parser.parse_block(0, depth=1)
    parser._skip_blank()
    if parser.pos < len(parser.lines):
        raise YamlError(f"Trailing unexpected YAML content at line {parser.pos + 1}")
    return result
