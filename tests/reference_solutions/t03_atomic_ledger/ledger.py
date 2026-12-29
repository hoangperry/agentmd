"""Reference solution for t03_atomic_ledger."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any


def compute_sha256(row_id: str, account: str, amount_cents: int) -> str:
    payload = f"{row_id}|{account}|{amount_cents}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _validate_row_fields(obj: Any) -> tuple[str, str, int]:
    if not isinstance(obj, dict):
        raise ValueError("Row must be a JSON object")
    row_id = obj.get("id")
    account = obj.get("account")
    amount = obj.get("amount_cents")
    if not isinstance(row_id, str) or not row_id.strip():
        raise ValueError("Field 'id' must be a non-empty string")
    if not isinstance(account, str) or not account.strip():
        raise ValueError("Field 'account' must be a non-empty string")
    if isinstance(amount, bool) or not isinstance(amount, int):
        raise ValueError("Field 'amount_cents' must be a strict int (not bool)")
    return row_id, account, amount


def load_verified_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            raise ValueError(f"Empty/corrupted line at line {lineno}")
        obj = json.loads(line)
        row_id, account, amount = _validate_row_fields(obj)
        expected_sha = compute_sha256(row_id, account, amount)
        if obj.get("sha256") != expected_sha:
            raise ValueError(f"Checksum mismatch at line {lineno} for id={row_id!r}")
        if row_id in seen_ids:
            raise ValueError(f"Duplicate id in ledger: {row_id!r}")
        seen_ids.add(row_id)
        rows.append(
            {
                "id": row_id,
                "account": account,
                "amount_cents": amount,
                "sha256": expected_sha,
            }
        )
    return rows


def atomic_write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".ledger_write_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, separators=(",", ":")) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ledger.py")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_app = sub.add_parser("append")
    p_app.add_argument("ledger")
    grp = p_app.add_mutually_exclusive_group(required=True)
    grp.add_argument("--row")
    grp.add_argument("--batch")

    p_sum = sub.add_parser("summary")
    p_sum.add_argument("ledger")

    args = parser.parse_args(argv)
    path = Path(args.ledger)

    try:
        if args.cmd == "append":
            existing = load_verified_rows(path)
            seen_ids = {r["id"] for r in existing}

            if args.row is not None:
                raw_items = [json.loads(args.row)]
            else:
                batch_data = json.loads(Path(args.batch).read_text(encoding="utf-8"))
                if not isinstance(batch_data, list):
                    raise ValueError("--batch file must contain a JSON array")
                raw_items = batch_data

            new_rows: list[dict[str, Any]] = []
            for item in raw_items:
                row_id, account, amount = _validate_row_fields(item)
                if row_id in seen_ids:
                    raise ValueError(f"Duplicate id: {row_id!r}")
                seen_ids.add(row_id)
                new_rows.append(
                    {
                        "id": row_id,
                        "account": account,
                        "amount_cents": amount,
                        "sha256": compute_sha256(row_id, account, amount),
                    }
                )

            atomic_write_jsonl(path, existing + new_rows)
            return 0

        if not path.is_file():
            raise ValueError(f"Ledger file not found: {path}")
        rows = load_verified_rows(path)
        by_account: dict[str, int] = {}
        total_cents = 0
        for row in rows:
            acc = row["account"]
            amt = row["amount_cents"]
            by_account[acc] = by_account.get(acc, 0) + amt
            total_cents += amt
        print(
            json.dumps(
                {
                    "count": len(rows),
                    "total_cents": total_cents,
                    "by_account": by_account,
                },
                sort_keys=True,
            )
        )
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
