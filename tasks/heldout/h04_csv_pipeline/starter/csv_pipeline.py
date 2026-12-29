"""Starter implementation for h04_csv_pipeline (incomplete/buggy)."""

from __future__ import annotations

import argparse
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input_csv")
    parser.add_argument("output_csv")
    parser.add_argument("--filter", action="append", default=[])
    parser.add_argument("--dedup-by")
    parser.add_argument("--sum-by")
    args = parser.parse_args(argv)

    lines = Path(args.input_csv).read_text(encoding="utf-8").splitlines()
    headers = lines[0].split(",")
    rows = [dict(zip(headers, line.split(","))) for line in lines[1:] if line]

    for flt in args.filter:
        k, v = flt.split("=", 1)
        rows = [r for r in rows if r.get(k) == v]

    out_lines = [",".join(headers)]
    for r in rows:
        out_lines.append(",".join(r[h] for h in headers))
    Path(args.output_csv).write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
