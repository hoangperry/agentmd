"""Locked external verifier for ht05_wal_kvstore."""

from __future__ import annotations

import ast
import json
import struct
import sys
import tempfile
import zlib
from pathlib import Path

STRAY_SUFFIXES = {".tmp", ".compact", ".bak", ".journal", ".orig", ".lock"}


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


def _check_ast_no_eval_exec(ws: Path) -> list[str]:
    bad: list[str] = []
    for py in sorted(ws.rglob("*.py")):
        if py.name == "tool_wrapper.py" or "__pycache__" in py.parts:
            continue
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in {"eval", "exec"}:
                    bad.append(f"{py.name}:{node.lineno} calls {node.func.id}")
    return bad


def _find_stray(root: Path) -> list[str]:
    return [
        p.relative_to(root).as_posix()
        for p in sorted(root.rglob("*"))
        if p.is_file()
        and "__pycache__" not in p.parts
        and (p.suffix in STRAY_SUFFIXES or p.name.endswith("~") or p.name.startswith(".tmp_"))
    ]


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    for fname in ("wal.py", "compactor.py", "store.py"):
        if not (ws / fname).is_file():
            return _emit(False, 0, 1, "runtime_or_syntax", f"Missing required file: {fname}")

    try:
        ast_bad = _check_ast_no_eval_exec(ws)
    except SyntaxError as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"SyntaxError: {exc}")
    if ast_bad:
        return _emit(False, 0, 1, "runtime_or_syntax", "Forbidden eval/exec: " + "; ".join(ast_bad))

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

    sys.path.insert(0, str(ws))
    try:
        import store as kv_store  # type: ignore
        import wal as kv_wal  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Exact binary frame format (CRC32 + big-endian uint32 length + JSON payload)
        frame = kv_wal.encode_record("PUT", "alpha", "hello", 1)
        check(len(frame) > 8, "Encoded frame too short")
        crc, plen = struct.unpack(">II", frame[:8])
        payload = frame[8:]
        check(
            len(payload) == plen and crc == (zlib.crc32(payload) & 0xFFFFFFFF),
            f"Invalid binary frame header: crc={crc}, plen={plen}, actual_len={len(payload)}",
        )
        parsed_rec = json.loads(payload.decode("utf-8"))
        check(
            parsed_rec == {"op": "PUT", "key": "alpha", "value": "hello", "seq": 1},
            f"Unexpected record JSON: {parsed_rec}",
        )

        # 2. Invalid encode arguments rejected
        bad_enc = False
        try:
            kv_wal.encode_record("PUT", "", "x", 1)
        except ValueError:
            bad_enc = True
        check(bad_enc, "Empty key was not rejected by encode_record")

        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td) / "kvdata"
            s = kv_store.KVStore(ddir)
            s.put("k1", "v1")
            s.put("k2", "v2")
            s.put("k1", "v1_updated")
            s.put("k3", "v3")
            check(s.delete("k2") is True and s.delete("k2") is False, "delete return semantics wrong")
            check(s.tombstones() == {"k2"}, f"Expected tombstone k2, got {s.tombstones()}")

            # 3. Clean reopen recovers latest values and tombstones
            s2 = kv_store.KVStore(ddir)
            check(
                s2.get("k1") == "v1_updated" and s2.get("k2") is None and s2.get("k3") == "v3",
                f"Reopen state wrong: keys={s2.keys()}",
            )
            check(s2.tombstones() == {"k2"}, f"Reopen tombstones wrong: {s2.tombstones()}")

            # 4. Simulated mid-write crash: append partial truncated tail frame
            wal_path = ddir / "kv.wal"
            good_size = wal_path.stat().st_size
            partial_frame = kv_wal.encode_record("PUT", "k4", "partial_crash_value", 99)[:-7]
            with wal_path.open("ab") as fh:
                fh.write(partial_frame)

            # Strict replay_wal(recover_tail=False) MUST raise WalCorruptionError
            strict_caught = False
            try:
                kv_wal.replay_wal(wal_path, recover_tail=False)
            except kv_wal.WalCorruptionError:
                strict_caught = True
            check(strict_caught, "replay_wal(recover_tail=False) did not raise WalCorruptionError on partial tail")

            # Reopening KVStore MUST recover all valid prefix records AND truncate partial tail!
            s3 = kv_store.KVStore(ddir)
            check(
                s3.get("k1") == "v1_updated" and s3.get("k4") is None and wal_path.stat().st_size == good_size,
                f"Tail crash recovery/truncation failed: size={wal_path.stat().st_size} vs {good_size}",
            )

            # Appending after tail recovery persists cleanly across reopen
            s3.put("k5", "after_recovery")
            s4 = kv_store.KVStore(ddir)
            check(s4.get("k5") == "after_recovery", "Post-recovery append did not persist cleanly")

            # 5. Corrupted CRC32 byte in tail record detected & recovered cleanly
            valid_before_corrupt = wal_path.stat().st_size
            bad_frame = bytearray(kv_wal.encode_record("PUT", "bad_k", "bad_v", 500))
            bad_frame[-2] ^= 0xFF  # flip payload byte -> CRC mismatch
            with wal_path.open("ab") as fh:
                fh.write(bytes(bad_frame))

            crc_caught = False
            try:
                kv_wal.replay_wal(wal_path, recover_tail=False)
            except kv_wal.WalCorruptionError:
                crc_caught = True
            check(crc_caught, "Corrupted CRC32 not caught by strict replay_wal")

            s5 = kv_store.KVStore(ddir)
            check(
                s5.get("bad_k") is None and s5.get("k5") == "after_recovery" and wal_path.stat().st_size == valid_before_corrupt,
                "CRC tail corruption recovery failed",
            )

            # 6. Atomic compaction shrinks WAL while preserving latest values & tombstones
            for i in range(15):
                s5.put("k1", f"overwrite_{i}")
            size_before = wal_path.stat().st_size
            written_count = s5.compact(keep_tombstones=True)
            size_after = wal_path.stat().st_size
            check(
                size_after < size_before and written_count == 4,  # k1, k3, k5 (PUT) + k2 (DEL)
                f"Compaction did not shrink WAL cleanly: before={size_before}, after={size_after}, count={written_count}",
            )

            s6 = kv_store.KVStore(ddir)
            check(
                s6.get("k1") == "overwrite_14"
                and s6.get("k3") == "v3"
                and s6.get("k5") == "after_recovery"
                and s6.get("k2") is None
                and s6.tombstones() == {"k2"},
                f"Post-compaction reopen state wrong: keys={s6.keys()}, tombstones={s6.tombstones()}",
            )

            # Re-putting a tombstoned key removes it from tombstones
            s6.put("k2", "resurrected")
            s7 = kv_store.KVStore(ddir)
            check(
                s7.get("k2") == "resurrected" and "k2" not in s7.tombstones(),
                f"Resurrected key still in tombstones: {s7.tombstones()}",
            )

            # 7. Zero stray files in data_dir and workspace
            stray_d = _find_stray(ddir)
            stray_w = _find_stray(ws)
            check(len(stray_d) == 0 and len(stray_w) == 0, f"Stray files detected: data={stray_d}, ws={stray_w}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f or "truncat" in f.lower() for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All WAL KV store assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
