"""Parallel DAG task executor with content-hash caching, dry-run, and failure propagation."""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from dag import topological_levels


def _file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".cache_atomic_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        data = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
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


def _compute_fingerprint(
    name: str,
    spec: dict[str, Any],
    workdir: Path,
    dep_fingerprints: dict[str, str],
) -> str:
    inputs_hashes = {
        rel: (_file_sha256(workdir / rel) or "<missing>")
        for rel in sorted(spec.get("inputs") or [])
    }
    deps_map = {
        dep: dep_fingerprints.get(dep, "")
        for dep in sorted(spec.get("deps") or [])
    }
    canonical = json.dumps(
        {
            "name": name,
            "command": spec["command"],
            "inputs": inputs_hashes,
            "deps": deps_map,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _is_up_to_date(
    name: str,
    spec: dict[str, Any],
    fingerprint: str,
    workdir: Path,
    cache_entries: dict[str, Any],
    *,
    force: bool,
) -> bool:
    if force:
        return False
    cached = cache_entries.get(name)
    if not isinstance(cached, dict) or cached.get("fingerprint") != fingerprint:
        return False
    cached_outputs = cached.get("outputs_sha256")
    if not isinstance(cached_outputs, dict):
        return False
    for rel in spec.get("outputs") or []:
        cur = _file_sha256(workdir / rel)
        if cur is None or cur != cached_outputs.get(rel):
            return False
    return True


def run_pipeline(
    pipeline: dict[str, Any],
    *,
    workdir: Path,
    cache_dir: Path,
    targets: Sequence[str] | None = None,
    jobs: int = 1,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    if jobs < 1:
        raise ValueError("jobs must be >= 1")

    work = Path(workdir).resolve()
    cdir = Path(cache_dir).resolve()
    tasks_map: dict[str, dict[str, Any]] = pipeline["tasks"]
    levels = topological_levels(tasks_map, targets)

    cache_file = cdir / "runner_cache.json"
    cache_entries: dict[str, Any] = {}
    if cache_file.is_file():
        try:
            loaded = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cache_entries = loaded
        except json.JSONDecodeError:
            cache_entries = {}

    task_reports: dict[str, dict[str, Any]] = {}
    fingerprints: dict[str, str] = {}
    failed_or_blocked: set[str] = set()

    if dry_run:
        for level in levels:
            for name in level:
                spec = tasks_map[name]
                fp = _compute_fingerprint(name, spec, work, fingerprints)
                fingerprints[name] = fp
                up_to_date = _is_up_to_date(name, spec, fp, work, cache_entries, force=force)
                task_reports[name] = {
                    "status": "would_skip" if up_to_date else "would_run",
                    "exit_code": None,
                }
        return {"ok": True, "dry_run": True, "levels": levels, "tasks": task_reports}

    def _exec_one(cmd: list[str]) -> int:
        proc = subprocess.run(
            cmd,
            cwd=str(work),
            shell=False,
            capture_output=True,
            text=True,
            check=False,
        )
        return int(proc.returncode)

    cache_dirty = False
    for level in levels:
        to_run: list[tuple[str, dict[str, Any], str]] = []
        for name in level:
            spec = tasks_map[name]
            if any(dep in failed_or_blocked for dep in spec.get("deps") or []):
                failed_or_blocked.add(name)
                task_reports[name] = {"status": "blocked", "exit_code": None}
                continue
            fp = _compute_fingerprint(name, spec, work, fingerprints)
            fingerprints[name] = fp
            if _is_up_to_date(name, spec, fp, work, cache_entries, force=force):
                task_reports[name] = {"status": "skipped", "exit_code": 0}
            else:
                to_run.append((name, spec, fp))

        if not to_run:
            continue

        if jobs == 1 or len(to_run) == 1:
            outcomes = [(name, spec, fp, _exec_one(spec["command"])) for name, spec, fp in to_run]
        else:
            outcomes = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
                fut_map = {
                    pool.submit(_exec_one, spec["command"]): (name, spec, fp)
                    for name, spec, fp in to_run
                }
                for fut in concurrent.futures.as_completed(fut_map):
                    name, spec, fp = fut_map[fut]
                    outcomes.append((name, spec, fp, fut.result()))
            outcomes.sort(key=lambda item: item[0])

        for name, spec, fp, rc in outcomes:
            if rc == 0:
                out_hashes: dict[str, str] = {}
                for rel in spec.get("outputs") or []:
                    digest = _file_sha256(work / rel)
                    if digest is not None:
                        out_hashes[rel] = digest
                cache_entries[name] = {
                    "fingerprint": fp,
                    "outputs_sha256": out_hashes,
                }
                cache_dirty = True
                task_reports[name] = {"status": "ran", "exit_code": 0}
            else:
                failed_or_blocked.add(name)
                task_reports[name] = {"status": "failed", "exit_code": rc}

    if cache_dirty or not cache_file.exists():
        _atomic_write_json(cache_file, cache_entries)

    return {
        "ok": len(failed_or_blocked) == 0,
        "dry_run": False,
        "levels": levels,
        "tasks": task_reports,
    }
