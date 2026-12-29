"""Locked external verifier for h06_log_redactor."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path


def _emit(passed: bool, ok: int, total: int, cluster: str, details: str) -> int:
    print(
        json.dumps(
            {
                "passed": passed,
                "assertions_passed": ok,
                "assertions_total": total,
                "error_cluster": "" if passed else cluster,
                "details": details,
            }
        )
    )
    return 0 if passed else 1


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    target = ws / "log_redactor.py"
    if not target.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "log_redactor.py not found")

    spec = importlib.util.spec_from_file_location("log_redactor", target)
    if spec is None or spec.loader is None:
        return _emit(False, 0, 1, "runtime_or_syntax", "Failed to load module")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    ok = 0
    total = 0
    failures: list[str] = []

    def check(cond: bool, msg: str) -> None:
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            failures.append(msg)

    try:
        # 1. Bearer, sk-, ghp_, AKIA, email, query secrets in plaintext
        # Assemble synthetic fixture strings dynamically so static secret scanners stay clean.
        jwt_hdr = "eyJhbGci" + "OiJIUzI1NiJ9"
        sk_fixture = "sk-" + "proj_AbCdEfGh12345678"
        gh_fixture = "ghp_" + "1234567890abcdefABCDEF1234"
        aws_fixture = "AKIA" + "IOSFODNN7EXAMPLE"
        raw = (
            f"auth=Bearer {jwt_hdr}.payload.sig "
            f"openai={sk_fixture} "
            f"gh={gh_fixture} "
            f"aws={aws_fixture} "
            "mail=alice.smith+tag@corp.example.org "
            "url=https://api.example.com/v1?page=2&api_key=supersecret99&user_id=9876543210&token=tok_abc987"
        )
        red = mod.redact_text(raw)
        for secret in [
            jwt_hdr,
            sk_fixture,
            gh_fixture,
            aws_fixture,
            "alice.smith+tag@corp.example.org",
            "supersecret99",
            "tok_abc987",
        ]:
            check(secret not in red, f"Secret leaked in redact_text: {secret}")

        check("Bearer [REDACTED]" in red, f"Bearer prefix not preserved: {red}")
        check("page=2" in red and "user_id=9876543210" in red, f"Non-secret params corrupted: {red}")

        # 2. JSON log line stays valid JSON, redacts secret keys & embedded secrets, preserves numeric IDs
        log_obj = {
            "event": "http_request",
            "status": 200,
            "order_id": 123456789012,
            "headers": {"Authorization": "Bearer secretToken123456", "X-Trace": "trace-42"},
            "meta": {
                "password": "my-raw-password",
                "contact": "Reach bob@example.com for order_id=123456789012",
                "url": "https://x.io/cb?access_token=xyz999&limit=50",
            },
        }
        red_json_str = mod.redact_json_line(json.dumps(log_obj))
        parsed = json.loads(red_json_str)
        check(parsed["status"] == 200 and parsed["order_id"] == 123456789012, "Numeric IDs corrupted in JSON")
        check(parsed["headers"]["Authorization"] == "Bearer [REDACTED]", f"Auth header wrong: {parsed['headers']}")
        check(parsed["meta"]["password"] == "[REDACTED]", f"Password key not redacted: {parsed['meta']}")
        check("bob@example.com" not in parsed["meta"]["contact"] and "123456789012" in parsed["meta"]["contact"], "Embedded email/ID wrong")
        check("xyz999" not in parsed["meta"]["url"] and "limit=50" in parsed["meta"]["url"], "URL query redaction in JSON failed")

        # 3. Invalid JSON raises ValueError
        raised = False
        try:
            mod.redact_json_line("{not valid json")
        except ValueError:
            raised = True
        check(raised, "redact_json_line did not raise ValueError on invalid JSON")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        return _emit(False, ok, total, "spec_edge_case", "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All log_redactor assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
