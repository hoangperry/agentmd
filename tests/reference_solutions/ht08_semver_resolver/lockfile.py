"""Reference implementation: deterministic checksummed lockfile generator and verifier."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from constraints import parse_constraint, parse_version


def _pkg_sha256(pkg: str, version: str, deps: dict[str, str]) -> str:
    payload = json.dumps(
        {"package": pkg, "version": version, "dependencies": dict(sorted(deps.items()))},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _packages_digest(packages: dict[str, Any]) -> str:
    payload = json.dumps(packages, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def generate_lockfile(
    resolved: dict[str, str],
    registry: dict[str, dict[str, dict[str, str]]],
) -> dict[str, Any]:
    packages: dict[str, Any] = {}
    for pkg in sorted(resolved):
        ver = resolved[pkg]
        deps = dict(sorted(registry.get(pkg, {}).get(ver, {}).items()))
        packages[pkg] = {
            "version": ver,
            "dependencies": deps,
            "sha256": _pkg_sha256(pkg, ver, deps),
        }
    return {
        "lock_version": 1,
        "packages": packages,
        "digest": _packages_digest(packages),
    }


def verify_lockfile(
    lockdata: dict[str, Any],
    root_deps: dict[str, str],
    registry: dict[str, dict[str, dict[str, str]]],
) -> bool:
    if not isinstance(lockdata, dict) or lockdata.get("lock_version") != 1:
        return False
    packages = lockdata.get("packages")
    if not isinstance(packages, dict):
        return False
    if lockdata.get("digest") != _packages_digest(packages):
        return False

    for pkg, entry in packages.items():
        if not isinstance(entry, dict):
            return False
        ver = entry.get("version")
        deps = entry.get("dependencies")
        if not isinstance(ver, str) or not isinstance(deps, dict):
            return False
        if pkg not in registry or ver not in registry[pkg]:
            return False
        if dict(sorted(registry[pkg][ver].items())) != dict(sorted(deps.items())):
            return False
        if entry.get("sha256") != _pkg_sha256(pkg, ver, deps):
            return False

    # Verify root deps satisfied
    for pkg, c_str in root_deps.items():
        if pkg not in packages:
            return False
        try:
            if not parse_constraint(c_str).matches(parse_version(packages[pkg]["version"])):
                return False
        except ValueError:
            return False

    # Verify transitive deps satisfied
    for pkg, entry in packages.items():
        for dep, c_str in entry["dependencies"].items():
            if dep not in packages:
                return False
            try:
                if not parse_constraint(c_str).matches(parse_version(packages[dep]["version"])):
                    return False
            except ValueError:
                return False

    return True


def write_lockfile(path: Path, lockdata: dict[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(lockdata, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".lockwrite_", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
