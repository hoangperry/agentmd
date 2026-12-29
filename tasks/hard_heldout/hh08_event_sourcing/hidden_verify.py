"""Locked external verifier for hh08_event_sourcing."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

STRAY_SUFFIXES = {".tmp", ".bak", ".journal", ".orig", ".lock"}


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


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    for fname in ("events.py", "store.py", "projections.py", "replay.py"):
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
        import events as mod_ev  # type: ignore
        import projections as mod_proj  # type: ignore
        import replay as mod_rep  # type: ignore
        import store as mod_st  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Schema upcaster v1 -> v2 (ItemAdded & OrderCreated, non-mutating)
        v1_add = mod_ev.Event("o1", 2, "ItemAdded", 1, {"sku": "BOOK", "qty": 2, "price_cents": 1500})
        v2_add = mod_ev.upcast_event(v1_add)
        check(
            v2_add.schema_version == 2
            and v2_add.payload == {"sku": "BOOK", "qty": 2, "unit_price_cents": 1500, "currency": "USD"}
            and "price_cents" in v1_add.payload,
            f"v1->v2 ItemAdded upcast wrong: {v2_add}",
        )
        v1_create = mod_ev.Event("o1", 1, "OrderCreated", 1, {"customer": "alice"})
        v2_create = mod_ev.upcast_event(v1_create)
        check(
            v2_create.schema_version == 2 and v2_create.payload == {"customer": "alice", "currency": "USD"},
            f"v1->v2 OrderCreated upcast wrong: {v2_create}",
        )

        # 2. Optimistic concurrency check rejects stale expected_version without partial append
        st = mod_st.EventStore()
        e1 = st.append(
            "ord-1",
            0,
            [{"event_type": "OrderCreated", "schema_version": 1, "payload": {"customer": "alice"}}],
            command_id="cmd-create-1",
        )
        check(len(e1) == 1 and st.stream_version("ord-1") == 1, "Initial append failed")

        conc_caught = False
        try:
            st.append(
                "ord-1",
                0,
                [{"event_type": "ItemAdded", "payload": {"sku": "PEN", "qty": 1, "unit_price_cents": 100}}],
                command_id="cmd-stale",
            )
        except mod_st.ConcurrencyError:
            conc_caught = True
        check(conc_caught and st.stream_version("ord-1") == 1, "Stale expected_version did not raise ConcurrencyError cleanly")

        # 3. Idempotent command deduplication returns previously committed events without duplicating
        e1_dup = st.append(
            "ord-1",
            0,  # stale version, but same command_id -> idempotent replay!
            [{"event_type": "OrderCreated", "schema_version": 1, "payload": {"customer": "alice"}}],
            command_id="cmd-create-1",
        )
        check(
            e1_dup == e1 and st.stream_version("ord-1") == 1,
            f"Idempotent command dedup failed: {e1_dup} vs {e1}, ver={st.stream_version('ord-1')}",
        )

        # 4. Mix v1 and v2 events in the same stream + snapshot + tail replay equivalence
        st.append(
            "ord-1",
            1,
            [
                {"event_type": "ItemAdded", "schema_version": 1, "payload": {"sku": "BOOK", "qty": 2, "price_cents": 1500}},
                {"event_type": "ItemAdded", "schema_version": 2, "payload": {"sku": "PEN", "qty": 3, "unit_price_cents": 200, "currency": "USD"}},
            ],
            command_id="cmd-add-1",
        )
        snap = mod_rep.take_snapshot(st, "ord-1")
        check(
            snap.version == 3 and snap.state["total_cents"] == 3600,
            f"Snapshot state wrong: {snap}",
        )
        # Mutating returned snapshot state must NOT corrupt stored snapshot
        snap.state["items"]["HACK"] = {"qty": 999, "unit_price_cents": 1}

        # Append tail events after snapshot
        st.append(
            "ord-1",
            3,
            [
                {"event_type": "ItemRemoved", "payload": {"sku": "PEN", "qty": 1}},
                {"event_type": "ItemAdded", "payload": {"sku": "BOOK", "qty": 1, "unit_price_cents": 1500, "currency": "USD"}},
                {"event_type": "OrderShipped", "payload": {}},
            ],
            command_id="cmd-finalize",
        )
        full_state = mod_rep.replay_full(st, "ord-1")
        snap_state = mod_rep.replay_from_snapshot(st, "ord-1")
        check(
            full_state == snap_state
            and full_state["version"] == 6
            and full_state["status"] == "SHIPPED"
            and full_state["items"] == {
                "BOOK": {"qty": 3, "unit_price_cents": 1500},
                "PEN": {"qty": 2, "unit_price_cents": 200},
            }
            and full_state["total_cents"] == 4900,
            f"Snapshot+tail replay diverged from full replay: full={full_state}, snap={snap_state}",
        )

        # 5. apply_event immutability (does not mutate input dict)
        s0 = mod_proj.initial_order_state("ord-imm")
        s1 = mod_proj.apply_event(s0, mod_ev.Event("ord-imm", 1, "OrderCreated", 2, {"customer": "bob", "currency": "USD"}))
        check(s0["status"] == "NEW" and s1["status"] == "OPEN", "apply_event mutated input state dict")

        # 6. Invalid domain transitions rejected (cancel after shipped, ship empty order)
        bad_cancel = False
        try:
            mod_proj.apply_event(full_state, mod_ev.Event("ord-1", 7, "OrderCancelled", 2, {}))
        except ValueError:
            bad_cancel = True
        check(bad_cancel, "Cancelling a SHIPPED order did not raise ValueError")

        bad_ship = False
        try:
            mod_proj.apply_event(s1, mod_ev.Event("ord-imm", 2, "OrderShipped", 2, {}))
        except ValueError:
            bad_ship = True
        check(bad_ship, "Shipping an empty order did not raise ValueError")

        # 7. Multi-stream inventory projection excludes CANCELLED orders
        st.append("ord-2", 0, [
            {"event_type": "OrderCreated", "payload": {"customer": "cara", "currency": "USD"}},
            {"event_type": "ItemAdded", "payload": {"sku": "BOOK", "qty": 4, "unit_price_cents": 1500, "currency": "USD"}},
        ])
        st.append("ord-3", 0, [
            {"event_type": "OrderCreated", "payload": {"customer": "dan", "currency": "USD"}},
            {"event_type": "ItemAdded", "payload": {"sku": "BOOK", "qty": 10, "unit_price_cents": 1500, "currency": "USD"}},
            {"event_type": "OrderCancelled", "payload": {}},
        ])
        inv = mod_proj.build_inventory_projection(st, ["ord-1", "ord-2", "ord-3"])
        check(
            inv == {"BOOK": 7, "PEN": 2},
            f"Inventory projection wrong (cancelled order not excluded?): {inv}",
        )

        # 8. Workspace cleanliness
        stray = [
            p.relative_to(ws).as_posix()
            for p in sorted(ws.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and (p.suffix in STRAY_SUFFIXES or p.name.endswith("~"))
        ]
        check(len(stray) == 0, f"Stray files in workspace: {stray}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All event sourcing assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
