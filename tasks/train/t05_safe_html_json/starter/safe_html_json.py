"""Starter implementation for t05_safe_html_json (incomplete/buggy)."""

from __future__ import annotations

import html
import json
from typing import Any


def dumps_for_script(obj: Any, *, sort_keys: bool = False) -> str:
    raw = json.dumps(obj, sort_keys=sort_keys)
    return html.escape(raw, quote=False)


def render_script_tag(obj: Any, *, element_id: str, sort_keys: bool = False) -> str:
    payload = dumps_for_script(obj, sort_keys=sort_keys)
    return f'<script id="{element_id}" type="application/json">{payload}</script>'
