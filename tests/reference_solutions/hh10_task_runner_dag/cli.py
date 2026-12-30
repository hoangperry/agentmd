"""CLI entrypoint for topological/parallel DAG task runner."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dag import CycleError, TaskConfigError, load_pipeline
from runner import run_pipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dag-runner")
    parser.add_argument("--config", required=True)
    parser.add_argument("--workdir", default=".")
    parser.add_argument("--cache-dir", default=".dag_cache")
    parser.add_argument("--target", action="append", default=[])
    parser.add_argument("--var", action="append", default=[])
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    overrides: dict[str, str] = {}
    for item in args.var:
        if "=" not in item:
            print(json.dumps({"error": f"Invalid --var format (expected KEY=VAL): {item}"}), file=sys.stderr)
            return 2
        k, v = item.split("=", 1)
        overrides[k] = v

    try:
        pipeline = load_pipeline(Path(args.config), overrides=overrides)
        result = run_pipeline(
            pipeline,
            workdir=Path(args.workdir),
            cache_dir=Path(args.cache_dir),
            targets=args.target or None,
            jobs=args.jobs,
            dry_run=args.dry_run,
            force=args.force,
        )
    except (TaskConfigError, CycleError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2

    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
