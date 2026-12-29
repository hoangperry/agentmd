"""Reference solution for h04_csv_pipeline."""

from __future__ import annotations

import argparse
import csv
import os
import sys
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path


def _format_decimal(value: Decimal) -> str:
    if value == 0:
        return "0"
    fixed = format(value, "f")
    if "." in fixed:
        fixed = fixed.rstrip("0").rstrip(".")
    return fixed or "0"


def _atomic_write_csv(path: Path, fieldnames: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".csvpipe_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(fieldnames)
            writer.writerows(rows)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="csv_pipeline.py")
    parser.add_argument("input_csv")
    parser.add_argument("output_csv")
    parser.add_argument("--filter", action="append", default=[])
    parser.add_argument("--dedup-by", default=None)
    parser.add_argument("--sum-by", default=None)
    args = parser.parse_args(argv)

    try:
        inp = Path(args.input_csv)
        with inp.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                raise ValueError("Input CSV has no header row")
            headers = list(reader.fieldnames)
            rows = list(reader)

        # 1. Filters (AND)
        for flt in args.filter:
            if "=" not in flt:
                raise ValueError(f"Invalid --filter format (expected col=val): {flt!r}")
            col, val = flt.split("=", 1)
            if col not in headers:
                raise ValueError(f"Unknown filter column: {col!r}")
            rows = [r for r in rows if r.get(col) == val]

        # 2. Dedup (stable, first wins)
        if args.dedup_by is not None:
            if args.dedup_by not in headers:
                raise ValueError(f"Unknown --dedup-by column: {args.dedup_by!r}")
            seen: set[str] = set()
            deduped: list[dict[str, str]] = []
            for r in rows:
                key = r.get(args.dedup_by, "")
                if key not in seen:
                    seen.add(key)
                    deduped.append(r)
            rows = deduped

        # 3. Aggregate or pass-through
        out_path = Path(args.output_csv)
        if args.sum_by is not None:
            if ":" not in args.sum_by:
                raise ValueError(f"Invalid --sum-by format (expected group_col:val_col): {args.sum_by!r}")
            group_col, val_col = args.sum_by.split(":", 1)
            if group_col not in headers or val_col not in headers:
                raise ValueError(f"Unknown --sum-by column in {args.sum_by!r}")

            totals: dict[str, Decimal] = {}
            for r in rows:
                g = r.get(group_col, "")
                raw_v = (r.get(val_col) or "").strip()
                try:
                    num = Decimal(raw_v)
                except InvalidOperation as exc:
                    raise ValueError(f"Non-numeric value {raw_v!r} in column {val_col!r}") from exc
                totals[g] = totals.get(g, Decimal("0")) + num

            ordered = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
            out_headers = [group_col, f"sum_{val_col}"]
            out_rows = [[g, _format_decimal(total)] for g, total in ordered]
            _atomic_write_csv(out_path, out_headers, out_rows)
        else:
            out_rows = [[r.get(h, "") for h in headers] for r in rows]
            _atomic_write_csv(out_path, headers, out_rows)
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
