"""Deterministic multi-target instruction compiler & drift gate (`agentmd sync`)."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from rsilab import __version__
from rsilab.fixer import atomic_write_text, validate_repo_root
from rsilab.linter import _validate_candidate_file
from rsilab.repo_tasks import (
    _assert_no_symlink_ancestors,
    _assert_within_root,
    _safe_mkdir_parents,
    _validate_symlink_within_root,
    validate_relative_path,
)

SYNC_SCHEMA_VERSION = "1.0"

SYNC_TARGETS: dict[str, str] = {
    "claude": "CLAUDE.md",
    "gemini": "GEMINI.md",
    "cursor": ".cursor/rules/agentmd.mdc",
    "copilot": ".github/copilot-instructions.md",
}
TARGET_ORDER: tuple[str, ...] = ("claude", "gemini", "cursor", "copilot")
DEFAULT_SOURCE_CANDIDATES: tuple[str, ...] = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")

_START_MARKER_STRICT_RE = re.compile(
    r"^<!-- agentmd:sync:start source=([^\s>]+) sha256=([0-9a-f]{12}|[0-9a-f]{64}) -->$"
)
_END_MARKER_STRICT_RE = re.compile(r"^<!-- agentmd:sync:end -->$")
_START_MARKER_LOOSE_RE = re.compile(r"<!--\s*agentmd:sync:start\b")
_END_MARKER_LOOSE_RE = re.compile(r"<!--\s*agentmd:sync:end\b")
_YAML_DESC_RE = re.compile(r"^description\s*:\s*\S+", re.MULTILINE)
_YAML_ALWAYS_RE = re.compile(r"^alwaysApply\s*:\s*(?:true|false)\s*$", re.MULTILINE)


# ---------------------------------------------------------------------------
# Canonical Body, Markers, and Cursor Frontmatter Helpers
# ---------------------------------------------------------------------------


def normalize_canonical_body(text: str) -> str:
    """Normalize source text to deterministic LF endings without trailing whitespace or outer blanks."""
    lf = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = [ln.rstrip(" \t") for ln in lf.split("\n")]
    while cleaned and cleaned[0] == "":
        cleaned.pop(0)
    while cleaned and cleaned[-1] == "":
        cleaned.pop()
    return "\n".join(cleaned)


def compute_body_sha256(canonical_body: str) -> str:
    """Compute deterministic 64-hex SHA-256 over the normalized canonical body."""
    return hashlib.sha256(canonical_body.encode("utf-8")).hexdigest()


def build_managed_block(source_rel: str, canonical_body: str, body_sha256: str) -> str:
    """Render the deterministic managed sync block with start/end HTML comments."""
    start_line = f"<!-- agentmd:sync:start source={source_rel} sha256={body_sha256} -->"
    end_line = "<!-- agentmd:sync:end -->"
    if canonical_body:
        return f"{start_line}\n{canonical_body}\n{end_line}\n"
    return f"{start_line}\n{end_line}\n"


def _default_cursor_frontmatter(source_rel: str) -> str:
    safe_src = source_rel.replace('"', '\\"')
    return (
        "---\n"
        f'description: "Canonical repository instructions synced from {safe_src} by agentmd sync"\n'
        "alwaysApply: true\n"
        "---\n"
    )


def _split_yaml_frontmatter(text: str) -> tuple[str | None, str, bool]:
    """Split leading YAML frontmatter from an .mdc file.

    Returns (frontmatter_block_or_None, remainder, is_valid_cursor_frontmatter).
    """
    lf = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = lf.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\n") != "---":
        return None, lf, False
    close_idx = None
    for i in range(1, len(lines)):
        if lines[i].rstrip("\n") == "---":
            close_idx = i
            break
    if close_idx is None:
        return None, lf, False
    fm_block = "".join(lines[: close_idx + 1])
    if not fm_block.endswith("\n"):
        fm_block += "\n"
    fm_inner = "".join(lines[1:close_idx])
    is_valid = bool(_YAML_DESC_RE.search(fm_inner) and _YAML_ALWAYS_RE.search(fm_inner))
    remainder = "".join(lines[close_idx + 1 :])
    return fm_block, remainder, is_valid


def _parse_managed_markers(text: str) -> dict[str, Any]:
    """Inspect managed sync markers inside text and classify as unmanaged, managed, or malformed."""
    lf = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = lf.splitlines(keepends=True)
    start_hits: list[int] = []
    end_hits: list[int] = []

    for idx, line in enumerate(lines):
        stripped = line.rstrip("\n")
        if _START_MARKER_LOOSE_RE.search(stripped):
            start_hits.append(idx)
        if _END_MARKER_LOOSE_RE.search(stripped):
            end_hits.append(idx)

    if not start_hits and not end_hits:
        return {"state": "unmanaged", "lines": lines}

    if len(start_hits) != 1 or len(end_hits) != 1:
        return {
            "state": "malformed",
            "reason": (
                f"Expected exactly 1 start and 1 end marker, found "
                f"{len(start_hits)} start and {len(end_hits)} end marker(s)."
            ),
            "lines": lines,
        }

    s_idx = start_hits[0]
    e_idx = end_hits[0]
    if s_idx >= e_idx:
        return {
            "state": "malformed",
            "reason": "Sync end marker appears before or on the same line as start marker.",
            "lines": lines,
        }

    start_stripped = lines[s_idx].rstrip("\n")
    end_stripped = lines[e_idx].rstrip("\n")
    m_start = _START_MARKER_STRICT_RE.match(start_stripped)
    m_end = _END_MARKER_STRICT_RE.match(end_stripped)
    if not m_start:
        return {
            "state": "malformed",
            "reason": f"Malformed start marker at line {s_idx + 1}: {start_stripped!r}",
            "lines": lines,
        }
    if not m_end:
        return {
            "state": "malformed",
            "reason": f"Malformed end marker at line {e_idx + 1}: {end_stripped!r}",
            "lines": lines,
        }

    inner_lines = [ln.rstrip("\n") for ln in lines[s_idx + 1 : e_idx]]
    inner_body = "\n".join(inner_lines)
    return {
        "state": "managed",
        "lines": lines,
        "start_idx": s_idx,
        "end_idx": e_idx,
        "source": m_start.group(1),
        "sha256": m_start.group(2),
        "inner_body": inner_body,
    }


def compile_target_content(
    target_name: str,
    *,
    existing_text: str | None,
    source_rel: str,
    canonical_body: str,
    body_sha256: str,
) -> str:
    """Deterministically compile target file content while preserving custom user notes."""
    managed_block = build_managed_block(source_rel, canonical_body, body_sha256)
    is_cursor = target_name == "cursor"

    if existing_text is None:
        if is_cursor:
            return _default_cursor_frontmatter(source_rel) + "\n" + managed_block
        return managed_block

    if is_cursor:
        fm_block, remainder, fm_valid = _split_yaml_frontmatter(existing_text)
        if fm_block is None or not fm_valid:
            # Ensure valid YAML frontmatter stays at line 1 and preserve user notes below.
            frontmatter = _default_cursor_frontmatter(source_rel)
            body_area = existing_text.replace("\r\n", "\n").replace("\r", "\n")
            parsed = _parse_managed_markers(body_area)
            if parsed["state"] == "malformed":
                raise ValueError(f"Malformed sync markers in target '{target_name}': {parsed['reason']}")
            if parsed["state"] == "managed":
                lines = parsed["lines"]
                prefix = "".join(lines[: parsed["start_idx"]]).lstrip("\n")
                suffix = "".join(lines[parsed["end_idx"] + 1 :])
                body_out = prefix + managed_block + suffix
                return frontmatter + "\n" + body_out
            # Existing raw user notes without markers: place frontmatter, managed block, then user notes below.
            notes = body_area.strip("\n")
            if notes:
                return frontmatter + "\n" + managed_block + "\n" + notes + "\n"
            return frontmatter + "\n" + managed_block

        # Valid frontmatter already present at line 1: preserve it verbatim.
        parsed = _parse_managed_markers(remainder)
        if parsed["state"] == "malformed":
            raise ValueError(f"Malformed sync markers in target '{target_name}': {parsed['reason']}")
        if parsed["state"] == "managed":
            lines = parsed["lines"]
            prefix = "".join(lines[: parsed["start_idx"]])
            suffix = "".join(lines[parsed["end_idx"] + 1 :])
            return fm_block + prefix + managed_block + suffix
        # Existing valid frontmatter + user notes without markers: preserve frontmatter at line 1 and notes.
        notes = remainder.strip("\n")
        if notes:
            return fm_block + "\n" + managed_block + "\n" + notes + "\n"
        return fm_block + "\n" + managed_block

    # Standard Markdown targets (claude, gemini, copilot).
    lf = existing_text.replace("\r\n", "\n").replace("\r", "\n")
    parsed = _parse_managed_markers(lf)
    if parsed["state"] == "malformed":
        raise ValueError(f"Malformed sync markers in target '{target_name}': {parsed['reason']}")
    if parsed["state"] == "managed":
        lines = parsed["lines"]
        prefix = "".join(lines[: parsed["start_idx"]])
        suffix = "".join(lines[parsed["end_idx"] + 1 :])
        return prefix + managed_block + suffix

    # Unmanaged existing file: preserve all user notes cleanly above the appended managed block.
    stripped_right = lf.rstrip("\n")
    if stripped_right:
        return stripped_right + "\n\n" + managed_block
    return managed_block


def check_target_drift(
    target_name: str,
    *,
    existing_text: str | None,
    source_rel: str,
    canonical_body: str,
    body_sha256: str,
) -> tuple[str, list[str]]:
    """Verify a target file against canonical source, returning (status, drift_reasons)."""
    if existing_text is None:
        return "missing", ["Target file does not exist."]

    reasons: list[str] = []
    check_area = existing_text.replace("\r\n", "\n").replace("\r", "\n")

    if target_name == "cursor":
        fm_block, remainder, fm_valid = _split_yaml_frontmatter(check_area)
        if fm_block is None or not fm_valid:
            reasons.append("Missing or invalid Cursor YAML frontmatter (requires description and alwaysApply at line 1).")
        else:
            check_area = remainder

    parsed = _parse_managed_markers(check_area)
    if parsed["state"] == "malformed":
        return "malformed", reasons + [str(parsed["reason"])]
    if parsed["state"] == "unmanaged":
        return "unmanaged", reasons + ["Managed sync markers (agentmd:sync:start/end) not found."]

    if parsed["source"] != source_rel:
        reasons.append(
            f"Marker source mismatch: found '{parsed['source']}', expected '{source_rel}'."
        )
    if parsed["sha256"] != body_sha256:
        reasons.append(
            f"Marker sha256 mismatch: found '{parsed['sha256'][:12]}', expected '{body_sha256[:12]}'."
        )
    if parsed["inner_body"] != canonical_body:
        reasons.append("Managed block body differs from canonical source (content drifted or tampered).")

    if reasons:
        return "stale", reasons
    return "in_sync", []


# ---------------------------------------------------------------------------
# Path Validation & Target Selection
# ---------------------------------------------------------------------------


def _resolve_source_file(repo_root: Path, source: str | Path | None) -> tuple[Path, str]:
    if source is not None:
        raw = Path(source)
        cand = raw if raw.is_absolute() else (repo_root / raw)
        resolved = _validate_candidate_file(
            repo_root,
            cand,
            label=f"--source {str(source)!r}",
        )
        return resolved, resolved.relative_to(repo_root).as_posix()

    for default_name in DEFAULT_SOURCE_CANDIDATES:
        cand = repo_root / default_name
        if cand.is_symlink() or cand.exists():
            resolved = _validate_candidate_file(
                repo_root,
                cand,
                label=f"default source {default_name!r}",
            )
            return resolved, resolved.relative_to(repo_root).as_posix()

    raise FileNotFoundError(
        "No canonical source file found (expected AGENTS.md, or specify --source <path>)."
    )


def _same_repo_path(repo_root: Path, target_rel: str, source_abs: Path, source_rel: str) -> bool:
    if target_rel == source_rel:
        return True
    target_cand = repo_root / Path(*PurePosixPath(target_rel).parts)
    if target_cand.exists() and source_abs.exists():
        try:
            if os.path.samefile(target_cand, source_abs):
                return True
        except OSError:
            pass
    try:
        if target_cand.resolve() == source_abs.resolve():
            return True
    except OSError:
        pass
    return False


def _validate_target_path(repo_root: Path, target_name: str, target_rel_str: str) -> Path:
    """Strictly validate target path AND every intermediate parent directory against symlink escapes/cycles."""
    rel_pure = validate_relative_path(target_rel_str, label=f"sync target {target_name!r}")
    _assert_no_symlink_ancestors(
        repo_root,
        rel_pure,
        label=f"sync target {target_name!r}",
        include_leaf=False,
    )
    target_path = repo_root / Path(*rel_pure.parts)
    if target_path.is_symlink():
        _validate_symlink_within_root(repo_root, target_path, label=f"sync target {target_name!r}")
        raise ValueError(
            f"Refusing to sync through symlink target '{target_name}': {target_rel_str!r}"
        )
    if target_path.exists() and target_path.is_dir():
        raise ValueError(
            f"Sync target '{target_name}' points to a directory: {target_rel_str!r}"
        )
    _assert_within_root(repo_root, target_path, label=f"sync target {target_name!r}")
    return target_path


def resolve_selected_targets(
    repo_root: Path,
    source_abs: Path,
    source_rel: str,
    *,
    targets: str | Sequence[str] | None = None,
    select_all: bool = False,
) -> list[str]:
    """Validate and resolve target names, refusing explicit overwrite of canonical source."""
    if targets is not None and select_all:
        raise ValueError("--targets and --all are mutually exclusive")

    if targets is not None:
        if isinstance(targets, str):
            raw_list = [t.strip().lower() for t in targets.split(",") if t.strip()]
        else:
            raw_list = [str(t).strip().lower() for t in targets if str(t).strip()]
        if not raw_list:
            raise ValueError("--targets must name at least one target (claude, gemini, cursor, copilot)")
        unknown = [t for t in raw_list if t not in SYNC_TARGETS]
        if unknown:
            raise ValueError(
                f"Unknown sync target(s): {', '.join(unknown)}; expected subset of {', '.join(TARGET_ORDER)}"
            )
        deduped: list[str] = []
        for t in raw_list:
            if t not in deduped:
                deduped.append(t)
        for t in deduped:
            if _same_repo_path(repo_root, SYNC_TARGETS[t], source_abs, source_rel):
                raise ValueError(
                    f"Refusing to overwrite canonical source '{source_rel}' with target '{t}' ({SYNC_TARGETS[t]})"
                )
        return deduped

    # Default / --all: include all canonical targets except the source file itself.
    selected = [
        t
        for t in TARGET_ORDER
        if not _same_repo_path(repo_root, SYNC_TARGETS[t], source_abs, source_rel)
    ]
    if not selected:
        raise ValueError(f"No sync targets remain after excluding canonical source '{source_rel}'")
    return selected


# ---------------------------------------------------------------------------
# Main Sync Orchestrator & Output Formatters
# ---------------------------------------------------------------------------


def sync_repository(
    repo_path: Path,
    *,
    source: str | Path | None = None,
    targets: str | Sequence[str] | None = None,
    select_all: bool = False,
    mode: str = "dry-run",
) -> dict[str, Any]:
    """Sync canonical instruction source into coding-agent targets (dry-run, write, or check)."""
    if mode not in {"dry-run", "write", "check"}:
        raise ValueError(f"Invalid sync mode {mode!r}; expected 'dry-run', 'write', or 'check'")

    repo_root = validate_repo_root(repo_path)
    source_abs, source_rel = _resolve_source_file(repo_root, source)
    selected_targets = resolve_selected_targets(
        repo_root,
        source_abs,
        source_rel,
        targets=targets,
        select_all=select_all,
    )

    raw_source = source_abs.read_text(encoding="utf-8")
    canonical_body = normalize_canonical_body(raw_source)
    if _START_MARKER_LOOSE_RE.search(canonical_body) or _END_MARKER_LOOSE_RE.search(canonical_body):
        raise ValueError(
            f"Canonical source '{source_rel}' contains raw agentmd:sync markers; "
            "point --source at an unmanaged canonical file."
        )
    body_sha256 = compute_body_sha256(canonical_body)

    # Validate EVERY target path & intermediate parent dir upfront before any writes.
    validated_paths: dict[str, Path] = {}
    for tname in selected_targets:
        validated_paths[tname] = _validate_target_path(repo_root, tname, SYNC_TARGETS[tname])

    results: list[dict[str, Any]] = []
    all_in_sync = True
    any_changed = False

    for tname in selected_targets:
        t_rel = SYNC_TARGETS[tname]
        t_path = validated_paths[tname]
        existed = t_path.is_file()
        existing_text = t_path.read_text(encoding="utf-8") if existed else None

        drift_status, drift_reasons = check_target_drift(
            tname,
            existing_text=existing_text,
            source_rel=source_rel,
            canonical_body=canonical_body,
            body_sha256=body_sha256,
        )

        if mode == "check":
            in_sync = drift_status == "in_sync"
            if not in_sync:
                all_in_sync = False
            results.append(
                {
                    "target": tname,
                    "path": t_rel,
                    "exists": existed,
                    "status": drift_status,
                    "in_sync": in_sync,
                    "changed": False,
                    "wrote": False,
                    "reasons": drift_reasons,
                    "diff": "",
                }
            )
            continue

        # dry-run or write: compile desired content (raises ValueError if malformed markers).
        desired_text = compile_target_content(
            tname,
            existing_text=existing_text,
            source_rel=source_rel,
            canonical_body=canonical_body,
            body_sha256=body_sha256,
        )
        changed = existing_text != desired_text
        if changed:
            any_changed = True
        if drift_status != "in_sync":
            all_in_sync = False

        diff_str = "".join(
            difflib.unified_diff(
                (existing_text or "").splitlines(keepends=True),
                desired_text.splitlines(keepends=True),
                fromfile=f"a/{t_rel}" if existed else "/dev/null",
                tofile=f"b/{t_rel}",
                n=3,
            )
        )

        wrote = False
        final_status = drift_status
        if mode == "write" and changed:
            rel_pure = validate_relative_path(t_rel, label=f"sync target {tname!r}")
            _safe_mkdir_parents(repo_root, rel_pure, label=f"sync target {tname!r}", create_leaf=False)
            atomic_write_text(t_path, desired_text, preserve_mode=True)
            wrote = True
            final_status = "updated" if existed else "created"
        elif mode == "dry-run" and changed:
            final_status = "would_update" if existed else "would_create"
        elif not changed:
            final_status = "in_sync"

        results.append(
            {
                "target": tname,
                "path": t_rel,
                "exists": existed or wrote,
                "status": final_status,
                "in_sync": final_status in {"in_sync", "created", "updated"},
                "changed": changed,
                "wrote": wrote,
                "reasons": drift_reasons if drift_status != "in_sync" else [],
                "diff": diff_str,
            }
        )

    if mode == "write":
        all_in_sync = all(r["in_sync"] for r in results)

    return {
        "schema_version": SYNC_SCHEMA_VERSION,
        "tool": "agentmd",
        "version": __version__,
        "mode": mode,
        "source": source_rel,
        "sha256": body_sha256,
        "canonical_chars": len(canonical_body),
        "in_sync": all_in_sync,
        "any_changed": any_changed,
        "targets": results,
    }


def format_sync_text(report: dict[str, Any]) -> str:
    """Render concise terminal report for `agentmd sync`."""
    mode_tag = report["mode"].upper()
    status_word = "IN SYNC" if report["in_sync"] else "DRIFT DETECTED"
    lines = [
        f"agentmd sync [{mode_tag}] | source={report['source']} | sha256={report['sha256'][:12]} | {status_word}",
    ]
    for row in report["targets"]:
        lines.append(f"  - {row['target']:<8} {row['path']:<34} [{row['status']}]")
        for reason in row.get("reasons") or []:
            lines.append(f"      * {reason}")
        if report["mode"] == "dry-run" and row.get("diff"):
            for dline in row["diff"].rstrip("\n").splitlines()[:24]:
                lines.append(f"      {dline}")
    if report["mode"] == "dry-run" and report["any_changed"]:
        lines.append("Dry-run: no files written (pass --write to apply).")
    elif report["mode"] == "check" and not report["in_sync"]:
        lines.append("Check failed: run `agentmd sync --write` to update drifted targets.")
    return "\n".join(lines) + "\n"


def format_sync_markdown(report: dict[str, Any]) -> str:
    """Render Markdown summary for `agentmd sync`."""
    status_word = "In Sync" if report["in_sync"] else "Drift Detected"
    lines = [
        f"## `agentmd sync` (`{report['mode']}`) — {status_word}",
        "",
        f"- **Source:** `{report['source']}` (`sha256`: `{report['sha256'][:12]}`)",
        "",
        "| Target | Path | Status | Changed | Wrote |",
        "| --- | --- | --- | :---: | :---: |",
    ]
    for row in report["targets"]:
        lines.append(
            f"| `{row['target']}` | `{row['path']}` | `{row['status']}` | `{row['changed']}` | `{row['wrote']}` |"
        )
    for row in report["targets"]:
        if row.get("reasons"):
            lines.append("")
            lines.append(f"- `{row['path']}`: " + "; ".join(row["reasons"]))
    return "\n".join(lines) + "\n"


def format_sync_json(report: dict[str, Any]) -> str:
    """Render JSON output for `agentmd sync`."""
    return json.dumps(report, indent=2) + "\n"


def render_sync_output(report: dict[str, Any], fmt: str) -> str:
    """Dispatch sync output rendering ('text', 'markdown', 'json')."""
    if fmt == "text":
        return format_sync_text(report)
    if fmt == "markdown":
        return format_sync_markdown(report)
    if fmt == "json":
        return format_sync_json(report)
    raise ValueError(f"Unsupported sync format: {fmt!r}; expected text|markdown|json")
