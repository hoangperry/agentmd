"""Layered profile vault store with inheritance, atomic writes, lockfiles, and redacted diffs."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from schema import (
    REDACTED_PLACEHOLDER,
    ValidationError,
    coerce_typed_value,
    redact_mapping,
    sensitive_field_names,
    validate_resolved,
)

UNSET_MARKER = {"__unset__": True}


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".vault_atomic_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _value_sha256(val: Any) -> str:
    canonical = json.dumps(val, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class VaultStore:
    """Layered environment/profile configuration vault."""

    def __init__(self, vault_dir: Path) -> None:
        self.vault_dir = Path(vault_dir)
        self.schema_path = self.vault_dir / "schema.json"
        self.profiles_dir = self.vault_dir / "profiles"

    def load_schema(self) -> dict[str, Any]:
        if not self.schema_path.is_file():
            raise FileNotFoundError(f"Schema file not found: {self.schema_path}")
        return json.loads(self.schema_path.read_text(encoding="utf-8"))

    def _profile_path(self, env: str) -> Path:
        return self.profiles_dir / f"{env}.json"

    def _load_profile(self, env: str) -> dict[str, Any]:
        p = self._profile_path(env)
        if not p.is_file():
            raise KeyError(f"Profile not found: {env}")
        return json.loads(p.read_text(encoding="utf-8"))

    def profile_chain(self, env: str) -> list[str]:
        chain: list[str] = []
        seen: set[str] = set()
        cur: str | None = env
        while cur is not None:
            if cur in seen:
                raise ValueError(f"Profile inheritance cycle detected at '{cur}'")
            seen.add(cur)
            prof = self._load_profile(cur)
            chain.append(cur)
            parent = prof.get("extends")
            cur = str(parent) if parent is not None else None
        chain.reverse()
        return chain

    def set_entry(self, env: str, key: str, value: Any) -> None:
        prof = self._load_profile(env)
        values = dict(prof.get("values") or {})
        values[key] = value
        updated = {"extends": prof.get("extends"), "values": values}
        _atomic_write_json(self._profile_path(env), updated)

    def resolve(
        self,
        env: str,
        *,
        overrides: Mapping[str, str] | None = None,
        strict: bool = True,
    ) -> dict[str, Any]:
        schema = self.load_schema()
        fields = schema.get("fields") or {}
        resolved: dict[str, Any] = {}

        for key, spec in fields.items():
            if isinstance(spec, Mapping) and "default" in spec:
                resolved[key] = spec["default"]

        for layer_env in self.profile_chain(env):
            prof = self._load_profile(layer_env)
            for key, val in (prof.get("values") or {}).items():
                if val == UNSET_MARKER or (
                    val is None
                    and isinstance(fields.get(key), Mapping)
                    and not bool(fields[key].get("required", False))
                ):
                    resolved.pop(key, None)
                else:
                    resolved[key] = val

        if overrides:
            for key, raw_val in overrides.items():
                spec = fields.get(key)
                if isinstance(spec, Mapping) and "type" in spec:
                    resolved[key] = coerce_typed_value(str(raw_val), str(spec["type"]))
                else:
                    resolved[key] = raw_val

        errors = validate_resolved(resolved, schema, strict=strict)
        if errors:
            raise ValidationError("; ".join(errors))
        return resolved

    def export_lockfile(
        self,
        env: str,
        out_path: Path,
        *,
        overrides: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        schema = self.load_schema()
        sensitive = sensitive_field_names(schema)
        chain = self.profile_chain(env)
        resolved = self.resolve(env, overrides=overrides, strict=True)

        entries: dict[str, dict[str, Any]] = {}
        for key in sorted(resolved.keys()):
            is_sens = key in sensitive
            val = resolved[key]
            entries[key] = {
                "value": REDACTED_PLACEHOLDER if is_sens else val,
                "sha256": _value_sha256(val),
                "sensitive": is_sens,
            }

        core = {"env": env, "chain": chain, "entries": entries}
        lock_sha = hashlib.sha256(
            json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        payload = {**core, "lock_sha256": lock_sha}
        _atomic_write_json(Path(out_path), payload)
        return payload

    def verify_lockfile(
        self,
        env: str,
        lock_path: Path,
        *,
        overrides: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        lp = Path(lock_path)
        if not lp.is_file():
            return {"ok": False, "env": env, "errors": [f"Lockfile not found: {lp}"]}
        try:
            data = json.loads(lp.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return {"ok": False, "env": env, "errors": [f"Malformed lockfile JSON: {exc}"]}

        errors: list[str] = []
        core = {
            "env": data.get("env"),
            "chain": data.get("chain"),
            "entries": data.get("entries"),
        }
        expected_lock_sha = hashlib.sha256(
            json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        if data.get("lock_sha256") != expected_lock_sha:
            errors.append("Lockfile integrity hash mismatch")

        if data.get("env") != env:
            errors.append(f"Lockfile env mismatch: expected '{env}', found '{data.get('env')}'")

        try:
            resolved = self.resolve(env, overrides=overrides, strict=True)
        except Exception as exc:
            errors.append(f"Resolve failed: {exc}")
            return {"ok": False, "env": env, "errors": errors}

        entries = data.get("entries") if isinstance(data.get("entries"), dict) else {}
        if set(entries.keys()) != set(resolved.keys()):
            errors.append("Resolved key set differs from lockfile")

        for key in sorted(set(entries.keys()) & set(resolved.keys())):
            cur_sha = _value_sha256(resolved[key])
            if entries[key].get("sha256") != cur_sha:
                errors.append(f"Value drift detected for key '{key}'")

        return {"ok": len(errors) == 0, "env": env, "errors": errors}

    def diff_profiles(self, env_a: str, env_b: str) -> dict[str, Any]:
        schema = self.load_schema()
        sensitive = sensitive_field_names(schema)
        raw_a = self.resolve(env_a, strict=True)
        raw_b = self.resolve(env_b, strict=True)
        red_a = redact_mapping(raw_a, sensitive)
        red_b = redact_mapping(raw_b, sensitive)

        added = {k: red_b[k] for k in sorted(set(raw_b) - set(raw_a))}
        removed = {k: red_a[k] for k in sorted(set(raw_a) - set(raw_b))}
        changed: dict[str, dict[str, Any]] = {}
        for k in sorted(set(raw_a) & set(raw_b)):
            if raw_a[k] != raw_b[k]:
                changed[k] = {"from": red_a[k], "to": red_b[k]}
        return {"added": added, "removed": removed, "changed": changed}
