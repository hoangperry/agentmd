"""Reference solution for h06_log_redactor."""

from __future__ import annotations

import json
import re
from typing import Any

_BEARER_RE = re.compile(r"\b(Bearer)\s+([A-Za-z0-9._~+/=-]{8,})\b", re.IGNORECASE)
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b")
_GHP_RE = re.compile(r"\bghp_[A-Za-z0-9]{16,}\b")
_AWS_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_QUERY_SECRET_RE = re.compile(
    r"(^|[?&\s\"'])(token|api_key|apikey|secret|password|access_token)=([^\s&\"']+)",
    re.IGNORECASE,
)

_SECRET_KEYS = {
    "password",
    "secret",
    "api_key",
    "apikey",
    "token",
    "access_token",
    "authorization",
    "private_key",
}


def redact_text(text: str) -> str:
    out = _BEARER_RE.sub(lambda m: f"{m.group(1)} [REDACTED]", text)
    out = _SK_RE.sub("[REDACTED]", out)
    out = _GHP_RE.sub("[REDACTED]", out)
    out = _AWS_RE.sub("[REDACTED]", out)
    out = _EMAIL_RE.sub("[REDACTED]", out)
    out = _QUERY_SECRET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}=[REDACTED]", out)
    return out


def _redact_obj(obj: Any) -> Any:
    if isinstance(obj, dict):
        result: dict[str, Any] = {}
        for k, v in obj.items():
            k_low = str(k).lower()
            if k_low in _SECRET_KEYS and v is not None:
                if k_low == "authorization" and isinstance(v, str) and v.lower().startswith("bearer "):
                    result[k] = f"{v[:6]} [REDACTED]"
                else:
                    result[k] = "[REDACTED]"
            else:
                result[k] = _redact_obj(v)
        return result
    if isinstance(obj, list):
        return [_redact_obj(item) for item in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


def redact_json_line(line: str) -> str:
    try:
        data = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON log line: {exc.msg}") from exc
    return json.dumps(_redact_obj(data))
