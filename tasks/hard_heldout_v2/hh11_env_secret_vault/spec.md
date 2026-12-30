# Task: `hh11_env_secret_vault` — Layered Profile & Config Vault CLI

Implement a 3-file layered profile/config vault CLI (`schema.py`, `vault.py`, `cli.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `schema.py`
- `REDACTED_PLACEHOLDER = "***REDACTED***"`
- `class ValidationError(ValueError): pass`
- `coerce_typed_value(raw: str, expected_type: str) -> Any`:
  - Converts CLI/env string `raw` into `expected_type` in `{"str", "int", "bool"}`:
    - `"str"` -> `str(raw)`
    - `"int"` -> `int(raw)` (reject floats/non-integers with `ValidationError`)
    - `"bool"` -> `"true"`/`"1"`/`"yes"` (case-insensitive) -> `True`; `"false"`/`"0"`/`"no"` -> `False`; else `ValidationError`.
    - Unknown `expected_type` -> `ValidationError`.
- `validate_resolved(resolved: Mapping[str, Any], schema: Mapping[str, Any], *, strict: bool = True) -> list[str]`:
  - `schema` has `"fields": {key: {"type": "str"|"int"|"bool", "required": bool, "sensitive": bool, "default": ...}}`.
  - Returns list of validation error messages (empty list when valid):
    - Missing required field -> error.
    - Wrong Python type (`bool` MUST NOT pass as `int`!) -> error (NEVER embed raw sensitive values in error messages!).
    - When `strict=True`, any key in `resolved` not declared in `schema["fields"]` -> error.
- `sensitive_field_names(schema: Mapping[str, Any]) -> set[str]`: returns set of field names with `sensitive == True`.
- `redact_mapping(resolved: Mapping[str, Any], sensitive_keys: set[str]) -> dict[str, Any]`:
  - Returns a new dict replacing every key in `sensitive_keys` with `REDACTED_PLACEHOLDER`.

### 2. `vault.py`
- `UNSET_MARKER = {"__unset__": True}`
- `class VaultStore`:
  - `__init__(self, vault_dir: Path)`: expects `schema.json` and `profiles/<env>.json` under `vault_dir`.
  - Profile JSON format: `{"extends": "<parent_env>" | null, "values": {key: val_or_unset_marker}}`.
  - `profile_chain(self, env: str) -> list[str]`:
    - Resolves inheritance order from root ancestor to `env` (e.g. `["base", "staging", "prod"]`).
    - Raises `KeyError` if `env` or any parent profile file is missing.
    - Raises `ValueError` if an inheritance cycle is detected (`a -> b -> a`).
  - `set_entry(self, env: str, key: str, value: Any) -> None`:
    - Updates `values[key] = value` in `profiles/<env>.json` **atomically** (temp file in `profiles/` + flush + `os.fsync` + `os.replace`, zero stray `.tmp`/`.bak`/`.journal`/`.orig`/`.lock` files).
  - `resolve(self, env: str, *, overrides: Mapping[str, str] | None = None, strict: bool = True) -> dict[str, Any]`:
    - Starts with schema `"default"` values (for fields that declare `"default"`).
    - Applies profiles in `profile_chain(env)` order:
      - If a profile maps a key to `{"__unset__": True}` (or `None` when field is optional), removes the key from resolved dict!
      - Otherwise sets `resolved[key] = val`.
    - Applies `overrides` (mapping `key -> raw_string`), coercing via `coerce_typed_value` using the schema's declared field type (or keeping string if key not in schema so `strict=True` catches unknown keys cleanly).
    - Validates final dict via `validate_resolved(..., strict=strict)`; raises `ValidationError` if any errors exist (without leaking sensitive values in the exception message!).
    - Returns the resolved dict.
  - `export_lockfile(self, env: str, out_path: Path, *, overrides: Mapping[str, str] | None = None) -> dict[str, Any]`:
    - Resolves and validates `env`.
    - For each key (sorted), records `{"value": REDACTED_PLACEHOLDER if sensitive else val, "sha256": sha256(canonical_json(val)), "sensitive": bool}`.
    - Computes `lock_sha256` = SHA-256 of canonical JSON of `{"env": env, "chain": chain, "entries": entries}`.
    - Writes lockfile **atomically** to `out_path` (MUST NEVER contain any raw sensitive value!).
    - Returns the lockfile payload.
  - `verify_lockfile(self, env: str, lock_path: Path, *, overrides: Mapping[str, str] | None = None) -> dict[str, Any]`:
    - Loads `lock_path`, verifies `lock_sha256` integrity, re-resolves `env`, and verifies every key's `sha256` and key set match!
    - Returns `{"ok": len(errors) == 0, "env": env, "errors": errors}`.
  - `diff_profiles(self, env_a: str, env_b: str) -> dict[str, Any]`:
    - Resolves both profiles, redacts sensitive fields FIRST, and returns `{"added": {...}, "removed": {...}, "changed": {k: {"from": ..., "to": ...}}}` (if a sensitive key changed its underlying value, include it in `"changed"` with `{"from": REDACTED_PLACEHOLDER, "to": REDACTED_PLACEHOLDER}` while omitting unchanged sensitive keys!).

### 3. `cli.py`
Subcommands (all emit compact JSON to stdout):
- `python3 cli.py resolve --vault <dir> --env <name> [--show-sensitive] [--override K=V ...]`
  - Redacts sensitive keys by default; only reveals raw values if `--show-sensitive` is explicitly passed!
- `python3 cli.py set --vault <dir> --env <name> --key <k> --value <v> [--type str|int|bool]`
- `python3 cli.py lock --vault <dir> --env <name> --out <file> [--override K=V ...]`
- `python3 cli.py verify-lock --vault <dir> --env <name> --lock <file> [--override K=V ...]`
- `python3 cli.py diff --vault <dir> --from <env_a> --to <env_b>`

Exit codes:
- `0`: success (`verify-lock` returns `0` iff `ok is True`).
- `1`: validation/cycle/missing-profile/lock-mismatch error.
- `2`: invalid CLI usage or missing `--vault` directory.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, `.orig`, or `.lock` files.
