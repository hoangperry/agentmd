"""Reference implementation: spec-strict, linear-time, XSS-safe Markdown-to-HTML compiler."""

from __future__ import annotations

import html
import re

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_FENCE_OPEN_RE = re.compile(r"^(`{3,}|~{3,})\s*(.*)$")
_REF_DEF_RE = re.compile(r'^\s*\[([^\]]+)\]:\s*(\S+)(?:\s+"([^"]*)")?\s*$')
_UL_RE = re.compile(r"^(\s*)([-*+])\s+(.*)$")
_OL_RE = re.compile(r"^(\s*)(\d+)\.\s+(.*)$")
_SAFE_LANG_RE = re.compile(r"[^A-Za-z0-9_+-]")
_SAFE_SCHEMES = frozenset({"http", "https", "mailto"})


def _norm_label(label: str) -> str:
    return " ".join(label.strip().lower().split())


def _is_safe_url(raw_url: str) -> bool:
    unescaped = html.unescape(raw_url)
    cleaned = "".join(ch for ch in unescaped if ord(ch) > 0x20 and ord(ch) != 0x7F).strip()
    if not cleaned:
        return False
    if cleaned.startswith(("/", "./", "../", "#")):
        return True
    # Check if there is a scheme before '/', '?', '#'
    colon_idx = cleaned.find(":")
    if colon_idx == -1:
        return True
    first_delim = min(
        (idx for idx in (cleaned.find("/"), cleaned.find("?"), cleaned.find("#")) if idx != -1),
        default=len(cleaned),
    )
    if colon_idx > first_delim:
        return True
    scheme = cleaned[:colon_idx].lower()
    return scheme in _SAFE_SCHEMES


def _esc_text(s: str) -> str:
    return html.escape(s, quote=False)


def _esc_attr(s: str) -> str:
    return html.escape(s, quote=True)


def _render_link(label_html: str, url: str, title: str | None) -> str:
    if not _is_safe_url(url):
        return label_html
    href = _esc_attr(url.strip())
    if title:
        return f'<a href="{href}" title="{_esc_attr(title)}">{label_html}</a>'
    return f'<a href="{href}">{label_html}</a>'


def _render_image(alt: str, url: str, title: str | None) -> str:
    if not _is_safe_url(url):
        return ""
    src = _esc_attr(url.strip())
    alt_esc = _esc_attr(alt)
    if title:
        return f'<img src="{src}" alt="{alt_esc}" title="{_esc_attr(title)}">'
    return f'<img src="{src}" alt="{alt_esc}">'


def _find_matching_bracket(s: str, start: int) -> int:
    """Find matching ']' starting at '[' index `start`, skipping code spans & escapes in O(scan)."""
    depth = 0
    i = start
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _parse_dest_and_title(s: str, start: int) -> tuple[str, str | None, int] | None:
    """Parse `(url ["title"])` starting at `(` index `start`."""
    n = len(s)
    i = start + 1
    while i < n and s[i] in " \t":
        i += 1
    if i >= n:
        return None
    url_start = i
    paren_depth = 0
    while i < n:
        ch = s[i]
        if ch == ")" and paren_depth == 0:
            break
        if ch in " \t\n":
            break
        if ch == "(":
            paren_depth += 1
        elif ch == ")":
            paren_depth -= 1
        i += 1
    url = s[url_start:i]
    while i < n and s[i] in " \t":
        i += 1
    title: str | None = None
    if i < n and s[i] == '"':
        i += 1
        t_start = i
        while i < n and s[i] != '"':
            if s[i] == "\\" and i + 1 < n:
                i += 2
                continue
            i += 1
        if i >= n:
            return None
        title = s[t_start:i]
        i += 1
        while i < n and s[i] in " \t":
            i += 1
    if i >= n or s[i] != ")":
        return None
    return url, title, i + 1


def _render_inline(text: str, refs: dict[str, tuple[str, str | None]]) -> str:
    """Linear-time inline parser for code spans, links/images, and *em*/**strong**."""
    # Token list: ("html", str) or ("star", count)
    tokens: list[tuple[str, str | int]] = []
    i = 0
    n = len(text)
    unclosed_bracket_pos = -1

    while i < n:
        ch = text[i]

        # Backslash escape for punctuation
        if ch == "\\" and i + 1 < n and text[i + 1] in "\\`*_{}[]()#+-.!<>":
            tokens.append(("html", _esc_text(text[i + 1])))
            i += 2
            continue

        # Inline code span
        if ch == "`":
            tick_end = i
            while tick_end < n and text[tick_end] == "`":
                tick_end += 1
            tick_len = tick_end - i
            marker = "`" * tick_len
            close_idx = text.find(marker, tick_end)
            # Ensure closing run has exact length tick_len
            while close_idx != -1:
                after = close_idx + tick_len
                before_ok = close_idx == tick_end or text[close_idx - 1] != "`"
                after_ok = after == n or text[after] != "`"
                if before_ok and after_ok:
                    break
                close_idx = text.find(marker, after)
            if close_idx != -1:
                code_body = text[tick_end:close_idx]
                if len(code_body) >= 2 and code_body.startswith(" ") and code_body.endswith(" ") and code_body.strip():
                    code_body = code_body[1:-1]
                tokens.append(("html", f"<code>{_esc_text(code_body)}</code>"))
                i = close_idx + tick_len
                continue
            tokens.append(("html", marker))
            i = tick_end
            continue

        # Image ![alt](url) or Link [text](url) / [text][ref] / [ref][] / [ref]
        if (ch == "!" and i + 1 < n and text[i + 1] == "[") or ch == "[":
            is_img = ch == "!"
            bracket_start = i + 1 if is_img else i
            if unclosed_bracket_pos == -1 or bracket_start < unclosed_bracket_pos:
                close_b = _find_matching_bracket(text, bracket_start)
                if close_b == -1:
                    # No matching ']' exists anywhere ahead -> avoid O(N^2) rescanning on "[[[["
                    unclosed_bracket_pos = bracket_start
            else:
                close_b = -1

            if close_b != -1:
                inner = text[bracket_start + 1 : close_b]
                after = close_b + 1
                # Inline destination: (url "title")
                if after < n and text[after] == "(":
                    parsed = _parse_dest_and_title(text, after)
                    if parsed is not None:
                        url, title, next_i = parsed
                        if is_img:
                            tokens.append(("html", _render_image(inner, url, title)))
                        else:
                            tokens.append(("html", _render_link(_render_inline(inner, refs), url, title)))
                        i = next_i
                        continue
                # Full or collapsed reference link: [text][ref] or [text][]
                if not is_img and after < n and text[after] == "[":
                    close_r = text.find("]", after + 1)
                    if close_r != -1:
                        ref_key = _norm_label(text[after + 1 : close_r] or inner)
                        if ref_key in refs:
                            url, title = refs[ref_key]
                            tokens.append(("html", _render_link(_render_inline(inner, refs), url, title)))
                            i = close_r + 1
                            continue
                # Shortcut reference link: [ref]
                if not is_img:
                    ref_key = _norm_label(inner)
                    if ref_key in refs:
                        url, title = refs[ref_key]
                        tokens.append(("html", _render_link(_render_inline(inner, refs), url, title)))
                        i = after
                        continue

            tokens.append(("html", _esc_text(ch)))
            i += 1
            continue

        # Delimiter run of '*'
        if ch == "*":
            end = i
            while end < n and text[end] == "*":
                end += 1
            count = end - i
            left_ch = text[i - 1] if i > 0 else ""
            right_ch = text[end] if end < n else ""
            can_open = bool(right_ch and not right_ch.isspace())
            can_close = bool(left_ch and not left_ch.isspace())
            if can_open or can_close:
                tokens.append(("star", f"{count}:{int(can_open)}:{int(can_close)}"))
            else:
                tokens.append(("html", "*" * count))
            i = end
            continue

        # Plain text run
        start = i
        i += 1
        while i < n and text[i] not in "\\`*[!":
            i += 1
        tokens.append(("html", _esc_text(text[start:i])))

    return _resolve_stars_linear(tokens)


def _resolve_stars_linear(tokens: list[tuple[str, str | int]]) -> str:
    """Resolve *em* and **strong** in strictly O(N) time using open-delimiter stacks."""
    # Expand each star run into remaining counts & open/close flags
    n_tok = len(tokens)
    out_parts: list[list[str]] = [[] for _ in range(n_tok)]
    remaining: list[int] = [0] * n_tok
    can_open: list[bool] = [False] * n_tok
    can_close: list[bool] = [False] * n_tok

    for idx, (kind, val) in enumerate(tokens):
        if kind == "html":
            out_parts[idx].append(str(val))
        else:
            cnt_s, op_s, cl_s = str(val).split(":")
            remaining[idx] = int(cnt_s)
            can_open[idx] = op_s == "1"
            can_close[idx] = cl_s == "1"

    open_stack: list[int] = []
    # For each token position, store opening tags appended after and closing tags prepended before.
    open_tags_after: list[list[str]] = [[] for _ in range(n_tok)]
    close_tags_before: list[list[str]] = [[] for _ in range(n_tok)]

    for idx in range(n_tok):
        if tokens[idx][0] != "star":
            continue
        if can_close[idx]:
            # Match against most recent opener on stack
            while remaining[idx] > 0 and open_stack:
                op_idx = open_stack[-1]
                if remaining[op_idx] <= 0:
                    open_stack.pop()
                    continue
                use = 2 if (remaining[idx] >= 2 and remaining[op_idx] >= 2) else 1
                tag = "strong" if use == 2 else "em"
                open_tags_after[op_idx].append(f"<{tag}>")
                close_tags_before[idx].append(f"</{tag}>")
                remaining[op_idx] -= use
                remaining[idx] -= use
                if remaining[op_idx] == 0:
                    open_stack.pop()
        if remaining[idx] > 0 and can_open[idx]:
            open_stack.append(idx)

    pieces: list[str] = []
    for idx in range(n_tok):
        if tokens[idx][0] == "html":
            pieces.extend(out_parts[idx])
        else:
            # Close tags fire before any leftover literal '*', open tags after
            pieces.extend(close_tags_before[idx])
            if remaining[idx] > 0:
                pieces.append("*" * remaining[idx])
            pieces.extend(reversed(open_tags_after[idx]))
    return "".join(pieces)


def _extract_reference_defs(lines: list[str]) -> tuple[list[str], dict[str, tuple[str, str | None]]]:
    refs: dict[str, tuple[str, str | None]] = {}
    kept: list[str] = []
    in_fence: tuple[str, int] | None = None
    for line in lines:
        if in_fence is not None:
            f_ch, f_len = in_fence
            stripped = line.strip()
            if stripped and set(stripped) == {f_ch} and len(stripped) >= f_len:
                in_fence = None
            kept.append(line)
            continue
        m_f = _FENCE_OPEN_RE.match(line)
        if m_f:
            fence = m_f.group(1)
            in_fence = (fence[0], len(fence))
            kept.append(line)
            continue
        m_r = _REF_DEF_RE.match(line)
        if m_r:
            key = _norm_label(m_r.group(1))
            if key not in refs:
                refs[key] = (m_r.group(2), m_r.group(3))
            continue
        kept.append(line)
    return kept, refs


def _parse_list(
    lines: list[str],
    start: int,
    base_indent: int,
    ordered: bool,
    refs: dict[str, tuple[str, str | None]],
) -> tuple[str, int]:
    tag = "ol" if ordered else "ul"
    items_html: list[str] = []
    i = start
    n = len(lines)

    while i < n:
        line = lines[i]
        if not line.strip():
            # Blank line ends list unless next non-blank line continues same list at same indent
            break
        m_ul = _UL_RE.match(line)
        m_ol = _OL_RE.match(line)
        m = m_ol if ordered else m_ul
        other = m_ul if ordered else m_ol

        if m is not None and len(m.group(1)) == base_indent:
            item_text = _render_inline(m.group(3).strip(), refs)
            i += 1
            sub_html_parts: list[str] = []
            while i < n:
                nxt = lines[i]
                if not nxt.strip():
                    break
                n_ul = _UL_RE.match(nxt)
                n_ol = _OL_RE.match(nxt)
                if n_ul and len(n_ul.group(1)) > base_indent:
                    sub, i = _parse_list(lines, i, len(n_ul.group(1)), False, refs)
                    sub_html_parts.append(sub)
                    continue
                if n_ol and len(n_ol.group(1)) > base_indent:
                    sub, i = _parse_list(lines, i, len(n_ol.group(1)), True, refs)
                    sub_html_parts.append(sub)
                    continue
                break
            if sub_html_parts:
                items_html.append(f"<li>{item_text}\n" + "\n".join(sub_html_parts) + "</li>")
            else:
                items_html.append(f"<li>{item_text}</li>")
        elif (m is not None and len(m.group(1)) < base_indent) or (other is not None and len(other.group(1)) <= base_indent):
            break
        else:
            break

    return f"<{tag}>\n" + "\n".join(items_html) + f"\n</{tag}>", i


def _render_blocks(lines: list[str], refs: dict[str, tuple[str, str | None]]) -> str:
    blocks: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        # Fenced code block
        m_f = _FENCE_OPEN_RE.match(line)
        if m_f:
            fence = m_f.group(1)
            f_ch = fence[0]
            f_len = len(fence)
            info = m_f.group(2).strip().split()[0] if m_f.group(2).strip() else ""
            safe_lang = _SAFE_LANG_RE.sub("", info)
            i += 1
            code_lines: list[str] = []
            while i < n:
                stripped = lines[i].strip()
                if stripped and set(stripped) == {f_ch} and len(stripped) >= f_len:
                    i += 1
                    break
                code_lines.append(lines[i])
                i += 1
            code_escaped = _esc_text("\n".join(code_lines))
            if code_lines:
                code_escaped += "\n"
            if safe_lang:
                blocks.append(f'<pre><code class="language-{safe_lang}">{code_escaped}</code></pre>')
            else:
                blocks.append(f"<pre><code>{code_escaped}</code></pre>")
            continue

        # ATX Heading
        m_h = _HEADING_RE.match(line)
        if m_h:
            level = len(m_h.group(1))
            content = _render_inline(m_h.group(2).strip(), refs)
            blocks.append(f"<h{level}>{content}</h{level}>")
            i += 1
            continue

        # Blockquote (supports nested blockquotes & inner blocks)
        if line.lstrip().startswith(">"):
            bq_lines: list[str] = []
            while i < n and lines[i].lstrip().startswith(">"):
                s = lines[i].lstrip()[1:]
                if s.startswith(" "):
                    s = s[1:]
                bq_lines.append(s)
                i += 1
            inner_html = _render_blocks(bq_lines, refs)
            blocks.append(f"<blockquote>\n{inner_html}\n</blockquote>")
            continue

        # Lists
        m_ul = _UL_RE.match(line)
        if m_ul:
            lst_html, i = _parse_list(lines, i, len(m_ul.group(1)), False, refs)
            blocks.append(lst_html)
            continue
        m_ol = _OL_RE.match(line)
        if m_ol:
            lst_html, i = _parse_list(lines, i, len(m_ol.group(1)), True, refs)
            blocks.append(lst_html)
            continue

        # Paragraph
        para_lines: list[str] = []
        while i < n:
            cur = lines[i]
            if not cur.strip():
                break
            if (
                _FENCE_OPEN_RE.match(cur)
                or _HEADING_RE.match(cur)
                or cur.lstrip().startswith(">")
                or _UL_RE.match(cur)
                or _OL_RE.match(cur)
            ):
                break
            para_lines.append(cur.strip())
            i += 1
        blocks.append(f"<p>{_render_inline(' '.join(para_lines), refs)}</p>")

    return "\n".join(blocks)


def render_markdown(text: str) -> str:
    if not isinstance(text, str):
        raise ValueError("Markdown input must be a str")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines, refs = _extract_reference_defs(normalized.split("\n"))
    return _render_blocks(lines, refs)
