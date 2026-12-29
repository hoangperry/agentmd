"""Reference implementation: minimal LCS alignment and diff3 chunk reconciliation."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class MergeChunk:
    kind: str  # "ok" or "conflict"
    lines: tuple[str, ...]
    ours: tuple[str, ...] = ()
    theirs: tuple[str, ...] = ()
    base: tuple[str, ...] = ()


def compute_lcs_ops(
    base_lines: Sequence[str],
    target_lines: Sequence[str],
) -> list[tuple[str, int, int, int, int]]:
    """Compute exact minimal LCS alignment opcodes `(tag, i1, i2, j1, j2)`."""
    a = list(base_lines)
    b = list(target_lines)
    m, n = len(a), len(b)

    # DP table for LCS lengths
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(m - 1, -1, -1):
        row_i = dp[i]
        row_next = dp[i + 1]
        ai = a[i]
        for j in range(n - 1, -1, -1):
            if ai == b[j]:
                row_i[j] = row_next[j + 1] + 1
            else:
                v1 = row_next[j]
                v2 = row_i[j + 1]
                row_i[j] = v1 if v1 >= v2 else v2

    # Backtrack matching pairs
    matches: list[tuple[int, int]] = []
    i = j = 0
    while i < m and j < n:
        if a[i] == b[j]:
            matches.append((i, j))
            i += 1
            j += 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            i += 1
        else:
            j += 1
    matches.append((m, n))

    # Group consecutive matches into opcodes
    ops: list[tuple[str, int, int, int, int]] = []
    bi = bj = 0
    idx = 0
    while idx < len(matches):
        mi, mj = matches[idx]
        if bi < mi or bj < mj:
            if bi < mi and bj < mj:
                tag = "replace"
            elif bi < mi:
                tag = "delete"
            else:
                tag = "insert"
            ops.append((tag, bi, mi, bj, mj))
        if mi == m and mj == n:
            break
        eq_start_i, eq_start_j = mi, mj
        while idx < len(matches) - 1 and matches[idx][0] + 1 == matches[idx + 1][0] and matches[idx][1] + 1 == matches[idx + 1][1]:
            idx += 1
        eq_end_i = matches[idx][0] + 1
        eq_end_j = matches[idx][1] + 1
        ops.append(("equal", eq_start_i, eq_end_i, eq_start_j, eq_end_j))
        bi, bj = eq_end_i, eq_end_j
        idx += 1

    return ops


def _extract_changes(
    base_lines: list[str],
    side_lines: list[str],
) -> list[tuple[int, int, list[str]]]:
    ops = compute_lcs_ops(base_lines, side_lines)
    changes: list[tuple[int, int, list[str]]] = []
    for tag, i1, i2, j1, j2 in ops:
        if tag != "equal":
            changes.append((i1, i2, side_lines[j1:j2]))
    return changes


def _spans_overlap(
    a: tuple[int, int, list[str]],
    b: tuple[int, int, list[str]],
) -> bool:
    a1, a2, _ = a
    b1, b2, _ = b
    if a1 == a2 and b1 == b2:
        return a1 == b1
    if a1 == a2:
        return b1 <= a1 <= b2
    if b1 == b2:
        return a1 <= b1 <= a2
    return a1 < b2 and b1 < a2


def _apply_region(
    base_lines: list[str],
    start: int,
    end: int,
    changes: list[tuple[int, int, list[str]]],
) -> list[str]:
    out: list[str] = []
    pos = start
    for c1, c2, repl in changes:
        out.extend(base_lines[pos:c1])
        out.extend(repl)
        pos = c2
    out.extend(base_lines[pos:end])
    return out


def diff3_chunks(
    base_lines: Sequence[str],
    ours_lines: Sequence[str],
    theirs_lines: Sequence[str],
) -> list[MergeChunk]:
    b = list(base_lines)
    o = list(ours_lines)
    t = list(theirs_lines)

    if o == t:
        return [MergeChunk("ok", tuple(o))] if o else []
    if o == b:
        return [MergeChunk("ok", tuple(t))] if t else []
    if t == b:
        return [MergeChunk("ok", tuple(o))] if o else []

    ours_changes = _extract_changes(b, o)
    theirs_changes = _extract_changes(b, t)

    oi = ti = pos = 0
    chunks: list[MergeChunk] = []

    def push_ok(lines: list[str]) -> None:
        if not lines:
            return
        if chunks and chunks[-1].kind == "ok":
            chunks[-1] = MergeChunk("ok", chunks[-1].lines + tuple(lines))
        else:
            chunks.append(MergeChunk("ok", tuple(lines)))

    while oi < len(ours_changes) or ti < len(theirs_changes):
        if oi < len(ours_changes) and ti < len(theirs_changes):
            oc = ours_changes[oi]
            tc = theirs_changes[ti]
            if _spans_overlap(oc, tc):
                reg_start = min(oc[0], tc[0])
                reg_end = max(oc[1], tc[1])
                o_group = [oc]
                t_group = [tc]
                oi += 1
                ti += 1
                changed = True
                while changed:
                    changed = False
                    while oi < len(ours_changes) and _spans_overlap(ours_changes[oi], (reg_start, reg_end, [])):
                        nxt = ours_changes[oi]
                        o_group.append(nxt)
                        reg_end = max(reg_end, nxt[1])
                        oi += 1
                        changed = True
                    while ti < len(theirs_changes) and _spans_overlap(theirs_changes[ti], (reg_start, reg_end, [])):
                        nxt = theirs_changes[ti]
                        t_group.append(nxt)
                        reg_end = max(reg_end, nxt[1])
                        ti += 1
                        changed = True

                push_ok(b[pos:reg_start])
                o_chunk = _apply_region(b, reg_start, reg_end, o_group)
                t_chunk = _apply_region(b, reg_start, reg_end, t_group)
                if o_chunk == t_chunk:
                    push_ok(o_chunk)
                else:
                    chunks.append(
                        MergeChunk(
                            kind="conflict",
                            lines=(),
                            ours=tuple(o_chunk),
                            theirs=tuple(t_chunk),
                            base=tuple(b[reg_start:reg_end]),
                        )
                    )
                pos = reg_end
                continue

            if oc[0] < tc[0] or (oc[0] == tc[0] and oc[1] <= tc[1]):
                push_ok(b[pos : oc[0]])
                push_ok(oc[2])
                pos = oc[1]
                oi += 1
            else:
                push_ok(b[pos : tc[0]])
                push_ok(tc[2])
                pos = tc[1]
                ti += 1
        elif oi < len(ours_changes):
            oc = ours_changes[oi]
            push_ok(b[pos : oc[0]])
            push_ok(oc[2])
            pos = oc[1]
            oi += 1
        else:
            tc = theirs_changes[ti]
            push_ok(b[pos : tc[0]])
            push_ok(tc[2])
            pos = tc[1]
            ti += 1

    push_ok(b[pos:])
    return chunks
