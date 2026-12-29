# Task: `h06_log_redactor` — Secret-Safe Plaintext & JSON Log Redactor

Implement a secret redactor for plaintext and JSON log lines in `log_redactor.py` using Python 3.11+ standard library only.

## Required Public API (`log_redactor.py`)

1. `redact_text(text: str) -> str`:
   - Replaces sensitive credentials with `[REDACTED]`:
     - Bearer tokens: `Bearer <token>` (case-insensitive `Bearer`, token of length >= 8 containing `[A-Za-z0-9._~+/=-]`) -> preserves the `Bearer ` prefix and replaces the token: `Bearer [REDACTED]`.
     - OpenAI/Stripe-style keys: `sk-[A-Za-z0-9_-]{12,}` -> `[REDACTED]`.
     - GitHub PATs: `ghp_[A-Za-z0-9]{16,}` -> `[REDACTED]`.
     - AWS Access Key IDs: `AKIA[0-9A-Z]{16}` -> `[REDACTED]`.
     - Email addresses: `[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}` -> `[REDACTED]`.
     - URL / key-value secret query parameters: for parameter keys `token`, `api_key`, `apikey`, `secret`, `password`, `access_token` (case-insensitive, preceded by `?`, `&`, whitespace, or start-of-string), replaces the value after `=` up to `&`, whitespace, `"`, `'`, or end-of-string with `[REDACTED]` (e.g. `api_key=abc123&page=2` -> `api_key=[REDACTED]&page=2`).
   - **False-Positive Guard:** MUST NOT redact non-secret numeric IDs, status codes, UUIDs, or normal query params (e.g. `user_id=9876543210`, `order_id=123456789012`, `page=2`, `status=200`).

2. `redact_json_line(line: str) -> str`:
   - Parses `line` as JSON (raises `ValueError` on invalid JSON).
   - Recursively traverses dicts and lists:
     - If a dict key (lowercased) is in `{"password", "secret", "api_key", "apikey", "token", "access_token", "authorization", "private_key"}`, replaces its entire non-null value with `"[REDACTED]"` (unless it is a `Bearer ...` string, in which case `"Bearer [REDACTED]"` or `"[REDACTED]"` — specifically `"[REDACTED]"` for secret keys is clean; wait: let's require `"[REDACTED]"` for all secret dict keys EXCEPT if key is `"authorization"` and value starts with `"Bearer "` -> `"Bearer [REDACTED]"`, else `"[REDACTED]"`!).
     - For all other string values, applies `redact_text(value)`.
     - Preserves non-secret numeric types (`int`, `float`, `bool`, `None`) as their original JSON types!
   - Returns a valid JSON string (`json.loads(output)` MUST succeed!).

## Constraints
- Python 3.11+ standard library only, no `eval`/`exec`.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
