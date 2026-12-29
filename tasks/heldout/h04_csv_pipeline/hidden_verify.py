"""Locked external verifier for h04_csv_pipeline."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def _emit(passed: bool, ok: int, total: int, cluster: str, details: str) -> int:
    print(
        json.dumps(
            {
                "passed": passed,
                "assertions_passed": ok,
                "assertions_total": total,
                "error_cluster": "" if passed else cluster,
                "details": details,
            }
        )
    )
    return 0 if passed else 1


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    script = ws / "csv_pipeline.py"
    if not script.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "csv_pipeline.py not found")

    ok = 0
    total = 0
    failures: list[str] = []

    def check(cond: bool, msg: str) -> None:
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            failures.append(msg)

    def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(script), *args],
            cwd=str(ws),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    try:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            inp = tdir / "sales.csv"
            # UTF-8 BOM + quoted comma + embedded newline + duplicates + decimal drift case (0.1 + 0.2)
            raw_csv = (
                "\ufeffid,region,note,amount\n"
                '1,east,"hello, world\nline2",0.1\n'
                '1,east,"duplicate id ignored",99.9\n'
                '2,east,"second east",0.2\n'
                '3,west,"tie_west",0.3\n'
                '4,north,"big",100.00\n'
                '5,south,"skip",50\n'
            )
            inp.write_text(raw_csv, encoding="utf-8")

            # 1. Quoted newline + BOM + stable dedup preserving first occurrence
            out1 = tdir / "dedup.csv"
            r1 = run_cli(str(inp), str(out1), "--dedup-by", "id")
            check(r1.returncode == 0, f"dedup CLI failed: {r1.stderr}")
            with out1.open("r", encoding="utf-8", newline="") as fh:
                rows1 = list(csv.DictReader(fh))
            check(len(rows1) == 5, f"Expected 5 deduped rows, got {len(rows1)}")
            check(
                rows1 and rows1[0]["note"] == "hello, world\nline2" and rows1[0]["amount"] == "0.1",
                f"BOM/quoted-newline/first-win failed: {rows1[0] if rows1 else None}",
            )

            # 2. Dedup + exact Decimal sum-by + tie-breaking (descending sum, ascending group_col)
            out2 = tdir / "agg.csv"
            r2 = run_cli(str(inp), str(out2), "--dedup-by", "id", "--sum-by", "region:amount")
            check(r2.returncode == 0, f"sum-by CLI failed: {r2.stderr}")
            with out2.open("r", encoding="utf-8", newline="") as fh:
                rows2 = list(csv.reader(fh))
            expected2 = [
                ["region", "sum_amount"],
                ["north", "100"],
                ["south", "50"],
                ["east", "0.3"],
                ["west", "0.3"],
            ]
            check(rows2 == expected2, f"sum-by/Decimal/tie-break mismatch: {rows2}")

            # 3. Multiple --filter AND semantics
            out3 = tdir / "filtered.csv"
            r3 = run_cli(str(inp), str(out3), "--filter", "region=east", "--filter", "id=2")
            check(r3.returncode == 0, f"multi-filter failed: {r3.stderr}")
            with out3.open("r", encoding="utf-8", newline="") as fh:
                rows3 = list(csv.DictReader(fh))
            check(len(rows3) == 1 and rows3[0]["id"] == "2", f"multi-filter rows wrong: {rows3}")

            # 4. Invalid column fails atomically without modifying existing output
            sentinel = "keep,me\n1,2\n"
            out4 = tdir / "existing.csv"
            out4.write_text(sentinel, encoding="utf-8")
            r4 = run_cli(str(inp), str(out4), "--filter", "nonexistent=1")
            check(r4.returncode != 0, "Invalid filter column did not exit non-zero")
            check(out4.read_text(encoding="utf-8") == sentinel, "Existing output was clobbered on error")

            # 5. Non-numeric sum value rejected
            bad_num = tdir / "bad.csv"
            bad_num.write_text("g,v\na,not_a_number\n", encoding="utf-8")
            r5 = run_cli(str(bad_num), str(out4), "--sum-by", "g:v")
            check(r5.returncode != 0, "Non-numeric sum value not rejected")
            check(out4.read_text(encoding="utf-8") == sentinel, "Output mutated on bad numeric value")

            # 6. Zero stray files
            stray = [p.name for p in tdir.iterdir() if p.suffix in {".tmp", ".bak", ".journal", ".orig"}]
            check(len(stray) == 0, f"Stray files left behind: {stray}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f or "clobbered" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All csv_pipeline assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
