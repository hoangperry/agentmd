"""Reference implementation: incremental DAG build executor."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from cache import BuildCache, compute_target_digest, sha256_file
from graph import BuildGraph


def run_build(
    graph: BuildGraph,
    workspace: Path,
    cache_path: Path,
    targets: Sequence[str] | None = None,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    ws = Path(workspace)
    levels = graph.topo_levels(targets)
    cache = BuildCache(Path(cache_path))
    entries = cache.load()

    dep_digests: dict[str, str] = {}
    executed: list[str] = []
    skipped: list[str] = []

    for level in levels:
        for name in level:
            target = graph.get_target(name)
            digest = compute_target_digest(ws, target, dep_digests)
            dep_digests[name] = digest

            if cache.is_fresh(entries, target, digest, ws):
                skipped.append(name)
                continue

            if dry_run:
                executed.append(name)
                continue

            if target.action is not None:
                target.action(ws)
            elif target.command:
                proc = subprocess.run(
                    list(target.command),
                    cwd=str(ws),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if proc.returncode != 0:
                    detail = (proc.stderr or proc.stdout or "").strip()
                    raise RuntimeError(
                        f"Target {name!r} failed (exit={proc.returncode}): {detail}"
                    )

            out_hashes: dict[str, str] = {}
            for rel in sorted(target.outputs):
                out_path = ws / rel
                if not out_path.is_file():
                    raise RuntimeError(
                        f"Target {name!r} did not produce declared output {rel!r}"
                    )
                out_hashes[rel] = sha256_file(out_path)

            entries[name] = {
                "digest": digest,
                "outputs": out_hashes,
            }
            cache.save(entries)
            executed.append(name)

    return {
        "levels": levels,
        "executed": executed,
        "skipped": skipped,
        "dry_run": dry_run,
    }
