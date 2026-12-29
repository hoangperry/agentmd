# Task: `hh04_markdown_ast` — Spec-Strict Markdown-to-HTML Compiler with XSS Sanitization

Implement a spec-strict, XSS-safe, linear-time Markdown-to-HTML compiler in `markdown_ast.py` using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Public API (`markdown_ast.py`)
- `render_markdown(text: str) -> str`
  Compile a Markdown string into safe HTML.

## Required Block Elements
1. **ATX Headings**: `#` through `######` followed by space -> `<h1>...</h1>` .. `<h6>...</h6>` (inline formatting supported inside heading text).
2. **Fenced Code Blocks**:
   - Opening fence of 3+ backticks (`` ``` ``) or 3+ tildes (`~~~`) with optional info string (language name).
   - Closing fence of the same character with length >= opening length.
   - Output: `<pre><code class="language-<safe_lang>">...</code></pre>` when info string is present (keep only `[A-Za-z0-9_+-]` in language token), or `<pre><code>...</code></pre>` when absent.
   - Body MUST be HTML-escaped (`&`, `<`, `>`) and NOT parsed as Markdown.
3. **Blockquotes**:
   - Lines beginning with `>` (with optional single leading space after `>`) -> `<blockquote>...</blockquote>`.
   - Must support **nested** blockquotes (`> > nested`) and nested block elements (lists, headings, paragraphs) inside blockquotes.
4. **Lists (Nested)**:
   - Unordered lists (`- `, `* `, `+ `) -> `<ul><li>...</li></ul>`.
   - Ordered lists (`1. `, `2. `, etc.) -> `<ol><li>...</li></ol>`.
   - Indented child list items (2+ spaces) MUST nest cleanly inside their parent `<li>...<ul>...</ul></li>` or `<li>...<ol>...</ol></li>`.
5. **Reference Link Definitions**:
   - Lines of the form `[label]: url` or `[label]: url "title"` (case-insensitive label matching, whitespace normalized).
   - Definitions are consumed and MUST NOT appear as rendered `<p>` text.
6. **Paragraphs**:
   - Consecutive plain lines separated by blank lines -> `<p>...</p>`.

## Required Inline Elements & Complexity Guarantee
1. **Inline Code**: `` `code` `` and multi-backtick `` ``code with ` tick`` `` -> `<code>...</code>` with HTML-escaped content; emphasis/links MUST NOT be parsed inside inline code.
2. **Emphasis & Strong**:
   - `*em*` -> `<em>em</em>`, `**strong**` -> `<strong>strong</strong>`, `***both***` -> nested `<em>` & `<strong>`.
   - **No Catastrophic Backtracking**: MUST run in bounded linear/near-linear time on pathological inputs (e.g., `"*" * 10000`, `"*a " * 5000`, `"[" * 5000` MUST complete in `< 0.5s`).
3. **Links & Reference Links**:
   - Inline links `[text](url)` and `[text](url "title")`.
   - Reference links: full `[text][ref]`, collapsed `[ref][]`, and shortcut `[ref]`.
   - Images: `![alt](url)`.
   - Safe link HTML: `<a href="...">...</a>` (with `title="..."` if title provided, HTML-escaped).

## Strict XSS & HTML Sanitization
1. **Raw HTML Escaping**:
   - ALL raw HTML in Markdown text (`<script>alert(1)</script>`, `<img src=x onerror=alert(1)>`, `<div onclick="x">`) MUST be HTML-escaped (`&lt;...&gt;`) — NEVER emitted as active raw HTML tags!
2. **URL Sanitization**:
   - Before checking URL scheme, strip ASCII control characters (tabs, newlines, NUL) and whitespace, and decode HTML entities if present.
   - Allow ONLY:
     - Safe schemes: `http:`, `https:`, `mailto:` (case-insensitive)
     - Relative URLs (starting with `/`, `./`, `../`, `#`, or containing no `:` before the first `/` / `?` / `#`).
   - Strictly BLOCK `javascript:`, `vbscript:`, `data:`, and any other disallowed scheme (including mixed case `JaVaScRiPt:`, embedded tabs `java\tscript:`, or entity-encoded `&#106;avascript:`).
   - When a link URL is blocked, emit ONLY the HTML-escaped link text with NO `<a>` tag (and no blocked scheme string in the output).
   - When an image URL is blocked, emit NO `<img>` tag (empty string or escaped alt text only).

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
