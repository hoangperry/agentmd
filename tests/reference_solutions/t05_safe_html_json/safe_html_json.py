"""Reference solution for t05_safe_html_json."""

from __future__ import annotations

import json
import re
from typing import Any

_ELEMENT_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_:-]*$")

_ESCAPES: dict[str, str] = {
    "<": "\\u003c",
    ">": "\\u003e",
    "&": "\\u0026",
    "\u2028": "\\u2028",
    "\u2029": "\\u2029",
}


def dumps_for_script(obj: Any, *, sort_keys: bool = False) -> str:
    raw = json.dumps(obj, sort_keys=sort_keys, allow_nan=False, ensure_ascii=False)
    for ch, repl in _ESCAPES.items():
        if ch in raw:
            raw = raw.replace(ch, repl)
    return raw


def render_script_tag(obj: Any, *, element_id: str, sort_keys: bool = False) -> str:
    if not isinstance(element_id, str) or not _ELEMENT_ID_RE.match(element_id):
        raise ValueError(f"Invalid HTML script element_id: {element_id!r}")
    payload = dumps_for_script(obj, sort_keys=sort_keys)
    return f'<script id="{element_id}" type="application/json">{payload}</script>'
