"""Reference implementation: CLI entry point for mini-VCS."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from index import checkout_branch, commit_staged, create_branch, log_history, stage_file
from merge import merge_branch
from store import init_repo


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mvcs")
    parser.add_argument("--repo", required=True)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    p_add = sub.add_parser("add")
    p_add.add_argument("path")
    p_commit = sub.add_parser("commit")
    p_commit.add_argument("-m", "--message", required=True)
    p_branch = sub.add_parser("branch")
    p_branch.add_argument("name")
    p_co = sub.add_parser("checkout")
    p_co.add_argument("name")
    p_merge = sub.add_parser("merge")
    p_merge.add_argument("name")
    sub.add_parser("log")

    args = parser.parse_args(argv)
    repo = Path(args.repo)
    try:
        if args.cmd == "init":
            init_repo(repo)
        elif args.cmd == "add":
            print(stage_file(repo, args.path))
        elif args.cmd == "commit":
            print(commit_staged(repo, args.message))
        elif args.cmd == "branch":
            create_branch(repo, args.name)
        elif args.cmd == "checkout":
            checkout_branch(repo, args.name)
        elif args.cmd == "merge":
            res = merge_branch(repo, args.name)
            print(json.dumps(res, sort_keys=True))
            return 0 if res.get("status") != "conflict" else 1
        elif args.cmd == "log":
            print(json.dumps(log_history(repo), sort_keys=True))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
