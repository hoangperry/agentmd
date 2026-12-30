"""CLI entrypoint for content-addressed backup snapshot tool."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from snapshot import (
    create_snapshot,
    delete_snapshot,
    prune_orphans,
    restore_snapshot,
    verify_snapshot,
)
from store import IntegrityError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="backup-cli")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_bk = sub.add_parser("backup")
    p_bk.add_argument("--repo", required=True)
    p_bk.add_argument("--source", required=True)
    p_bk.add_argument("--id", required=True, dest="snap_id")
    p_bk.add_argument("--chunk-size", type=int, default=4096)

    p_ver = sub.add_parser("verify")
    p_ver.add_argument("--repo", required=True)
    p_ver.add_argument("--id", required=True, dest="snap_id")

    p_res = sub.add_parser("restore")
    p_res.add_argument("--repo", required=True)
    p_res.add_argument("--id", required=True, dest="snap_id")
    p_res.add_argument("--target", required=True)

    p_del = sub.add_parser("delete")
    p_del.add_argument("--repo", required=True)
    p_del.add_argument("--id", required=True, dest="snap_id")

    p_pr = sub.add_parser("prune")
    p_pr.add_argument("--repo", required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    try:
        if args.cmd == "backup":
            src = Path(args.source)
            if not src.is_dir():
                print(json.dumps({"error": f"Source directory not found: {src}"}), file=sys.stderr)
                return 2
            res = create_snapshot(Path(args.repo), src, args.snap_id, chunk_size=args.chunk_size)
            print(json.dumps(res))
            return 0
        if args.cmd == "verify":
            res = verify_snapshot(Path(args.repo), args.snap_id)
            print(json.dumps(res))
            return 0 if res["ok"] else 1
        if args.cmd == "restore":
            res = restore_snapshot(Path(args.repo), args.snap_id, Path(args.target))
            print(json.dumps(res))
            return 0
        if args.cmd == "delete":
            delete_snapshot(Path(args.repo), args.snap_id)
            print(json.dumps({"deleted": True, "snap_id": args.snap_id}))
            return 0
        if args.cmd == "prune":
            res = prune_orphans(Path(args.repo))
            print(json.dumps(res))
            return 0
    except (IntegrityError, KeyError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
