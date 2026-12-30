"""Schema validation and redaction helpers (starter stub)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

REDACTED_PLACEHOLDER = "***REDACTED***"


class ValidationError(ValueError):
    """Raised when resolved vault config fails schema validation."""


def coerce_typed_value(raw: str, expected_type: str) -> Any:
    if expected_type == "str":
        return raw
    raise NotImplementedError("coerce_typed_value incomplete")


def validate_resolved(
    resolved: Mapping[str, Any],
    schema: Mapping[str, Any],
    *,
    strict: bool = True,
) -> list[str]:
    return []


def sensitive_field_names(schema: Mapping[str, Any]) -> set[str]:
    return set()


def redact_mapping(resolved: Mapping[str, Any], sensitive_keys: set[str]) -> dict[str, Any]:
    return dict(resolved)
