"""Locked external verifier for hh12_btree_index."""

from __future__ import annotations

import ast
import json
import random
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
    for fname in ("node.py", "btree.py", "scan.py"):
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
        import btree as mod_bt  # type: ignore
        import node as mod_node  # type: ignore
        import scan as mod_scan  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Invalid order rejected
        bad_order = False
        try:
            mod_bt.BTreeIndex(order=2)
        except ValueError:
            bad_order = True
        check(bad_order, "order=2 did not raise ValueError")

        # 2. Sequential ascending inserts (order=4, 60 keys) + leaf chain & invariants
        t = mod_bt.BTreeIndex(order=4)
        for i in range(60):
            t.put(i, f"val-{i}")
        inv1 = t.validate_invariants()
        check(
            len(t) == 60 and t.height() >= 3 and inv1 == [],
            f"Ascending insert invariants failed: len={len(t)}, h={t.height()}, inv={inv1}",
        )
        check(
            mod_scan.iter_all(t) == [(i, f"val-{i}") for i in range(60)],
            "Leaf-link iter_all lost keys after ascending splits",
        )

        # 3. Descending inserts (tests splitting leftmost leaf repeatedly -> next_leaf chain!)
        t_desc = mod_bt.BTreeIndex(order=3)
        for i in range(49, -1, -1):
            t_desc.put(i, i * 10)
        inv_desc = t_desc.validate_invariants()
        check(
            len(t_desc) == 50
            and inv_desc == []
            and mod_scan.iter_all(t_desc) == [(i, i * 10) for i in range(50)],
            f"Descending inserts (order=3) corrupted leaf links or invariants: {inv_desc}",
        )

        # 4. In-place updates preserve length & invariants
        for i in range(0, 60, 3):
            t.put(i, f"updated-{i}")
        check(
            len(t) == 60 and t.get(9) == "updated-9" and t.get(10) == "val-10" and t.validate_invariants() == [],
            "In-place update corrupted tree length or invariants",
        )

        # 5. Range scan inclusive/exclusive/open/empty bounds
        r_inc = mod_scan.range_scan(t, 10, 13, include_low=True, include_high=True)
        r_exc = mod_scan.range_scan(t, 10, 13, include_low=False, include_high=False)
        r_lo = mod_scan.range_scan(t, 58, None, include_low=True)
        r_hi = mod_scan.range_scan(t, None, 2, include_high=False)
        r_inv = mod_scan.range_scan(t, 20, 10)
        r_eq_ex = mod_scan.range_scan(t, 10, 10, include_low=True, include_high=False)
        check(
            [k for k, _ in r_inc] == [10, 11, 12, 13]
            and [k for k, _ in r_exc] == [11, 12]
            and [k for k, _ in r_lo] == [58, 59]
            and [k for k, _ in r_hi] == [0, 1]
            and r_inv == []
            and r_eq_ex == [],
            f"range_scan bounds failed: inc={r_inc}, exc={r_exc}, lo={r_lo}, hi={r_hi}, inv={r_inv}, eq_ex={r_eq_ex}",
        )

        # 6. Deleting missing key returns False without changing state
        check(t.delete(999) is False and len(t) == 60, "Deleting absent key behaved incorrectly")

        # 7. Delete half the keys in shuffled order -> triggers leaf borrows, merges & internal merges
        rng = random.Random(2026)
        keys_all = list(range(60))
        rng.shuffle(keys_all)
        expected = {i: (f"updated-{i}" if i % 3 == 0 else f"val-{i}") for i in range(60)}
        del_ok = True
        for k in keys_all[:35]:
            if not t.delete(k):
                del_ok = False
                break
            del expected[k]
            if t.validate_invariants():
                del_ok = False
                break
        check(
            del_ok and len(t) == 25 and mod_scan.iter_all(t) == sorted(expected.items()),
            f"Shuffled delete rebalancing broke invariants or leaf chain: inv={t.validate_invariants()}",
        )

        # 8. Delete ALL remaining keys -> height shrinks back to 1 and tree is empty & valid
        for k in keys_all[35:]:
            t.delete(k)
        check(
            len(t) == 0 and t.height() == 1 and mod_scan.iter_all(t) == [] and t.validate_invariants() == [],
            f"Full drain failed to shrink root cleanly: len={len(t)}, h={t.height()}, inv={t.validate_invariants()}",
        )

        # 9. Re-insert after full drain works cleanly
        for i in range(25):
            t.put(f"k{i:02d}", i)
        check(
            len(t) == 25 and t.get("k12") == 12 and ("k12" in t) and ("k99" not in t) and t.validate_invariants() == [],
            "Re-insert after full drain failed",
        )

        # 10. Stress randomized differential test against Python dict on order=3 and order=5
        for order in (3, 5):
            bt = mod_bt.BTreeIndex(order=order)
            ref: dict[int, int] = {}
            r_stress = random.Random(100 + order)
            ok_stress = True
            for step in range(250):
                k = r_stress.randint(0, 75)
                op = r_stress.random()
                if op < 0.62:
                    bt.put(k, step)
                    ref[k] = step
                else:
                    got = bt.delete(k)
                    exp = k in ref
                    if exp:
                        del ref[k]
                    if got != exp:
                        ok_stress = False
                        break
                if step % 25 == 0 and bt.validate_invariants():
                    ok_stress = False
                    break
            check(
                ok_stress
                and len(bt) == len(ref)
                and mod_scan.iter_all(bt) == sorted(ref.items())
                and bt.validate_invariants() == [],
                f"Differential stress test failed for order={order}: inv={bt.validate_invariants()}",
            )

        # 11. validate_tree_invariants MUST actually catch a deliberately broken leaf link
        broken_tree = mod_bt.BTreeIndex(order=4)
        for i in range(12):
            broken_tree.put(i, i)
        leftmost = broken_tree.root
        while not leftmost.is_leaf:
            leftmost = leftmost.children[0]
        leftmost.next_leaf = None  # Deliberately sever leaf link!
        caught_broken = mod_node.validate_tree_invariants(broken_tree.root, broken_tree.order)
        check(len(caught_broken) >= 1, "validate_tree_invariants failed to detect severed next_leaf chain")

        # 12. validate_tree_invariants detects unsorted keys
        bad_node = mod_node.BTreeNode(is_leaf=True)
        bad_node.keys = [5, 2]
        bad_node.values = ["a", "b"]
        check(
            len(mod_node.validate_tree_invariants(bad_node, 4)) >= 1,
            "validate_tree_invariants failed to detect unsorted keys",
        )

        # 13. Workspace cleanliness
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
    return _emit(True, ok, total, "", "All B+Tree index assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
