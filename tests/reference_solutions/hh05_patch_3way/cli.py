"""Reference implementation: CLI for 3-way merge tool."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from merger import merge_files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="patch3way")
    parser.add_argument("--base", required=True)
    parser.add_argument("--ours", required=True)
    parser.add_argument("--theirs", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--ours-label", default="OURS")
    parser.add_argument("--theirs-label", default="THEIRS")
    parser.add_argument("--strategy", default="markers")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    try:
        res = merge_files(
            Path(args.base),
            Path(args.ours),
            Path(args.theirs),
            Path(args.out),
            ours_label=args.ours_label,
            theirs_label=args.theirs_label,
            strategy=args.strategy,
        )
        print(
            json.dumps(
                {
                    "has_conflicts": res.has_conflicts,
                    "conflict_count": res.conflict_count,
                    "out": str(args.out),
                },
                sort_keys=True,
            )
        )
        return 1 if res.has_conflicts else 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
