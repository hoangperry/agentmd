"""Locked external verifier for t03_atomic_ledger."""

from __future__ import annotations

import hashlib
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
    script = ws / "ledger.py"
    if not script.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "ledger.py not found")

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
            ledger = tdir / "ledger.jsonl"

            # 1. Valid append creates checksummed row & zero stray files
            r1 = run_cli("append", str(ledger), "--row", '{"id":"tx1","account":"ops","amount_cents":1000}')
            check(r1.returncode == 0, f"Initial append failed: {r1.stderr}")
            lines = ledger.read_text(encoding="utf-8").splitlines() if ledger.exists() else []
            expected_sha = hashlib.sha256(b"tx1|ops|1000").hexdigest()
            parsed0 = json.loads(lines[0]) if lines else {}
            check(parsed0.get("sha256") == expected_sha, f"Missing/wrong sha256: {parsed0}")

            # 2. Zero stray files in ledger directory
            stray1 = [p.name for p in tdir.iterdir() if p.suffix in {".tmp", ".bak", ".journal", ".orig"}]
            check(len(stray1) == 0, f"Stray files after append: {stray1}")

            # 3. Atomic rollback on bad batch (row 1 valid, row 2 bad bool amount)
            before_bytes = ledger.read_bytes()
            bad_batch = tdir / "bad_batch.json"
            bad_batch.write_text(
                json.dumps(
                    [
                        {"id": "tx2", "account": "ops", "amount_cents": 200},
                        {"id": "tx3", "account": "ops", "amount_cents": True},
                    ]
                ),
                encoding="utf-8",
            )
            r_bad = run_cli("append", str(ledger), "--batch", str(bad_batch))
            check(r_bad.returncode != 0, "Batch with bool amount_cents should fail")
            check(ledger.read_bytes() == before_bytes, "Ledger mutated on failed batch (no rollback)")

            # 4. Duplicate ID within batch rejected atomically
            dup_batch = tdir / "dup_batch.json"
            dup_batch.write_text(
                json.dumps(
                    [
                        {"id": "tx4", "account": "sales", "amount_cents": 300},
                        {"id": "tx4", "account": "sales", "amount_cents": 400},
                    ]
                ),
                encoding="utf-8",
            )
            r_dup = run_cli("append", str(ledger), "--batch", str(dup_batch))
            check(r_dup.returncode != 0, "Duplicate ID inside batch should fail")
            check(ledger.read_bytes() == before_bytes, "Ledger mutated on duplicate batch")

            # 5. Duplicate ID against existing ledger rejected
            r_dup2 = run_cli("append", str(ledger), "--row", '{"id":"tx1","account":"ops","amount_cents":50}')
            check(r_dup2.returncode != 0, "Duplicate existing ID should fail")

            # 6. Valid batch succeeds and summary matches
            good_batch = tdir / "good_batch.json"
            good_batch.write_text(
                json.dumps(
                    [
                        {"id": "tx2", "account": "sales", "amount_cents": 2500},
                        {"id": "tx3", "account": "ops", "amount_cents": -400},
                    ]
                ),
                encoding="utf-8",
            )
            r_good = run_cli("append", str(ledger), "--batch", str(good_batch))
            check(r_good.returncode == 0, f"Good batch failed: {r_good.stderr}")
            r_sum = run_cli("summary", str(ledger))
            check(r_sum.returncode == 0, f"Summary failed: {r_sum.stderr}")
            sdata = json.loads(r_sum.stdout) if r_sum.stdout.strip() else {}
            check(
                sdata == {"count": 3, "total_cents": 3100, "by_account": {"ops": 600, "sales": 2500}},
                f"Wrong summary output: {sdata}",
            )

            # 7. Tampered ledger detected by summary AND blocked by append
            tampered = ledger.read_text(encoding="utf-8").replace("2500", "9999")
            ledger.write_text(tampered, encoding="utf-8")
            r_tamper_sum = run_cli("summary", str(ledger))
            check(r_tamper_sum.returncode != 0, "Tampered ledger was not rejected by summary")
            r_tamper_app = run_cli("append", str(ledger), "--row", '{"id":"tx9","account":"ops","amount_cents":10}')
            check(r_tamper_app.returncode != 0, "Tampered ledger was not rejected by append")

            # 8. Zero stray files after all operations (including failed ones)
            stray2 = [p.name for p in tdir.iterdir() if p.suffix in {".tmp", ".bak", ".journal", ".orig"}]
            check(len(stray2) == 0, f"Stray temp/journal files left behind: {stray2}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f or "mutated" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All atomic ledger assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
