"""Schema validation, typed coercion, and strict redaction helpers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

REDACTED_PLACEHOLDER = "***REDACTED***"


class ValidationError(ValueError):
    """Raised when resolved vault config fails schema validation."""


def coerce_typed_value(raw: str, expected_type: str) -> Any:
    if expected_type == "str":
        return str(raw)
    if expected_type == "int":
        text = str(raw).strip()
        if not text or (text[0] in "+-" and not text[1:].isdigit()) or (text[0] not in "+-" and not text.isdigit()):
            raise ValidationError(f"Cannot coerce value to int: invalid integer syntax")
        return int(text)
    if expected_type == "bool":
        low = str(raw).strip().lower()
        if low in {"true", "1", "yes"}:
            return True
        if low in {"false", "0", "no"}:
            return False
        raise ValidationError("Cannot coerce value to bool: expected true/false/1/0/yes/no")
    raise ValidationError(f"Unsupported schema field type: {expected_type!r}")


def _matches_type(val: Any, expected_type: str) -> bool:
    if expected_type == "str":
        return isinstance(val, str)
    if expected_type == "int":
        return isinstance(val, int) and not isinstance(val, bool)
    if expected_type == "bool":
        return isinstance(val, bool)
    return False


def sensitive_field_names(schema: Mapping[str, Any]) -> set[str]:
    fields = schema.get("fields") or {}
    return {
        str(k)
        for k, spec in fields.items()
        if isinstance(spec, Mapping) and bool(spec.get("sensitive", False))
    }


def validate_resolved(
    resolved: Mapping[str, Any],
    schema: Mapping[str, Any],
    *,
    strict: bool = True,
) -> list[str]:
    fields = schema.get("fields")
    if not isinstance(fields, Mapping):
        return ["Schema missing 'fields' mapping"]

    errors: list[str] = []
    for key, spec in sorted(fields.items()):
        if not isinstance(spec, Mapping):
            errors.append(f"Field '{key}' schema definition must be a mapping")
            continue
        req = bool(spec.get("required", False))
        expected_type = str(spec.get("type", ""))
        if key not in resolved:
            if req:
                errors.append(f"Missing required field '{key}'")
            continue
        val = resolved[key]
        if not _matches_type(val, expected_type):
            errors.append(
                f"Field '{key}' has invalid type '{type(val).__name__}', expected '{expected_type}'"
            )

    if strict:
        for key in sorted(resolved.keys()):
            if key not in fields:
                errors.append(f"Unknown field '{key}' not declared in schema")

    return errors


def redact_mapping(resolved: Mapping[str, Any], sensitive_keys: set[str]) -> dict[str, Any]:
    return {
        k: (REDACTED_PLACEHOLDER if k in sensitive_keys else v)
        for k, v in resolved.items()
    }
