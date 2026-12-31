"""Deterministic, fence-aware, zero-LLM-token auto-fixer (`agentmd fix`) for instruction files."""

from __future__ import annotations

import difflib
import json
import os
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from rsilab import __version__
from rsilab.linter import (
    LINT_RULES,
    TURN_BUDGET_MIN_CHARS,
    _BOILERPLATE_PATTERNS,
    _CHECKLIST_PHRASES,
    _FENCE_OPEN_RE,
    _INLINE_CODE_RE,
    _LIST_ITEM_RE,
    _TURN_BUDGET_RE,
    _check_amd004_stale_paths,
    _check_amd005_broken_commands,
    _looks_like_relative_repo_path,
    _path_exists_safely,
    _validate_candidate_file,
    discover_instruction_files,
    lint_single_content,
    strip_fenced_code_blocks_preserve_lines,
)
from rsilab.repo_tasks import (
    _assert_no_symlink_ancestors,
    _assert_within_root,
    _safe_mkdir_parents,
    _validate_symlink_within_root,
    validate_relative_path,
)

FIX_SCHEMA_VERSION = "1.0"

ALL_KNOWN_RULES: frozenset[str] = frozenset(r.rule_id for r in LINT_RULES)
FIXABLE_RULES: frozenset[str] = frozenset(
    {"AMD002", "AMD003", "AMD004", "AMD005", "AMD006", "AMD007"}
)

DEFAULT_TURN_BUDGET_SECTION = (
    "## Turn Budget\n"
    "- Aim for 4-6 turns: read targeted files/lines in parallel before editing.\n"
    "- Plan the full change set and apply batched edits cleanly.\n"
    "- Run targeted verification once; stop immediately when green.\n"
    "- If blocked after 2 failed attempts, stop and report the exact blocker.\n"
)

_HEADING_RE = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]+(.+?)\s*$")
_TABLE_SEP_RE = re.compile(r"^\|?(?:[ \t]*:?-{3,}:?[ \t]*\|?)+\s*$")
_HRULE_RE = re.compile(r"^(?:[-*_][ \t]*){3,}$")
_HTML_TAG_RE = re.compile(r"^</?[A-Za-z][A-Za-z0-9-]*(?:\s+[^>]*)?/?>\s*$")
_PRIMARY_PRIORITY: tuple[str, ...] = (
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".cursorrules",
    ".github/copilot-instructions.md",
)
_DARWIN_OS_ROOT_ALIASES: dict[str, str] = {
    "/tmp": "private/tmp",
    "/var": "private/var",
    "/etc": "private/etc",
}


# ---------------------------------------------------------------------------
# Path Safety & Atomic File Writes
# ---------------------------------------------------------------------------


def _is_allowed_darwin_root_alias(cur: Path) -> bool:
    """Allow ONLY Darwin OS root symlinks (/tmp, /var, /etc -> private/*) with exact target check."""
    if sys.platform != "darwin":
        return False
    expected = _DARWIN_OS_ROOT_ALIASES.get(str(cur))
    if expected is None or not cur.is_symlink():
        return False
    try:
        actual_link = os.readlink(cur).lstrip("/")
        return actual_link == expected and cur.resolve(strict=True) == (Path("/") / expected)
    except OSError:
        return False


def _normalize_repo_alias_path(root_resolved: Path, raw_abs: Path) -> PurePosixPath | None:
    """Detect whether an absolute path enters root_resolved (e.g. via Darwin /tmp -> /private/tmp).

    Walks prefix segments from filesystem root, permitting ONLY verified Darwin OS root aliases,
    and returns the remaining relative path inside root_resolved if matched (else None).
    """
    if not raw_abs.is_absolute():
        return None
    parts = raw_abs.parts
    if not parts or any(p == ".." for p in parts[1:]):
        return None
    cur = Path(parts[0])
    if cur == root_resolved:
        return None
    for idx in range(1, len(parts)):
        cur = cur / parts[idx]
        if cur.is_symlink():
            if _is_allowed_darwin_root_alias(cur):
                cur = cur.resolve(strict=True)
            else:
                return None
        if cur == root_resolved:
            rem = parts[idx + 1 :]
            if not rem:
                return None
            return PurePosixPath(*rem)
    return None


def validate_repo_root(repo_path: Path) -> Path:
    """Strictly validate repo_path (rejecting broken/cyclic symlinks and non-dirs)."""
    try:
        resolved = repo_path.resolve(strict=True)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Repository path does not exist: {repo_path}") from exc
    except (RuntimeError, OSError) as exc:
        raise ValueError(f"Unresolvable or cyclic symlink for repository path: {exc}") from exc
    if not resolved.is_dir():
        raise FileNotFoundError(f"Repository path is not a directory: {resolved}")
    return resolved


def _resolve_primary_instruction_pair(
    repo_root: Path,
    explicit_file: str | Path | None = None,
) -> tuple[Path, Path]:
    """Return (resolved_abs_path, lexical_candidate_path) inside repo_root.

    Preserves the un-resolved lexical candidate path so `--write` consistently rejects
    intra-repo symlink targets whether auto-discovered or passed via `--file`.
    """
    root_resolved = validate_repo_root(repo_root)
    if explicit_file is not None:
        raw_path = Path(explicit_file)
        cand = raw_path if raw_path.is_absolute() else (root_resolved / raw_path)
        resolved = _validate_candidate_file(
            root_resolved,
            cand,
            label=f"target file {str(explicit_file)!r}",
        )
        return resolved, cand

    # Validate instruction directories and discover files (rejects escaping/cyclic symlinks).
    discovered = discover_instruction_files(root_resolved)
    if not discovered:
        raise FileNotFoundError(
            "No instruction files discovered in repository "
            "(expected AGENTS.md, CLAUDE.md, GEMINI.md, .cursorrules, "
            ".cursor/rules/*.mdc, or .github/copilot-instructions.md)."
        )

    # Check root-level canonical priority candidates WITHOUT dereferencing leaf symlinks first.
    for pref in _PRIMARY_PRIORITY:
        cand = root_resolved / Path(*PurePosixPath(pref).parts)
        if cand.is_symlink() or cand.exists():
            resolved = _validate_candidate_file(
                root_resolved,
                cand,
                label=f"instruction file {pref!r}",
            )
            return resolved, cand

    # Next prefer .cursor/rules/*.mdc without dereferencing leaf symlinks.
    rules_dir = root_resolved / ".cursor" / "rules"
    if rules_dir.is_dir() and not rules_dir.is_symlink():
        for cand in sorted(rules_dir.iterdir(), key=lambda p: p.name):
            if cand.name.endswith(".mdc") and (cand.is_symlink() or cand.is_file()):
                resolved = _validate_candidate_file(
                    root_resolved,
                    cand,
                    label=f"instruction file {cand.relative_to(root_resolved).as_posix()!r}",
                )
                return resolved, cand

    # Fallback for nested instruction files: locate un-resolved lexical candidate matching first discovered.
    first_resolved = discovered[0]
    for dirpath, dirnames, filenames in os.walk(root_resolved, topdown=True, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not (Path(dirpath) / d).is_symlink())
        for fname in sorted(filenames):
            cand = Path(dirpath) / fname
            if cand.is_symlink() or cand.is_file():
                try:
                    if cand.resolve(strict=True) == first_resolved:
                        return first_resolved, cand
                except OSError:
                    continue
    return first_resolved, first_resolved


def resolve_primary_instruction_file(
    repo_root: Path,
    explicit_file: str | Path | None = None,
) -> Path:
    """Resolve an explicit instruction file safely inside repo_root, or auto-detect primary file."""
    resolved, _ = _resolve_primary_instruction_pair(repo_root, explicit_file=explicit_file)
    return resolved


def validate_write_target_within_root(
    repo_root: Path,
    target_path: Path,
    *,
    label: str,
) -> Path:
    """Verify target_path lies strictly within repo_root and refuses symlink targets/ancestors."""
    root_resolved = validate_repo_root(repo_root)
    rel_pure: PurePosixPath | None = None
    for base in (root_resolved, repo_root):
        try:
            rel_lex = target_path.relative_to(base)
            rel_pure = validate_relative_path(rel_lex.as_posix(), label=label)
            break
        except ValueError:
            continue
    if rel_pure is None and target_path.is_absolute():
        alias_rel = _normalize_repo_alias_path(root_resolved, target_path)
        if alias_rel is not None:
            rel_pure = validate_relative_path(alias_rel.as_posix(), label=label)
    if rel_pure is None:
        raise ValueError(
            f"Path escape violation for {label}: resolves outside repository root"
        )

    _assert_no_symlink_ancestors(root_resolved, rel_pure, label=label, include_leaf=False)
    leaf = root_resolved / Path(*rel_pure.parts)
    if leaf.is_symlink():
        _validate_symlink_within_root(root_resolved, leaf, label=label)
        raise ValueError(f"Refusing to write through symlink for {label}: {rel_pure.as_posix()!r}")
    if leaf.exists() and leaf.is_dir():
        raise ValueError(f"Refusing to overwrite directory for {label}: {rel_pure.as_posix()!r}")
    _assert_within_root(root_resolved, leaf, label=label)
    return leaf


def _validate_in_repo_out(root_resolved: Path, rel_str: str) -> tuple[Path, bool]:
    rel_pure = validate_relative_path(rel_str, label="--out")
    _assert_no_symlink_ancestors(root_resolved, rel_pure, label="--out", include_leaf=False)
    dest = root_resolved / Path(*rel_pure.parts)
    if dest.is_symlink():
        _validate_symlink_within_root(root_resolved, dest, label="--out")
        raise ValueError(f"Refusing to write through symlink for --out: {rel_pure.as_posix()!r}")
    if dest.exists() and dest.is_dir():
        raise ValueError(f"Refusing to overwrite directory for --out: {rel_pure.as_posix()!r}")
    _assert_within_root(root_resolved, dest, label="--out")
    return dest, True


def validate_out_destination(
    repo_root: Path,
    out_path: str | Path,
) -> tuple[Path, bool]:
    """Validate --out destination safely (relative -> contained in repo; absolute -> symlink-safe).

    Rejects symlinked parent/grandparent directories on both repo-alias and external absolute paths
    (permitting only exact Darwin OS root aliases /tmp, /var, /etc -> private/*), plus symlink leaves.
    Returns (validated_path, is_inside_repo).
    """
    root_resolved = validate_repo_root(repo_root)
    raw_str = str(out_path)
    if "\x00" in raw_str:
        raise ValueError("Invalid --out: NUL byte disallowed")
    raw = Path(out_path)

    if not raw.is_absolute():
        return _validate_in_repo_out(root_resolved, raw.as_posix())

    # Reject '..' anywhere in absolute --out paths.
    parts = raw.parts
    if len(parts) < 2 or any(p == ".." for p in parts[1:]):
        raise ValueError(f"Invalid --out path: {raw_str!r}")

    # Direct lexical match against root_resolved or caller's repo_root.
    for base in (root_resolved, repo_root):
        try:
            rel_lex = raw.relative_to(base)
        except ValueError:
            continue
        return _validate_in_repo_out(root_resolved, rel_lex.as_posix())

    # Walk every ancestor segment from filesystem root down to the leaf:
    # - Allow ONLY verified Darwin OS root aliases (/tmp, /var, /etc -> private/*).
    # - If any prefix enters root_resolved (e.g. /tmp/.../repo vs /private/tmp/.../repo),
    #   immediately hand off remaining segments to strict in-repo validation.
    # - Reject ANY other symlinked parent or grandparent directory!
    cur = Path(parts[0])
    for idx in range(1, len(parts) - 1):
        part = parts[idx]
        if part in {"", ".", ".."}:
            raise ValueError(f"Invalid --out path component: {part!r}")
        cur = cur / part
        if cur.is_symlink():
            if _is_allowed_darwin_root_alias(cur):
                cur = cur.resolve(strict=True)
            else:
                try:
                    cur.resolve(strict=True)
                except FileNotFoundError:
                    pass
                except (RuntimeError, OSError) as exc:
                    raise ValueError(f"Unresolvable or cyclic symlink in --out parent: {exc}") from exc
                raise ValueError(f"Symlink directory traversal disallowed for --out: {cur}")
        elif cur.exists() and not cur.is_dir():
            raise ValueError(f"--out parent path is not a directory: {cur}")

        if cur == root_resolved:
            remaining = PurePosixPath(*parts[idx + 1 :]).as_posix()
            return _validate_in_repo_out(root_resolved, remaining)

    leaf_name = parts[-1]
    if leaf_name in {"", ".", ".."}:
        raise ValueError(f"Invalid --out filename: {leaf_name!r}")
    dest = cur / leaf_name
    if dest.is_symlink():
        try:
            dest.resolve(strict=True)
        except FileNotFoundError:
            pass
        except (RuntimeError, OSError) as exc:
            raise ValueError(f"Unresolvable or cyclic symlink for --out: {exc}") from exc
        raise ValueError(f"Refusing to write through symlink for --out: {dest}")
    if dest.exists() and dest.is_dir():
        raise ValueError(f"Refusing to overwrite directory for --out: {dest}")
    return dest, False


def atomic_write_text(dest: Path, content: str, *, preserve_mode: bool = True) -> None:
    """Atomically write UTF-8 text via tempfile in same directory + os.replace; never follow symlinks."""
    if dest.is_symlink():
        raise ValueError(f"Refusing atomic write through symlink target: {dest}")
    if dest.exists() and dest.is_dir():
        raise ValueError(f"Refusing atomic write over directory: {dest}")

    existing_mode: int | None = None
    if preserve_mode and dest.exists():
        existing_mode = dest.stat().st_mode & 0o777

    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".agentmd_tmp_", suffix=".tmp", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if existing_mode is not None:
            os.chmod(tmp_path, existing_mode)
        # Re-verify leaf is not a symlink immediately prior to replace.
        if dest.is_symlink():
            raise ValueError(f"Refusing atomic write through symlink target: {dest}")
        os.replace(tmp_path, dest)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Deterministic Fence-Aware Fixing Engine
# ---------------------------------------------------------------------------


def parse_rules_filter(rules: str | Sequence[str] | None) -> set[str]:
    """Parse --rules CSV or sequence into a validated set of rule IDs."""
    if rules is None:
        return set(FIXABLE_RULES)
    if isinstance(rules, str):
        raw_items = [part.strip().upper() for part in rules.split(",") if part.strip()]
    else:
        raw_items = [str(part).strip().upper() for part in rules if str(part).strip()]
    if not raw_items:
        return set(FIXABLE_RULES)
    unknown = [r for r in raw_items if r not in ALL_KNOWN_RULES]
    if unknown:
        raise ValueError(
            f"Unknown lint rule ID(s): {', '.join(unknown)}; expected subset of {', '.join(sorted(ALL_KNOWN_RULES))}"
        )
    return set(raw_items)


def _strip_inline_code(line: str) -> str:
    """Replace inline code spans (`...`) with spaces so literal code references are preserved."""
    return _INLINE_CODE_RE.sub(" ", line)


def _heading_level(line_no_nl: str) -> int:
    m = _HEADING_RE.match(line_no_nl)
    return len(m.group(1)) if m else 0


def _is_structural_non_dedup(stripped: str) -> bool:
    """Return True for structural Markdown syntax lines that legitimately repeat across a doc."""
    if not stripped:
        return True
    if stripped.startswith("<!-- agentmd:sync:"):
        return True
    if _TABLE_SEP_RE.match(stripped) and "-" in stripped:
        return True
    if _HRULE_RE.match(stripped):
        return True
    if _HTML_TAG_RE.match(stripped):
        return True
    return False


def _collect_list_continuations(
    lines: list[str],
    in_fence_mask: list[bool],
    start_idx: int,
) -> list[int]:
    """Collect indented continuation lines directly attached to a list item at start_idx."""
    if not _LIST_ITEM_RE.match(lines[start_idx]):
        return []
    extra: list[int] = []
    j = start_idx + 1
    while j < len(lines):
        if in_fence_mask[j]:
            break
        ln = lines[j]
        if ln.strip() == "":
            break
        if _LIST_ITEM_RE.match(ln) or _heading_level(ln.rstrip("\r\n")) > 0:
            break
        if ln.startswith(("  ", "\t")):
            extra.append(j)
            j += 1
            continue
        break
    return extra


def _line_has_only_missing_paths(
    raw_line: str,
    repo_root: Path,
    file_parent: Path,
) -> bool:
    """Return True if all path-like inline code tokens on raw_line are missing from repo."""
    path_tokens: list[str] = []
    for match in _INLINE_CODE_RE.finditer(raw_line):
        cand_rel = _looks_like_relative_repo_path(match.group(1), repo_root)
        if cand_rel:
            path_tokens.append(cand_rel)
    if not path_tokens:
        return False
    for cand_rel in path_tokens:
        exists_repo = _path_exists_safely(repo_root, cand_rel)
        exists_rel = file_parent != repo_root and _path_exists_safely(file_parent, cand_rel)
        if exists_repo or exists_rel:
            return False
    return True


def _collapse_blank_lines_outside_fences(
    kept_lines: list[str],
    *,
    allow_collapse: bool,
) -> tuple[str, int]:
    """Collapse >= 2 consecutive blank lines (>= 3 newlines) outside fenced code blocks."""
    if not kept_lines:
        return "", 0
    if not allow_collapse:
        return "".join(kept_lines), 0

    out: list[str] = []
    collapsed_count = 0
    in_fence = False
    fence_char = ""
    fence_len = 0
    blank_run = 0

    for line in kept_lines:
        stripped_nl = line.rstrip("\r\n")
        if not in_fence:
            m_open = _FENCE_OPEN_RE.match(stripped_nl)
            if m_open:
                marker = m_open.group(1)
                rest = stripped_nl[m_open.end() :]
                if not (marker[0] == "`" and "`" in rest):
                    in_fence = True
                    fence_char = marker[0]
                    fence_len = len(marker)
                    blank_run = 0
                    out.append(line)
                    continue
            if stripped_nl.strip() == "":
                # Drop leading blank lines at top of document if previous content was removed.
                if not out:
                    collapsed_count += 1
                    continue
                blank_run += 1
                if blank_run >= 2:
                    collapsed_count += 1
                    continue
                out.append(line)
            else:
                blank_run = 0
                out.append(line)
        else:
            out.append(line)
            close_pat = re.compile(rf"^[ \t]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$")
            if close_pat.match(stripped_nl):
                in_fence = False
                fence_char = ""
                fence_len = 0
                blank_run = 0

    # Trim trailing blank lines outside fences to keep clean EOF (at most 1 trailing newline).
    while out and out[-1].strip() == "" and not in_fence:
        out.pop()
        collapsed_count += 1

    result = "".join(out)
    if (
        result
        and not result.endswith("\n")
        and collapsed_count > 0
        and any(ln.endswith("\n") for ln in kept_lines)
    ):
        result += "\n"
    return result, collapsed_count


def _remove_orphaned_headings(
    lines: list[str],
    in_fence_mask: list[bool],
    removed_indices: set[int],
    applied_fixes: list[dict[str, Any]],
    *,
    dedup_removed_headings: set[int] | None = None,
) -> None:
    """Remove headings that became empty specifically because lines beneath them were removed."""
    if not removed_indices:
        return

    skip_heading_boundaries = dedup_removed_headings or set()
    n = len(lines)
    # Identify all non-fence heading positions and levels.
    headings: list[tuple[int, int]] = []
    for idx in range(n):
        if in_fence_mask[idx]:
            continue
        lvl = _heading_level(lines[idx].rstrip("\r\n"))
        if lvl > 0:
            headings.append((idx, lvl))

    if not headings:
        return

    # Repeat bottom-up until no more headings become orphaned (handles nested subheadings).
    changed = True
    while changed:
        changed = False
        for pos in range(len(headings) - 1, -1, -1):
            h_idx, h_lvl = headings[pos]
            if h_idx in removed_indices:
                continue
            # Span runs until next non-fence heading with level <= h_lvl or EOF.
            # Skip ONLY duplicate headings removed by AMD006 so surviving bullets from
            # the merged duplicate section keep their heading, while pre-existing empty
            # headings never absorb later orphaned sections.
            span_end = n
            for nxt_idx, nxt_lvl in headings[pos + 1 :]:
                if nxt_idx in skip_heading_boundaries:
                    continue
                if nxt_lvl <= h_lvl:
                    span_end = nxt_idx
                    break
            had_removal_in_span = any(k in removed_indices for k in range(h_idx + 1, span_end))
            if not had_removal_in_span:
                continue
            has_remaining_body = any(
                (k not in removed_indices) and (lines[k].strip() != "" or in_fence_mask[k])
                for k in range(h_idx + 1, span_end)
            )
            if not has_remaining_body:
                removed_indices.add(h_idx)
                heading_text = lines[h_idx].strip()
                applied_fixes.append(
                    {
                        "rule_id": "AMD002",
                        "action": "remove_orphaned_heading",
                        "line": h_idx + 1,
                        "detail": f"Removed orphaned empty heading: {heading_text[:80]}",
                    }
                )
                changed = True


def fix_markdown_text(
    raw_text: str,
    *,
    repo_path: Path | None = None,
    rel_path: str = "AGENTS.md",
    rules: str | Sequence[str] | None = None,
    add_turn_budget: bool = True,
    drop_stale_lines: bool = False,
) -> tuple[str, list[dict[str, Any]]]:
    """Deterministically auto-fix instruction Markdown while preserving code fences & inline code."""
    active_rules = parse_rules_filter(rules) & FIXABLE_RULES
    if not add_turn_budget:
        active_rules.discard("AMD007")

    if not raw_text:
        return raw_text, []

    lines = raw_text.splitlines(keepends=True)
    masked_text, in_fence_mask = strip_fenced_code_blocks_preserve_lines(raw_text)
    masked_lines = masked_text.splitlines()

    # Pre-compute stale path / broken command lines only when explicit opt-in is enabled.
    amd004_by_line: dict[int, list[str]] = {}
    amd005_by_line: dict[int, list[str]] = {}
    repo_root_resolved: Path | None = None
    virtual_file_parent: Path | None = None
    if drop_stale_lines and repo_path is not None:
        repo_root_resolved = validate_repo_root(repo_path)
        rel_pure = validate_relative_path(rel_path, label="rel_path")
        virtual_file = repo_root_resolved / Path(*rel_pure.parts)
        virtual_file_parent = virtual_file.parent
        if "AMD004" in active_rules:
            for f in _check_amd004_stale_paths(rel_pure.as_posix(), virtual_file, repo_root_resolved, masked_lines):
                amd004_by_line.setdefault(f.line, []).append(str(f.details.get("referenced_path", "")))
        if "AMD005" in active_rules:
            for f in _check_amd005_broken_commands(rel_pure.as_posix(), virtual_file, repo_root_resolved, masked_lines):
                amd005_by_line.setdefault(f.line, []).append(str(f.details.get("command", "")))

    removed_indices: set[int] = set()
    dedup_removed_headings: set[int] = set()
    applied_fixes: list[dict[str, Any]] = []
    seen_dedup_keys: set[str] = set()

    for idx, line in enumerate(lines):
        if idx in removed_indices:
            continue
        if in_fence_mask[idx]:
            continue
        stripped_nl = line.rstrip("\r\n")
        stripped = stripped_nl.strip()
        if not stripped:
            continue

        is_heading = _heading_level(stripped_nl) > 0
        prose_only = _strip_inline_code(stripped)

        # AMD002: checklist-tax phrases (outside fences & inline code; preserve prose headings)
        if "AMD002" in active_rules and not is_heading:
            matched_label = None
            for label, pat in _CHECKLIST_PHRASES:
                if pat.search(prose_only):
                    matched_label = label
                    break
            if matched_label is not None:
                removed_indices.add(idx)
                for cont in _collect_list_continuations(lines, in_fence_mask, idx):
                    removed_indices.add(cont)
                applied_fixes.append(
                    {
                        "rule_id": "AMD002",
                        "action": "remove_checklist_line",
                        "line": idx + 1,
                        "detail": f"Removed checklist-tax directive ({matched_label})",
                    }
                )
                continue

        # AMD003: generic LLM boilerplate (outside fences & inline code; preserve prose headings)
        if "AMD003" in active_rules and not is_heading:
            matched_label = None
            for label, pat in _BOILERPLATE_PATTERNS:
                if pat.search(prose_only):
                    matched_label = label
                    break
            if matched_label is not None:
                removed_indices.add(idx)
                for cont in _collect_list_continuations(lines, in_fence_mask, idx):
                    removed_indices.add(cont)
                applied_fixes.append(
                    {
                        "rule_id": "AMD003",
                        "action": "remove_boilerplate_line",
                        "line": idx + 1,
                        "detail": f"Removed generic boilerplate ({matched_label})",
                    }
                )
                continue

        # AMD004 (explicit opt-in --drop-stale-lines): standalone bullet whose sole subject is missing path
        if (
            drop_stale_lines
            and "AMD004" in active_rules
            and not is_heading
            and (idx + 1) in amd004_by_line
            and _LIST_ITEM_RE.match(stripped_nl)
            and repo_root_resolved is not None
            and virtual_file_parent is not None
            and _line_has_only_missing_paths(stripped_nl, repo_root_resolved, virtual_file_parent)
        ):
            removed_indices.add(idx)
            for cont in _collect_list_continuations(lines, in_fence_mask, idx):
                removed_indices.add(cont)
            paths_str = ", ".join(amd004_by_line[idx + 1])
            applied_fixes.append(
                {
                    "rule_id": "AMD004",
                    "action": "drop_stale_path_bullet",
                    "line": idx + 1,
                    "detail": f"Dropped standalone bullet referencing missing path(s): {paths_str}",
                }
            )
            continue

        # AMD005 (explicit opt-in --drop-stale-lines): standalone bullet referencing broken command
        if (
            drop_stale_lines
            and "AMD005" in active_rules
            and not is_heading
            and (idx + 1) in amd005_by_line
            and _LIST_ITEM_RE.match(stripped_nl)
        ):
            removed_indices.add(idx)
            for cont in _collect_list_continuations(lines, in_fence_mask, idx):
                removed_indices.add(cont)
            cmds_str = ", ".join(amd005_by_line[idx + 1])
            applied_fixes.append(
                {
                    "rule_id": "AMD005",
                    "action": "drop_broken_command_bullet",
                    "line": idx + 1,
                    "detail": f"Dropped standalone bullet referencing missing command(s): {cmds_str}",
                }
            )
            continue

        # AMD006: exact duplicate non-empty lines/bullets/headings (case-insensitive normalized whitespace)
        if "AMD006" in active_rules and not _is_structural_non_dedup(stripped):
            norm_key = " ".join(stripped.split()).casefold()
            if norm_key in seen_dedup_keys:
                removed_indices.add(idx)
                if is_heading:
                    dedup_removed_headings.add(idx)
                applied_fixes.append(
                    {
                        "rule_id": "AMD006",
                        "action": "deduplicate_line",
                        "line": idx + 1,
                        "detail": f"Removed duplicate line: {stripped[:80]}",
                    }
                )
                continue
            seen_dedup_keys.add(norm_key)

    # Pass 2: remove headings that became orphaned due to removals above.
    _remove_orphaned_headings(
        lines,
        in_fence_mask,
        removed_indices,
        applied_fixes,
        dedup_removed_headings=dedup_removed_headings,
    )

    # Re-attribute orphaned heading removal rule_id cleanly if only AMD003/AMD004/AMD005/AMD006 triggered removals.
    removal_rules = {
        f["rule_id"] for f in applied_fixes if f["action"] != "remove_orphaned_heading"
    }
    if len(removal_rules) == 1:
        sole_rule = next(iter(removal_rules))
        for fix_rec in applied_fixes:
            if fix_rec["action"] == "remove_orphaned_heading":
                fix_rec["rule_id"] = sole_rule

    # Pass 3: collapse excessive blank lines (>= 3 consecutive newlines -> 2) outside code fences.
    kept_lines = [ln for idx, ln in enumerate(lines) if idx not in removed_indices]
    allow_collapse = ("AMD003" in active_rules) or bool(removed_indices)
    candidate_text, collapsed_blanks = _collapse_blank_lines_outside_fences(
        kept_lines,
        allow_collapse=allow_collapse,
    )
    if collapsed_blanks > 0 and "AMD003" in active_rules and candidate_text != "".join(kept_lines):
        applied_fixes.append(
            {
                "rule_id": "AMD003",
                "action": "collapse_blank_lines",
                "line": 1,
                "detail": f"Collapsed {collapsed_blanks} excessive blank line(s) outside code fences",
            }
        )

    # Pass 4: AMD007 missing turn-budget guardrail (append compact <= 420-char section if needed).
    if "AMD007" in active_rules and add_turn_budget:
        masked_after, _ = strip_fenced_code_blocks_preserve_lines(candidate_text)
        if len(candidate_text) >= TURN_BUDGET_MIN_CHARS and not _TURN_BUDGET_RE.search(masked_after):
            trimmed = candidate_text.rstrip("\r\n")
            insert_line = trimmed.count("\n") + 3 if trimmed else 1
            if trimmed:
                candidate_text = trimmed + "\n\n" + DEFAULT_TURN_BUDGET_SECTION
            else:
                candidate_text = DEFAULT_TURN_BUDGET_SECTION
            applied_fixes.append(
                {
                    "rule_id": "AMD007",
                    "action": "append_turn_budget",
                    "line": insert_line,
                    "detail": f"Appended concise ## Turn Budget guardrail ({len(DEFAULT_TURN_BUDGET_SECTION)} chars)",
                }
            )

    return candidate_text, applied_fixes


# ---------------------------------------------------------------------------
# End-to-End File Fixer & Formatters
# ---------------------------------------------------------------------------


def _summarize_lint_snapshot(lint_report: dict[str, Any]) -> dict[str, Any]:
    s = lint_report["summary"]
    findings = lint_report.get("findings") or []
    by_rule = Counter(str(f["rule_id"]) for f in findings)
    return {
        "lint_score": int(s["score"]),
        "grade": str(s["grade"]),
        "checklist_tax_risk": str(s["estimated_tax_risk"]),
        "chars": int(s["total_chars"]),
        "approx_tokens": int(s["est_tokens"]),
        "finding_count": int(s["counts"]["total"]),
        "findings_by_rule": dict(sorted(by_rule.items())),
    }


def fix_instruction_file(
    repo_path: Path,
    *,
    file_path: str | Path | None = None,
    mode: str = "dry-run",
    out_path: str | Path | None = None,
    rules: str | Sequence[str] | None = None,
    add_turn_budget: bool = True,
    drop_stale_lines: bool = False,
) -> dict[str, Any]:
    """Run deterministic auto-fix on a repo's instruction file in dry-run, write, or out mode."""
    if mode not in {"dry-run", "write", "out"}:
        raise ValueError(f"Invalid mode {mode!r}; expected 'dry-run', 'write', or 'out'")
    if mode == "write" and out_path is not None:
        raise ValueError("--write and --out are mutually exclusive")
    if mode == "out" and out_path is None:
        raise ValueError("mode='out' requires out_path")

    repo_root = validate_repo_root(repo_path)
    source_abs, raw_target_in_repo = _resolve_primary_instruction_pair(
        repo_root,
        explicit_file=file_path,
    )
    source_rel = source_abs.relative_to(repo_root).as_posix()

    # Validate write target upfront before reading/mutating so symlink errors always fail cleanly.
    validated_write_dest: Path | None = None
    out_inside_repo = False
    if mode == "write":
        # Always check the un-resolved lexical candidate inside repo_root so symlink targets
        # are refused consistently whether auto-discovered or passed via --file.
        validated_write_dest = validate_write_target_within_root(
            repo_root,
            raw_target_in_repo,
            label=f"--write target {source_rel!r}",
        )
    elif mode == "out":
        assert out_path is not None
        validated_write_dest, out_inside_repo = validate_out_destination(repo_root, out_path)

    original_text = source_abs.read_text(encoding="utf-8")
    before_lint = lint_single_content(repo_root, source_rel, original_text)

    fixed_text, applied_fixes = fix_markdown_text(
        original_text,
        repo_path=repo_root,
        rel_path=source_rel,
        rules=rules,
        add_turn_budget=add_turn_budget,
        drop_stale_lines=drop_stale_lines,
    )

    # Verify strict idempotency: fix(fix(text)) == fix(text).
    second_text, _ = fix_markdown_text(
        fixed_text,
        repo_path=repo_root,
        rel_path=source_rel,
        rules=rules,
        add_turn_budget=add_turn_budget,
        drop_stale_lines=drop_stale_lines,
    )
    is_idempotent = second_text == fixed_text

    after_lint = lint_single_content(repo_root, source_rel, fixed_text)
    changed = fixed_text != original_text

    diff_str = "".join(
        difflib.unified_diff(
            original_text.splitlines(keepends=True),
            fixed_text.splitlines(keepends=True),
            fromfile=f"a/{source_rel}",
            tofile=f"b/{source_rel}",
            n=3,
        )
    )

    before_summary = _summarize_lint_snapshot(before_lint)
    after_summary = _summarize_lint_snapshot(after_lint)

    before_chars = before_summary["chars"]
    after_chars = after_summary["chars"]
    chars_saved_pct = (
        round(((before_chars - after_chars) / before_chars) * 100.0, 2)
        if before_chars > 0
        else 0.0
    )

    fixed_rules = sorted({str(item["rule_id"]) for item in applied_fixes})
    manual_review_required = [
        {
            "rule_id": item["rule_id"],
            "rule_name": item["rule_name"],
            "severity": item["severity"],
            "line": item["line"],
            "message": item["message"],
            "suggestion": item["suggestion"],
            "details": item.get("details", {}),
        }
        for item in (after_lint.get("findings") or [])
    ]

    wrote_file: str | None = None
    if mode == "write":
        assert validated_write_dest is not None
        if changed:
            atomic_write_text(validated_write_dest, fixed_text, preserve_mode=True)
            wrote_file = source_rel
    elif mode == "out":
        assert validated_write_dest is not None
        if out_inside_repo:
            rel_out = validate_relative_path(
                validated_write_dest.relative_to(repo_root).as_posix(),
                label="--out",
            )
            _safe_mkdir_parents(repo_root, rel_out, label="--out", create_leaf=False)
            atomic_write_text(validated_write_dest, fixed_text, preserve_mode=True)
            wrote_file = rel_out.as_posix()
        else:
            atomic_write_text(validated_write_dest, fixed_text, preserve_mode=True)
            wrote_file = str(validated_write_dest)

    return {
        "schema_version": FIX_SCHEMA_VERSION,
        "tool": "agentmd",
        "version": __version__,
        "source_file": source_rel,
        "mode": mode,
        "changed": changed,
        "idempotent": is_idempotent,
        "before": before_summary,
        "after": after_summary,
        "chars_saved_pct": chars_saved_pct,
        "fixed_rules": fixed_rules,
        "applied_fixes": applied_fixes,
        "manual_review_required": manual_review_required,
        "diff": diff_str,
        "wrote_file": wrote_file,
    }


def format_fix_text(report: dict[str, Any]) -> str:
    """Render concise terminal report with before->after metrics, diff, and manual review notes."""
    b = report["before"]
    a = report["after"]
    mode_tag = report["mode"].upper()
    lines = [
        f"agentmd fix [{mode_tag}] | {report['source_file']}",
        (
            f"  Score:  {b['lint_score']}/100 ({b['grade']}) -> {a['lint_score']}/100 ({a['grade']})  |  "
            f"Tax Risk: {b['checklist_tax_risk']} -> {a['checklist_tax_risk']}"
        ),
        (
            f"  Size:   {b['chars']:,} -> {a['chars']:,} chars "
            f"({report['chars_saved_pct']:+.1f}% saved)  |  "
            f"Tokens: ~{b['approx_tokens']:,} -> ~{a['approx_tokens']:,}"
        ),
        (
            f"  Issues: {b['finding_count']} -> {a['finding_count']}  |  "
            f"Fixed rules: {', '.join(report['fixed_rules']) or 'none'}  |  "
            f"Idempotent: {'yes' if report['idempotent'] else 'NO'}"
        ),
    ]
    if report["wrote_file"]:
        lines.append(f"  Wrote:  {report['wrote_file']}")
    elif report["mode"] == "dry-run":
        lines.append("  Dry-run: source file unchanged (pass --write to apply or --out <path>).")
    elif not report["changed"]:
        lines.append("  No changes needed — file already clean.")

    if report["applied_fixes"]:
        lines.append("")
        lines.append(f"Applied Fixes ({len(report['applied_fixes'])}):")
        for fx in report["applied_fixes"]:
            lines.append(f"  - L{fx['line']} [{fx['rule_id']}] {fx['detail']}")

    if report["manual_review_required"]:
        lines.append("")
        lines.append(f"Manual Review Required ({len(report['manual_review_required'])}):")
        for mr in report["manual_review_required"]:
            lines.append(
                f"  - L{mr['line']} [{mr['severity'].upper()}] {mr['rule_id']} ({mr['rule_name']}): {mr['message']}"
            )

    if report["diff"]:
        lines.append("")
        lines.append("Unified Diff:")
        lines.append(report["diff"].rstrip("\n"))

    return "\n".join(lines) + "\n"


def format_fix_markdown(report: dict[str, Any]) -> str:
    """Render Markdown summary for `agentmd fix`."""
    b = report["before"]
    a = report["after"]
    lines = [
        f"## `agentmd fix` (`{report['mode']}`) — `{report['source_file']}`",
        "",
        "| Metric | Before | After |",
        "| --- | ---: | ---: |",
        f"| Health score | {b['lint_score']}/100 ({b['grade']}) | {a['lint_score']}/100 ({a['grade']}) |",
        f"| Tax risk | {b['checklist_tax_risk']} | {a['checklist_tax_risk']} |",
        f"| Size (chars) | {b['chars']:,} | {a['chars']:,} ({report['chars_saved_pct']:+.1f}% saved) |",
        f"| Approx tokens | ~{b['approx_tokens']:,} | ~{a['approx_tokens']:,} |",
        f"| Findings | {b['finding_count']} | {a['finding_count']} |",
        "",
        f"- **Fixed rules:** {', '.join(f'`{r}`' for r in report['fixed_rules']) or 'none'}",
        f"- **Changed:** `{report['changed']}` | **Idempotent:** `{report['idempotent']}` | **Wrote:** `{report['wrote_file'] or 'none'}`",
    ]
    if report["manual_review_required"]:
        lines.extend(["", "### Manual Review Required", ""])
        for mr in report["manual_review_required"]:
            lines.append(
                f"- `L{mr['line']}` `{mr['rule_id']}` ({mr['rule_name']}): {mr['message']}"
            )
    if report["diff"]:
        lines.extend(["", "### Diff", "", "```diff", report["diff"].rstrip("\n"), "```"])
    return "\n".join(lines) + "\n"


def format_fix_json(report: dict[str, Any]) -> str:
    """Render JSON output for `agentmd fix`."""
    return json.dumps(report, indent=2) + "\n"


def render_fix_output(report: dict[str, Any], fmt: str) -> str:
    """Dispatch fix output rendering ('text', 'markdown', 'json')."""
    if fmt == "text":
        return format_fix_text(report)
    if fmt == "markdown":
        return format_fix_markdown(report)
    if fmt == "json":
        return format_fix_json(report)
    raise ValueError(f"Unsupported fix format: {fmt!r}; expected text|markdown|json")
