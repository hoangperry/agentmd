"""Starter implementation for t03_atomic_ledger (incomplete/buggy)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_app = sub.add_parser("append")
    p_app.add_argument("ledger")
    p_app.add_argument("--row")
    p_app.add_argument("--batch")
    p_sum = sub.add_parser("summary")
    p_sum.add_argument("ledger")
    args = parser.parse_args(argv)

    path = Path(args.ledger)
    if args.cmd == "append":
        rows = [json.loads(args.row)] if args.row else json.loads(Path(args.batch).read_text())
        journal = path.with_suffix(".journal")
        journal.write_text("pending\n")
        with path.open("a", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row) + "\n")
        return 0

    by_acc: dict[str, int] = {}
    total = 0
    count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        amt = row["amount_cents"]
        by_acc[row["account"]] = by_acc.get(row["account"], 0) + amt
        total += amt
        count += 1
    print(json.dumps({"count": count, "total_cents": total, "by_account": by_acc}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
