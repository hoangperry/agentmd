"""Reference implementation: CLI entry point for mini-buildsys."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from executor import run_build
from graph import BuildGraph, Target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="minibuild")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--cache", required=True)
    parser.add_argument("--target", action="append", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        g = BuildGraph()
        for t in manifest.get("targets", []):
            g.add_target(
                Target(
                    name=t["name"],
                    deps=tuple(t.get("deps", ())),
                    inputs=tuple(t.get("inputs", ())),
                    outputs=tuple(t.get("outputs", ())),
                    command=tuple(t.get("command", ())),
                )
            )
        res = run_build(
            g,
            Path(args.workspace),
            Path(args.cache),
            targets=args.target,
            dry_run=args.dry_run,
        )
        print(json.dumps(res, sort_keys=True))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
