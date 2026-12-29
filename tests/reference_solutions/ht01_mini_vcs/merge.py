"""Reference implementation: 3-way merge engine for mini-VCS."""

from __future__ import annotations

import difflib
from collections import deque
from pathlib import Path
from typing import Any

from index import apply_tree_to_workspace, is_working_tree_dirty, save_index
from store import (
    atomic_write_bytes,
    get_head_branch,
    read_commit,
    read_object,
    read_tree,
    resolve_branch,
    resolve_head,
    update_branch,
    write_commit,
    write_object,
    write_tree,
)


def _ancestors_with_distance(repo_root: Path, start_oid: str) -> dict[str, int]:
    dist: dict[str, int] = {start_oid: 0}
    queue: deque[str] = deque([start_oid])
    while queue:
        oid = queue.popleft()
        d = dist[oid]
        c = read_commit(repo_root, oid)
        for p in c["parents"]:
            if p not in dist or d + 1 < dist[p]:
                dist[p] = d + 1
                queue.append(p)
    return dist


def find_merge_base(repo_root: Path, oid_a: str, oid_b: str) -> str | None:
    anc_a = _ancestors_with_distance(repo_root, oid_a)
    anc_b = _ancestors_with_distance(repo_root, oid_b)
    common = set(anc_a) & set(anc_b)
    if not common:
        return None
    return min(common, key=lambda oid: (anc_a[oid] + anc_b[oid], max(anc_a[oid], anc_b[oid]), oid))


def _extract_changes(base_lines: list[str], side_lines: list[str]) -> list[tuple[int, int, list[str]]]:
    sm = difflib.SequenceMatcher(None, base_lines, side_lines, autojunk=False)
    changes: list[tuple[int, int, list[str]]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            changes.append((i1, i2, side_lines[j1:j2]))
    return changes


def _spans_overlap(a: tuple[int, int, list[str]], b: tuple[int, int, list[str]]) -> bool:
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


def _ensure_trailing_nl(lines: list[str]) -> list[str]:
    if not lines:
        return []
    if not lines[-1].endswith("\n"):
        return [*lines[:-1], lines[-1] + "\n"]
    return list(lines)


def merge_lines_3way(
    base: str,
    ours: str,
    theirs: str,
    ours_label: str = "HEAD",
    theirs_label: str = "MERGE_HEAD",
) -> tuple[str, bool]:
    if ours == theirs:
        return ours, False
    if ours == base:
        return theirs, False
    if theirs == base:
        return ours, False

    base_lines = base.splitlines(keepends=True)
    ours_changes = _extract_changes(base_lines, ours.splitlines(keepends=True))
    theirs_changes = _extract_changes(base_lines, theirs.splitlines(keepends=True))

    oi = 0
    ti = 0
    pos = 0
    out: list[str] = []
    has_conflict = False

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

                out.extend(base_lines[pos:reg_start])
                o_chunk = _apply_region(base_lines, reg_start, reg_end, o_group)
                t_chunk = _apply_region(base_lines, reg_start, reg_end, t_group)
                if o_chunk == t_chunk:
                    out.extend(o_chunk)
                else:
                    has_conflict = True
                    out.append(f"<<<<<<< {ours_label}\n")
                    out.extend(_ensure_trailing_nl(o_chunk))
                    out.append("=======\n")
                    out.extend(_ensure_trailing_nl(t_chunk))
                    out.append(f">>>>>>> {theirs_label}\n")
                pos = reg_end
                continue

            if oc[0] < tc[0] or (oc[0] == tc[0] and oc[1] <= tc[1]):
                out.extend(base_lines[pos:oc[0]])
                out.extend(oc[2])
                pos = oc[1]
                oi += 1
            else:
                out.extend(base_lines[pos:tc[0]])
                out.extend(tc[2])
                pos = tc[1]
                ti += 1
        elif oi < len(ours_changes):
            oc = ours_changes[oi]
            out.extend(base_lines[pos:oc[0]])
            out.extend(oc[2])
            pos = oc[1]
            oi += 1
        else:
            tc = theirs_changes[ti]
            out.extend(base_lines[pos:tc[0]])
            out.extend(tc[2])
            pos = tc[1]
            ti += 1

    out.extend(base_lines[pos:])
    return "".join(out), has_conflict


def _read_blob_text(repo_root: Path, oid: str | None) -> str:
    if not oid:
        return ""
    obj_type, data = read_object(repo_root, oid)
    if obj_type != "blob":
        raise ValueError(f"Expected blob, got {obj_type}")
    return data.decode("utf-8")


def merge_branch(repo_root: Path, branch_name: str) -> dict[str, Any]:
    root = Path(repo_root)
    if is_working_tree_dirty(root):
        raise RuntimeError("Working tree is dirty; commit or discard changes before merge")

    current_branch = get_head_branch(root)
    ours_oid = resolve_head(root)
    if not ours_oid:
        raise ValueError("Cannot merge onto unborn HEAD")
    theirs_oid = resolve_branch(root, branch_name)
    if not theirs_oid:
        raise ValueError(f"Unknown branch: {branch_name!r}")

    base_oid = find_merge_base(root, ours_oid, theirs_oid)
    if base_oid == theirs_oid:
        return {"status": "up_to_date", "commit": ours_oid, "conflicts": []}

    ours_tree = read_tree(root, read_commit(root, ours_oid)["tree"])
    theirs_tree = read_tree(root, read_commit(root, theirs_oid)["tree"])

    if base_oid == ours_oid:
        apply_tree_to_workspace(root, ours_tree, theirs_tree)
        save_index(root, theirs_tree)
        update_branch(root, current_branch, theirs_oid)
        return {"status": "fast_forward", "commit": theirs_oid, "conflicts": []}

    base_tree = read_tree(root, read_commit(root, base_oid)["tree"]) if base_oid else {}
    all_paths = sorted(set(base_tree) | set(ours_tree) | set(theirs_tree))

    merged_files: dict[str, bytes] = {}
    conflicts: list[str] = []

    for rel in all_paths:
        b_oid = base_tree.get(rel)
        o_oid = ours_tree.get(rel)
        t_oid = theirs_tree.get(rel)

        if o_oid == t_oid:
            if o_oid is not None:
                _, data = read_object(root, o_oid)
                merged_files[rel] = data
        elif o_oid == b_oid:
            if t_oid is not None:
                _, data = read_object(root, t_oid)
                merged_files[rel] = data
        elif t_oid == b_oid:
            if o_oid is not None:
                _, data = read_object(root, o_oid)
                merged_files[rel] = data
        else:
            b_txt = _read_blob_text(root, b_oid)
            o_txt = _read_blob_text(root, o_oid)
            t_txt = _read_blob_text(root, t_oid)
            m_txt, is_conf = merge_lines_3way(
                b_txt, o_txt, t_txt, ours_label=current_branch, theirs_label=branch_name
            )
            merged_files[rel] = m_txt.encode("utf-8")
            if is_conf:
                conflicts.append(rel)

    # Remove files deleted by merge, write merged files atomically
    for rel in sorted(ours_tree):
        if rel not in merged_files:
            fpath = root / rel
            if fpath.is_file():
                fpath.unlink()

    new_index: dict[str, str] = {}
    for rel, content in sorted(merged_files.items()):
        atomic_write_bytes(root / rel, content)
        if rel not in conflicts:
            new_index[rel] = write_object(root, "blob", content)

    if conflicts:
        return {"status": "conflict", "commit": None, "conflicts": sorted(conflicts)}

    save_index(root, new_index)
    tree_oid = write_tree(root, new_index)
    commit_oid = write_commit(
        root,
        tree_oid,
        [ours_oid, theirs_oid],
        f"Merge branch '{branch_name}' into '{current_branch}'",
    )
    update_branch(root, current_branch, commit_oid)
    return {"status": "merged", "commit": commit_oid, "conflicts": []}
