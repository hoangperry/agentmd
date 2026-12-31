#!/usr/bin/env python3
"""Reproducible, zero-LLM-token wild-corpus audit engine for real-world instruction files.

Supports:
- Local read-only fixture manifests (zero mutations).
- Optional read-only `--fetch-github` mode via `gh api` (shell=False, zero git clone,
  strict traversal/symlink rejection, polite `--delay-ms` pacing, `--skip-existing` resume).
- Counterfactual `agentmd fix --dry-run` lift projection alongside full `agentmd lint` rules.
- Publication-ready outputs: `wild_corpus_digest.json`, `wild_corpus_summary.md`,
  and `wild_corpus_repos.csv`.

Python 3.11+ stdlib only, zero `shell=True`.
"""

from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import math
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

_REPO_SRC = Path(__file__).resolve().parent.parent / "src"
if _REPO_SRC.is_dir() and str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from rsilab import __version__
from rsilab.fixer import (
    _is_allowed_darwin_root_alias,
    atomic_write_text,
    fix_instruction_file,
)
from rsilab.linter import LINT_RULES, discover_instruction_files, lint_repository
from rsilab.repo_tasks import (
    _assert_no_symlink_ancestors,
    _assert_within_root,
    _safe_mkdir_parents,
    validate_relative_path,
)
from rsilab.syncer import (
    _parse_managed_markers,
    _split_yaml_frontmatter,
    compute_body_sha256,
    normalize_canonical_body,
)

CORPUS_SCHEMA_VERSION = "1.0"
RULE_IDS: tuple[str, ...] = tuple(r.rule_id for r in LINT_RULES)

_GH_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_GH_REPO_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
_INSTRUCTION_BASENAMES: frozenset[str] = frozenset(
    {"AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules"}
)
_MANIFEST_BASENAMES: frozenset[str] = frozenset(
    {"package.json", "pyproject.toml", "Makefile"}
)
_MAX_REMOTE_FILE_BYTES = 2 * 1024 * 1024


# ---------------------------------------------------------------------------
# Deterministic Linear-Interpolation Quantiles (Pure Stdlib)
# ---------------------------------------------------------------------------


def linear_percentile(sorted_vals: list[float], q: float) -> float:
    """Deterministic linear interpolation quantile on sorted numeric values."""
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    q_clamped = max(0.0, min(1.0, float(q)))
    pos = q_clamped * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo]))


def compute_quantiles(values: list[float | int]) -> dict[str, Any]:
    """Compute min, P25, median, P75, IQR, P90, max, mean, and count."""
    if not values:
        return {
            "n": 0,
            "min": 0.0,
            "p25": 0.0,
            "median": 0.0,
            "p75": 0.0,
            "iqr": 0.0,
            "p90": 0.0,
            "max": 0.0,
            "mean": 0.0,
        }
    sv = sorted(float(v) for v in values)
    p25 = linear_percentile(sv, 0.25)
    med = linear_percentile(sv, 0.50)
    p75 = linear_percentile(sv, 0.75)
    p90 = linear_percentile(sv, 0.90)
    return {
        "n": len(sv),
        "min": round(sv[0], 2),
        "p25": round(p25, 2),
        "median": round(med, 2),
        "p75": round(p75, 2),
        "iqr": round(p75 - p25, 2),
        "p90": round(p90, 2),
        "max": round(sv[-1], 2),
        "mean": round(sum(sv) / len(sv), 2),
    }


def _pct(num: int, denom: int) -> float:
    if denom <= 0:
        return 0.0
    return round((num / denom) * 100.0, 2)


# ---------------------------------------------------------------------------
# Manifest Loading & Safe Remote GitHub Fetching (`gh api`, shell=False)
# ---------------------------------------------------------------------------


def load_manifest(manifest_path: Path) -> list[dict[str, Any]]:
    """Load manifest JSON (array or object with 'repos': [...])."""
    resolved = manifest_path.resolve(strict=True)
    raw = json.loads(resolved.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        entries = raw
    elif isinstance(raw, dict) and isinstance(raw.get("repos"), list):
        entries = raw["repos"]
    else:
        raise ValueError("Manifest must be a JSON array or an object containing a 'repos' list.")
    validated: list[dict[str, Any]] = []
    for idx, item in enumerate(entries):
        if not isinstance(item, dict):
            raise ValueError(f"Manifest entry at index {idx} must be a JSON object.")
        entry_id = str(item.get("id") or item.get("repo") or item.get("path") or f"repo_{idx}").strip()
        if not entry_id:
            raise ValueError(f"Manifest entry at index {idx} has empty identifier.")
        validated.append(
            {
                "id": entry_id,
                "path": item.get("path"),
                "repo": item.get("repo"),
                "default_branch": str(item.get("default_branch") or "main").strip(),
                "category": str(item.get("category") or "uncategorized").strip(),
            }
        )
    return validated


def _is_recognized_instruction_rel(rel_pure: PurePosixPath) -> bool:
    parts = rel_pure.parts
    if not parts:
        return False
    fname = parts[-1]
    parent_parts = parts[:-1]
    if fname in _INSTRUCTION_BASENAMES:
        return True
    if fname == "copilot-instructions.md" and parent_parts and parent_parts[-1] == ".github":
        return True
    if fname.endswith(".mdc") and len(parent_parts) >= 2 and parent_parts[-2:] == (".cursor", "rules"):
        return True
    return False


def _is_needed_manifest_rel(rel_pure: PurePosixPath, instruction_parents: set[tuple[str, ...]]) -> bool:
    parts = rel_pure.parts
    if not parts:
        return False
    fname = parts[-1]
    if fname not in _MANIFEST_BASENAMES:
        return False
    parent_parts = parts[:-1]
    return parent_parts == () or parent_parts in instruction_parents


def _safe_cache_slug(entry_id: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "__", entry_id.strip()).strip("._-")
    return slug or "repo"


def _gh_api_json(endpoint: str, *, timeout: int = 30) -> Any:
    proc = subprocess.run(
        ["gh", "api", endpoint],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()[:240]
        raise RuntimeError(f"gh api {endpoint!r} failed (rc={proc.returncode}): {err}")
    return json.loads(proc.stdout)


def filter_safe_remote_tree_entries(tree_items: list[dict[str, Any]]) -> tuple[list[PurePosixPath], list[str], list[str]]:
    """Filter remote GitHub git-tree JSON entries safely.

    Rejects path traversals ('..', leading '/', backslashes) and symlink entries (mode '120000').
    Returns (download_rel_paths, shallow_path_index, rejected_entries).
    """
    valid_blobs: list[PurePosixPath] = []
    shallow_index: list[str] = []
    rejected: list[str] = []

    for item in tree_items:
        if not isinstance(item, dict):
            continue
        raw_path = str(item.get("path") or "")
        mode = str(item.get("mode") or "")
        entry_type = str(item.get("type") or "")

        # Strictly reject symlinks (120000) and submodules (160000).
        if mode == "120000":
            rejected.append(f"symlink:{raw_path}")
            continue
        if mode == "160000":
            continue

        try:
            rel_pure = validate_relative_path(raw_path, label="remote tree path")
        except ValueError:
            rejected.append(f"traversal:{raw_path}")
            continue

        shallow_index.append(rel_pure.as_posix())
        if entry_type == "blob":
            valid_blobs.append(rel_pure)

    instr_paths = [p for p in valid_blobs if _is_recognized_instruction_rel(p)]
    instr_parents = {p.parts[:-1] for p in instr_paths}
    manifest_paths = [p for p in valid_blobs if _is_needed_manifest_rel(p, instr_parents)]

    selected = sorted(set(instr_paths + manifest_paths), key=lambda p: p.as_posix())
    return selected, sorted(shallow_index), rejected


def _validate_github_repo_slug(repo_slug: str) -> str:
    """Strictly validate GitHub owner/repo slug (no dot segments or leading/trailing hyphens)."""
    cleaned = (repo_slug or "").strip()
    parts = cleaned.split("/")
    if len(parts) != 2:
        raise ValueError(f"Invalid GitHub repo slug: {repo_slug!r}")
    owner, repo = parts
    if not _GH_OWNER_RE.fullmatch(owner):
        raise ValueError(f"Invalid GitHub owner in slug: {repo_slug!r}")
    if (
        not _GH_REPO_NAME_RE.fullmatch(repo)
        or repo in {".", ".."}
        or repo.startswith("-")
    ):
        raise ValueError(f"Invalid GitHub repository name in slug: {repo_slug!r}")
    return f"{owner}/{repo}"


def _validate_github_branch(branch: str, *, repo_slug: str) -> str:
    """Strictly validate git branch name (reject dot segments, empty segments, leading - or /, .lock)."""
    cleaned = (branch or "").strip()
    if (
        not cleaned
        or not _BRANCH_RE.fullmatch(cleaned)
        or cleaned.startswith(("-", "/"))
        or cleaned.endswith(("/", ".lock"))
        or "//" in cleaned
    ):
        raise ValueError(f"Invalid default_branch for {repo_slug!r}: {branch!r}")
    segments = cleaned.split("/")
    if any(seg in {"", ".", ".."} or ".." in seg for seg in segments):
        raise ValueError(f"Invalid default_branch for {repo_slug!r}: {branch!r}")
    return cleaned


def _validate_cache_root(cache_dir: Path, *, create: bool = False) -> Path:
    """Strictly validate --cache-dir against cyclic/escaping symlinks before any read or write."""
    raw = cache_dir if cache_dir.is_absolute() else (Path.cwd() / cache_dir)
    if "\x00" in str(raw):
        raise ValueError("Invalid --cache-dir: NUL byte disallowed")

    parts = raw.parts
    if not parts or any(p == ".." for p in parts[1:]):
        raise ValueError(f"Invalid --cache-dir path: {cache_dir!r}")

    cur = Path(parts[0])
    for part in parts[1:]:
        if part in {"", ".", ".."}:
            raise ValueError(f"Invalid --cache-dir path component: {part!r}")
        cur = cur / part
        if cur.is_symlink():
            if _is_allowed_darwin_root_alias(cur):
                cur = cur.resolve(strict=True)
                continue
            try:
                cur.resolve(strict=True)
            except FileNotFoundError:
                pass
            except (RuntimeError, OSError) as exc:
                raise ValueError(f"Unresolvable or cyclic symlink in --cache-dir: {exc}") from exc
            raise ValueError(f"Symlink component disallowed in --cache-dir: {cur}")
        if cur.exists() and not cur.is_dir():
            raise ValueError(f"--cache-dir path component is not a directory: {cur}")

    if create and not cur.exists():
        cur.mkdir(parents=True, exist_ok=True)

    if cur.exists():
        try:
            resolved = cur.resolve(strict=True)
        except (RuntimeError, OSError) as exc:
            raise ValueError(f"Unresolvable or cyclic symlink for --cache-dir: {exc}") from exc
        if not resolved.is_dir():
            raise ValueError(f"--cache-dir is not a directory: {resolved}")
        return resolved
    return cur


def _validate_cache_subpath(
    cache_root: Path,
    rel_str: str,
    *,
    label: str,
    create_parents: bool = False,
    create_leaf_dir: bool = False,
    expect_dir: bool = False,
) -> Path:
    """Validate every segment of rel_str under cache_root, rejecting any symlink or escape."""
    rel_pure = validate_relative_path(rel_str, label=label)
    _assert_no_symlink_ancestors(cache_root, rel_pure, label=label, include_leaf=True)
    if create_parents or create_leaf_dir:
        out_path = _safe_mkdir_parents(
            cache_root,
            rel_pure,
            label=label,
            create_leaf=create_leaf_dir,
        )
    else:
        out_path = cache_root / Path(*rel_pure.parts)
    if out_path.is_symlink():
        raise ValueError(f"Symlink disallowed in {label}: {rel_pure.as_posix()!r}")
    _assert_within_root(cache_root, out_path, label=label)
    if expect_dir and out_path.exists() and not out_path.is_dir():
        raise ValueError(f"Expected directory for {label}: {rel_pure.as_posix()!r}")
    return out_path


def fetch_github_repo_to_cache(
    entry: dict[str, Any],
    *,
    cache_dir: Path,
    delay_ms: int = 250,
    skip_existing: bool = False,
    timeout: int = 30,
) -> Path:
    """Fetch only recognized instruction & manifest files for a GitHub repo via read-only `gh api`."""
    repo_slug = _validate_github_repo_slug(str(entry.get("repo") or ""))
    branch = _validate_github_branch(
        str(entry.get("default_branch") or "main"),
        repo_slug=repo_slug,
    )

    cache_root = _validate_cache_root(cache_dir, create=True)
    safe_id = _safe_cache_slug(entry["id"])
    repo_rel = f"repos/{safe_id}"
    meta_rel = f"_meta/{safe_id}.json"

    # Strictly validate cache subpaths BEFORE checking skip_existing or creating directories.
    repo_cache_dir = _validate_cache_subpath(
        cache_root,
        repo_rel,
        label=f"repo cache dir {safe_id!r}",
        expect_dir=True,
    )
    meta_file = _validate_cache_subpath(
        cache_root,
        meta_rel,
        label=f"cache metadata {safe_id!r}",
    )

    if skip_existing and meta_file.is_file() and repo_cache_dir.is_dir():
        return repo_cache_dir

    repo_cache_dir = _validate_cache_subpath(
        cache_root,
        repo_rel,
        label=f"repo cache dir {safe_id!r}",
        create_leaf_dir=True,
        expect_dir=True,
    )
    meta_file = _validate_cache_subpath(
        cache_root,
        meta_rel,
        label=f"cache metadata {safe_id!r}",
        create_parents=True,
    )

    branch_q = quote(branch, safe="")
    tree_items: list[dict[str, Any]] = []
    tree_truncated = False
    try:
        tree_resp = _gh_api_json(
            f"repos/{repo_slug}/git/trees/{branch_q}?recursive=1",
            timeout=timeout,
        )
        if isinstance(tree_resp, dict) and isinstance(tree_resp.get("tree"), list):
            tree_items = tree_resp["tree"]
            tree_truncated = bool(tree_resp.get("truncated", False))
    except RuntimeError:
        # Root contents fallback when recursive tree endpoint fails or branch is empty.
        root_resp = _gh_api_json(f"repos/{repo_slug}/contents?ref={branch_q}", timeout=timeout)
        if isinstance(root_resp, list):
            for obj in root_resp:
                if isinstance(obj, dict) and obj.get("type") == "file" and obj.get("path"):
                    tree_items.append(
                        {"path": obj["path"], "mode": "100644", "type": "blob"}
                    )

    selected_paths, shallow_index, rejected = filter_safe_remote_tree_entries(tree_items)
    downloaded: list[str] = []

    for rel_pure in selected_paths:
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)
        rel_posix = rel_pure.as_posix()
        encoded_path = quote(rel_posix, safe="/")
        content_resp = _gh_api_json(
            f"repos/{repo_slug}/contents/{encoded_path}?ref={branch_q}",
            timeout=timeout,
        )
        if not isinstance(content_resp, dict):
            continue
        if str(content_resp.get("type") or "") == "symlink":
            rejected.append(f"symlink_content:{rel_posix}")
            continue
        raw_b64 = content_resp.get("content")
        if not isinstance(raw_b64, str):
            continue
        raw_bytes = base64.b64decode(raw_b64.encode("ascii"), validate=False)
        if len(raw_bytes) > _MAX_REMOTE_FILE_BYTES:
            rejected.append(f"oversized:{rel_posix}")
            continue
        text_content = raw_bytes.decode("utf-8", errors="replace")
        dest_file = _validate_cache_subpath(
            cache_root,
            f"{repo_rel}/{rel_posix}",
            label=f"cached file {rel_posix!r}",
            create_parents=True,
        )
        atomic_write_text(dest_file, text_content, preserve_mode=False)
        downloaded.append(rel_posix)

    meta_payload = {
        "id": entry["id"],
        "repo": repo_slug,
        "default_branch": branch,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "tree_truncated": tree_truncated,
        "downloaded_files": downloaded,
        "rejected_entries": rejected,
        "shallow_path_index_count": len(shallow_index),
        "shallow_path_index_sample": shallow_index[:500],
    }
    atomic_write_text(meta_file, json.dumps(meta_payload, indent=2) + "\n", preserve_mode=False)
    return repo_cache_dir


# ---------------------------------------------------------------------------
# Per-Repo Read-Only Audit & Counterfactual Fix Projection
# ---------------------------------------------------------------------------


def _resolve_local_repo_path(entry: dict[str, Any], manifest_dir: Path) -> Path:
    raw = entry.get("path")
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"Entry {entry['id']!r} has neither local 'path' nor --fetch-github 'repo'.")
    cand = Path(raw)
    if cand.is_absolute():
        return cand
    rel_to_manifest = manifest_dir / cand
    if rel_to_manifest.exists():
        return rel_to_manifest
    return Path.cwd() / cand


def _detect_peer_file_drift(
    repo_root: Path,
    discovered_files: list[Path],
    findings: list[dict[str, Any]],
) -> bool:
    """Return True if a multi-file repo (>= 2 instruction files) has diverging bodies, tampered markers, or AMD008."""
    if len(discovered_files) < 2:
        return False
    if any(f.get("rule_id") == "AMD008" for f in findings):
        return True

    hashes: set[str] = set()
    for fpath in discovered_files:
        text = fpath.read_text(encoding="utf-8", errors="replace")
        body_area = text

        # Strip Cursor .mdc YAML frontmatter (invalid or missing frontmatter on synced .mdc counts as drift).
        mdc_has_valid_fm = False
        if fpath.suffix.lower() == ".mdc":
            fm_block, remainder, fm_valid = _split_yaml_frontmatter(text)
            if fm_block is not None:
                if not fm_valid:
                    return True
                mdc_has_valid_fm = True
                body_area = remainder

        parsed = _parse_managed_markers(body_area)
        if parsed["state"] == "malformed":
            return True
        if parsed["state"] == "managed":
            if fpath.suffix.lower() == ".mdc" and not mdc_has_valid_fm:
                return True
            inner_body = str(parsed["inner_body"])
            actual_sha = compute_body_sha256(inner_body)
            header_sha = str(parsed["sha256"])
            if not actual_sha.startswith(header_sha):
                # Tampered managed block whose body does not match its header sha256.
                return True
            hashes.add(actual_sha)
        else:
            body = normalize_canonical_body(body_area)
            hashes.add(compute_body_sha256(body))

    return len(hashes) >= 2


def audit_single_repo(
    entry: dict[str, Any],
    repo_path: Path,
) -> dict[str, Any]:
    """Run read-only lint + dry-run counterfactual fix across all instruction files in repo_path."""
    repo_root = repo_path.resolve(strict=True)
    if not repo_root.is_dir():
        raise FileNotFoundError(f"Repository path is not a directory: {repo_root}")

    discovered = discover_instruction_files(repo_root)
    lint_report = lint_repository(repo_root)
    summary = lint_report["summary"]
    findings = lint_report.get("findings") or []

    rules_triggered = sorted({str(f["rule_id"]) for f in findings})
    files_by_rule: dict[str, set[str]] = {rid: set() for rid in RULE_IDS}
    findings_by_rule: Counter[str] = Counter()
    for f in findings:
        rid = str(f["rule_id"])
        findings_by_rule[rid] += 1
        if rid in files_by_rule:
            files_by_rule[rid].add(str(f["file"]))

    file_rows: list[dict[str, Any]] = []
    after_chars_total = 0
    after_tokens_total = 0
    after_findings_total = 0
    manual_review_total = 0
    fixed_rules_union: set[str] = set()
    file_before_scores: list[int] = []
    file_after_scores: list[int] = []

    for fpath in discovered:
        rel_posix = fpath.relative_to(repo_root).as_posix()
        fix_res = fix_instruction_file(
            repo_root,
            file_path=rel_posix,
            mode="dry-run",
        )
        b = fix_res["before"]
        a = fix_res["after"]
        after_chars_total += int(a["chars"])
        after_tokens_total += int(a["approx_tokens"])
        after_findings_total += int(a["finding_count"])
        manual_review_total += len(fix_res["manual_review_required"])
        fixed_rules_union.update(fix_res["fixed_rules"])
        file_before_scores.append(int(b["lint_score"]))
        file_after_scores.append(int(a["lint_score"]))

        file_rows.append(
            {
                "path": rel_posix,
                "before_chars": int(b["chars"]),
                "before_approx_tokens": int(b["approx_tokens"]),
                "before_score": int(b["lint_score"]),
                "before_grade": str(b["grade"]),
                "before_findings": int(b["finding_count"]),
                "after_chars": int(a["chars"]),
                "after_approx_tokens": int(a["approx_tokens"]),
                "after_score": int(a["lint_score"]),
                "after_grade": str(a["grade"]),
                "after_findings": int(a["finding_count"]),
                "changed": bool(fix_res["changed"]),
                "idempotent": bool(fix_res["idempotent"]),
                "fixed_rules": list(fix_res["fixed_rules"]),
                "manual_review_count": len(fix_res["manual_review_required"]),
            }
        )

    before_chars = int(summary["total_chars"])
    before_tokens = int(summary["est_tokens"])
    before_score = int(summary["score"]) if discovered else None
    before_grade = str(summary["grade"]) if discovered else "N/A"
    before_tax_risk = str(summary["estimated_tax_risk"]) if discovered else "N/A"

    after_score = (
        round(sum(file_after_scores) / len(file_after_scores), 2)
        if file_after_scores
        else None
    )
    if after_score is None:
        after_grade = "N/A"
    elif after_score >= 90:
        after_grade = "A"
    elif after_score >= 80:
        after_grade = "B"
    elif after_score >= 70:
        after_grade = "C"
    elif after_score >= 55:
        after_grade = "D"
    else:
        after_grade = "F"

    peer_drift = _detect_peer_file_drift(repo_root, discovered, findings)
    score_delta = (
        round(after_score - (sum(file_before_scores) / len(file_before_scores)), 2)
        if (after_score is not None and file_before_scores)
        else 0.0
    )

    return {
        "id": entry["id"],
        "category": entry["category"],
        "status": "ok",
        "error": None,
        "n_files": len(discovered),
        "has_instructions": len(discovered) > 0,
        "total_chars": before_chars,
        "approx_tokens": before_tokens,
        "before_score": before_score,
        "before_grade": before_grade,
        "before_tax_risk": before_tax_risk,
        "before_findings": int(summary["counts"]["total"]),
        "after_chars": after_chars_total,
        "after_approx_tokens": after_tokens_total,
        "after_score": after_score,
        "after_grade": after_grade,
        "after_findings": after_findings_total,
        "chars_delta": after_chars_total - before_chars,
        "tokens_delta": after_tokens_total - before_tokens,
        "score_delta": score_delta,
        "rules_triggered": rules_triggered,
        "findings_by_rule": {rid: int(findings_by_rule.get(rid, 0)) for rid in RULE_IDS},
        "files_triggered_by_rule": {rid: len(files_by_rule[rid]) for rid in RULE_IDS},
        "fixed_rules": sorted(fixed_rules_union),
        "peer_file_drift": peer_drift,
        "manual_review_count": manual_review_total,
        "files": file_rows,
    }


# ---------------------------------------------------------------------------
# Corpus Aggregation & Output Writers
# ---------------------------------------------------------------------------


def run_wild_corpus_audit(
    manifest_path: Path,
    *,
    out_dir: Path,
    fetch_github: bool = False,
    cache_dir: Path | None = None,
    delay_ms: int = 250,
    skip_existing: bool = False,
    timeout: int = 30,
    max_repos: int | None = None,
) -> dict[str, Any]:
    """Audit all repositories in manifest and emit JSON digest, Markdown summary, and CSV."""
    entries = load_manifest(manifest_path)
    if max_repos is not None and max_repos >= 0:
        entries = entries[:max_repos]

    manifest_dir = manifest_path.resolve().parent
    out_root = out_dir.resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    raw_cache_dir = cache_dir if cache_dir is not None else (out_root / "cache")

    repo_results: list[dict[str, Any]] = []
    for entry in entries:
        try:
            if entry.get("path"):
                target_dir = _resolve_local_repo_path(entry, manifest_dir)
            elif entry.get("repo") and fetch_github:
                target_dir = fetch_github_repo_to_cache(
                    entry,
                    cache_dir=raw_cache_dir,
                    delay_ms=delay_ms,
                    skip_existing=skip_existing,
                    timeout=timeout,
                )
            elif entry.get("repo"):
                # Allow offline re-audit from pre-populated cache ONLY with strict containment & non-symlink checks.
                cache_root = _validate_cache_root(raw_cache_dir, create=False)
                safe_id = _safe_cache_slug(entry["id"])
                cached_dir = _validate_cache_subpath(
                    cache_root,
                    f"repos/{safe_id}",
                    label=f"offline cached repo {safe_id!r}",
                    expect_dir=True,
                )
                if cached_dir.is_dir():
                    target_dir = cached_dir
                else:
                    raise RuntimeError(
                        "Remote repo entry requires --fetch-github (or pre-populated --cache-dir)."
                    )
            else:
                raise ValueError("Manifest entry must specify 'path' (local) or 'repo' (GitHub).")

            repo_results.append(audit_single_repo(entry, target_dir))
        except Exception as exc:
            repo_results.append(
                {
                    "id": entry["id"],
                    "category": entry["category"],
                    "status": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                    "n_files": 0,
                    "has_instructions": False,
                    "total_chars": 0,
                    "approx_tokens": 0,
                    "before_score": None,
                    "before_grade": "N/A",
                    "before_tax_risk": "N/A",
                    "before_findings": 0,
                    "after_chars": 0,
                    "after_approx_tokens": 0,
                    "after_score": None,
                    "after_grade": "N/A",
                    "after_findings": 0,
                    "chars_delta": 0,
                    "tokens_delta": 0,
                    "score_delta": 0.0,
                    "rules_triggered": [],
                    "findings_by_rule": {rid: 0 for rid in RULE_IDS},
                    "files_triggered_by_rule": {rid: 0 for rid in RULE_IDS},
                    "fixed_rules": [],
                    "peer_file_drift": False,
                    "manual_review_count": 0,
                    "files": [],
                }
            )

    ok_repos = [r for r in repo_results if r["status"] == "ok"]
    err_repos = [r for r in repo_results if r["status"] != "ok"]
    with_instr = [r for r in ok_repos if r["has_instructions"]]
    multi_file_repos = [r for r in with_instr if r["n_files"] >= 2]
    peer_drift_repos = [r for r in multi_file_repos if r["peer_file_drift"]]

    all_files: list[dict[str, Any]] = [f for r in with_instr for f in r["files"]]
    n_files = len(all_files)

    rule_prevalence: dict[str, dict[str, Any]] = {}
    for rid in RULE_IDS:
        repos_hit = sum(1 for r in with_instr if rid in r["rules_triggered"])
        files_hit = sum(int(r["files_triggered_by_rule"].get(rid, 0)) for r in with_instr)
        findings_tot = sum(int(r["findings_by_rule"].get(rid, 0)) for r in with_instr)
        rule_prevalence[rid] = {
            "repos_count": repos_hit,
            "repos_pct": _pct(repos_hit, len(with_instr)),
            "repos_pct_of_ok": _pct(repos_hit, len(ok_repos)),
            "files_count": files_hit,
            "files_pct": _pct(files_hit, n_files),
            "findings_total": findings_tot,
        }

    amd002_repos = rule_prevalence["AMD002"]["repos_count"]
    amd007_repos = rule_prevalence["AMD007"]["repos_count"]
    checklist_tax_rate = _pct(amd002_repos, len(with_instr))
    missing_turn_budget_rate = _pct(amd007_repos, len(with_instr))
    peer_file_drift_rate = _pct(len(peer_drift_repos), len(multi_file_repos))

    file_chars = [int(f["before_chars"]) for f in all_files]
    file_tokens = [int(f["before_approx_tokens"]) for f in all_files]
    repo_chars = [int(r["total_chars"]) for r in with_instr]
    repo_tokens = [int(r["approx_tokens"]) for r in with_instr]

    # Counterfactual `agentmd fix --dry-run` projection
    before_scores = [int(f["before_score"]) for f in all_files]
    after_scores = [int(f["after_score"]) for f in all_files]
    before_mean_score = round(sum(before_scores) / len(before_scores), 2) if before_scores else 0.0
    after_mean_score = round(sum(after_scores) / len(after_scores), 2) if after_scores else 0.0

    before_tot_chars = sum(int(f["before_chars"]) for f in all_files)
    after_tot_chars = sum(int(f["after_chars"]) for f in all_files)
    before_tot_tok = sum(int(f["before_approx_tokens"]) for f in all_files)
    after_tot_tok = sum(int(f["after_approx_tokens"]) for f in all_files)
    before_tot_findings = sum(int(f["before_findings"]) for f in all_files)
    after_tot_findings = sum(int(f["after_findings"]) for f in all_files)

    before_grades = Counter(str(f["before_grade"]) for f in all_files)
    after_grades = Counter(str(f["after_grade"]) for f in all_files)
    fixed_rule_counts = Counter(rid for f in all_files for rid in f["fixed_rules"])

    fix_projection = {
        "n_files_evaluated": n_files,
        "n_files_changed": sum(1 for f in all_files if f["changed"]),
        "all_idempotent": all(bool(f["idempotent"]) for f in all_files),
        "before_mean_score": before_mean_score,
        "after_mean_score": after_mean_score,
        "mean_score_delta": round(after_mean_score - before_mean_score, 2),
        "before_grade_distribution": {g: int(before_grades.get(g, 0)) for g in ("A", "B", "C", "D", "F")},
        "after_grade_distribution": {g: int(after_grades.get(g, 0)) for g in ("A", "B", "C", "D", "F")},
        "before_total_chars": before_tot_chars,
        "after_total_chars": after_tot_chars,
        "total_chars_delta": after_tot_chars - before_tot_chars,
        "total_chars_saved_pct": (
            round(((before_tot_chars - after_tot_chars) / before_tot_chars) * 100.0, 2)
            if before_tot_chars > 0
            else 0.0
        ),
        "before_total_approx_tokens": before_tot_tok,
        "after_total_approx_tokens": after_tot_tok,
        "total_tokens_delta": after_tot_tok - before_tot_tok,
        "total_tokens_saved_pct": (
            round(((before_tot_tok - after_tot_tok) / before_tot_tok) * 100.0, 2)
            if before_tot_tok > 0
            else 0.0
        ),
        "before_total_findings": before_tot_findings,
        "after_total_findings": after_tot_findings,
        "findings_resolved": before_tot_findings - after_tot_findings,
        "fixed_rule_counts": dict(sorted(fixed_rule_counts.items())),
    }

    digest = {
        "schema_version": CORPUS_SCHEMA_VERSION,
        "tool": "agentmd-wild-corpus-audit",
        "version": __version__,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "n_repos_total": len(repo_results),
        "n_repos_ok": len(ok_repos),
        "n_repos_error": len(err_repos),
        "n_repos_with_instructions": len(with_instr),
        "n_multi_file_repos": len(multi_file_repos),
        "n_peer_drift_repos": len(peer_drift_repos),
        "n_files": n_files,
        "checklist_tax_rate": checklist_tax_rate,
        "missing_turn_budget_rate": missing_turn_budget_rate,
        "peer_file_drift_rate": peer_file_drift_rate,
        "rule_prevalence": rule_prevalence,
        "quantiles": {
            "file_chars": compute_quantiles(file_chars),
            "file_approx_tokens": compute_quantiles(file_tokens),
            "repo_total_chars": compute_quantiles(repo_chars),
            "repo_total_approx_tokens": compute_quantiles(repo_tokens),
        },
        "fix_projection": fix_projection,
        "repos": repo_results,
    }

    # Emit 3 publication-ready artifacts atomically.
    atomic_write_text(
        out_root / "wild_corpus_digest.json",
        json.dumps(digest, indent=2) + "\n",
        preserve_mode=False,
    )
    atomic_write_text(
        out_root / "wild_corpus_summary.md",
        render_wild_corpus_markdown(digest),
        preserve_mode=False,
    )
    _write_wild_corpus_csv(out_root / "wild_corpus_repos.csv", repo_results)
    return digest


def render_wild_corpus_markdown(digest: dict[str, Any]) -> str:
    """Render concise, publication-ready Markdown summary for the wild-corpus audit."""
    q = digest["quantiles"]
    fp = digest["fix_projection"]
    lines = [
        "# Wild-Corpus Instruction Audit Summary",
        "",
        f"- **Generated:** `{digest['generated_at']}` | **Tool:** `agentmd {digest['version']}`",
        "",
        "## Corpus Overview",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Repositories in manifest | {digest['n_repos_total']} |",
        f"| Repositories audited OK | {digest['n_repos_ok']} (errors: {digest['n_repos_error']}) |",
        f"| Repositories with instruction files | {digest['n_repos_with_instructions']} |",
        f"| Total instruction files | {digest['n_files']} |",
        f"| Checklist Tax rate (`AMD002`) | {digest['checklist_tax_rate']:.2f}% |",
        f"| Missing Turn Budget rate (`AMD007`) | {digest['missing_turn_budget_rate']:.2f}% |",
        f"| Peer-file drift rate (`>=2` files: {digest['n_peer_drift_repos']}/{digest['n_multi_file_repos']}) | {digest['peer_file_drift_rate']:.2f}% |",
        "",
        "## Size & Token Quantiles (Linear Interpolation)",
        "",
        "| Distribution | n | Min | P25 | Median | P75 | IQR | P90 | Max | Mean |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for label, key in (
        ("File chars", "file_chars"),
        ("File approx tokens", "file_approx_tokens"),
        ("Repo total chars", "repo_total_chars"),
        ("Repo total approx tokens", "repo_total_approx_tokens"),
    ):
        row = q[key]
        lines.append(
            f"| {label} | {row['n']} | {row['min']:.1f} | {row['p25']:.1f} | "
            f"{row['median']:.1f} | {row['p75']:.1f} | {row['iqr']:.1f} | "
            f"{row['p90']:.1f} | {row['max']:.1f} | {row['mean']:.1f} |"
        )

    lines.extend(
        [
            "",
            "## Rule Prevalence (`AMD001`–`AMD008`)",
            "",
            "| Rule | Repos Hit | % Repos (w/ instr) | Files Hit | % Files | Total Findings |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for rid in RULE_IDS:
        rp = digest["rule_prevalence"][rid]
        lines.append(
            f"| `{rid}` | {rp['repos_count']} | {rp['repos_pct']:.2f}% | "
            f"{rp['files_count']} | {rp['files_pct']:.2f}% | {rp['findings_total']} |"
        )

    lines.extend(
        [
            "",
            "## Counterfactual `agentmd fix --dry-run` Projected Lift",
            "",
            "| Metric | Before | After | Delta |",
            "| --- | ---: | ---: | ---: |",
            f"| Mean file lint score | {fp['before_mean_score']:.2f} | {fp['after_mean_score']:.2f} | {fp['mean_score_delta']:+.2f} |",
            f"| Total chars | {fp['before_total_chars']:,} | {fp['after_total_chars']:,} | {fp['total_chars_delta']:+,} ({fp['total_chars_saved_pct']:+.2f}% saved) |",
            f"| Total approx tokens | {fp['before_total_approx_tokens']:,} | {fp['after_total_approx_tokens']:,} | {fp['total_tokens_delta']:+,} ({fp['total_tokens_saved_pct']:+.2f}% saved) |",
            f"| Total findings | {fp['before_total_findings']} | {fp['after_total_findings']} | {-fp['findings_resolved']:+d} |",
            "",
            f"- **Files changed:** {fp['n_files_changed']}/{fp['n_files_evaluated']} | **All idempotent:** `{fp['all_idempotent']}`",
            f"- **Before grades:** {fp['before_grade_distribution']} | **After grades:** {fp['after_grade_distribution']}",
            "",
            "## Per-Repository Breakdown",
            "",
            "| Repo | Category | Status | Files | Chars | Score (Before -> After) | Rules | Peer Drift |",
            "| --- | --- | --- | ---: | ---: | --- | --- | :---: |",
        ]
    )
    for r in digest["repos"]:
        b_sc = f"{r['before_score']} ({r['before_grade']})" if r["before_score"] is not None else "N/A"
        a_sc = f"{r['after_score']} ({r['after_grade']})" if r["after_score"] is not None else "N/A"
        rules_str = ", ".join(r["rules_triggered"]) or "none"
        drift_str = "yes" if r["peer_file_drift"] else "no"
        lines.append(
            f"| `{r['id']}` | {r['category']} | `{r['status']}` | {r['n_files']} | "
            f"{r['total_chars']:,} | {b_sc} -> {a_sc} | {rules_str} | {drift_str} |"
        )

    return "\n".join(lines) + "\n"


def _write_wild_corpus_csv(csv_path: Path, repos: list[dict[str, Any]]) -> None:
    fieldnames = [
        "id",
        "category",
        "status",
        "error",
        "n_files",
        "has_instructions",
        "total_chars",
        "approx_tokens",
        "before_score",
        "before_grade",
        "before_tax_risk",
        "before_findings",
        "after_chars",
        "after_approx_tokens",
        "after_score",
        "after_grade",
        "after_findings",
        "chars_delta",
        "tokens_delta",
        "score_delta",
        "peer_file_drift",
        "manual_review_count",
        "rules_triggered",
        "fixed_rules",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for r in repos:
        writer.writerow(
            {
                "id": r["id"],
                "category": r["category"],
                "status": r["status"],
                "error": r["error"] or "",
                "n_files": r["n_files"],
                "has_instructions": r["has_instructions"],
                "total_chars": r["total_chars"],
                "approx_tokens": r["approx_tokens"],
                "before_score": "" if r["before_score"] is None else r["before_score"],
                "before_grade": r["before_grade"],
                "before_tax_risk": r["before_tax_risk"],
                "before_findings": r["before_findings"],
                "after_chars": r["after_chars"],
                "after_approx_tokens": r["after_approx_tokens"],
                "after_score": "" if r["after_score"] is None else r["after_score"],
                "after_grade": r["after_grade"],
                "after_findings": r["after_findings"],
                "chars_delta": r["chars_delta"],
                "tokens_delta": r["tokens_delta"],
                "score_delta": r["score_delta"],
                "peer_file_drift": r["peer_file_drift"],
                "manual_review_count": r["manual_review_count"],
                "rules_triggered": ";".join(r["rules_triggered"]),
                "fixed_rules": ";".join(r["fixed_rules"]),
            }
        )
    atomic_write_text(csv_path, buf.getvalue(), preserve_mode=False)


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="audit_wild_corpus.py",
        description="Reproducible zero-LLM-token wild-corpus audit engine for real-world agent instruction files.",
    )
    parser.add_argument("--manifest", required=True, help="Path to corpus manifest JSON.")
    parser.add_argument("--out-dir", required=True, help="Directory for wild_corpus_digest.json, summary.md, and repos.csv.")
    parser.add_argument("--fetch-github", action="store_true", default=False, help="Fetch remote repo instruction files via read-only `gh api` (shell=False, no git clone).")
    parser.add_argument("--cache-dir", default=None, help="Cache directory for fetched GitHub files (default: <out-dir>/cache).")
    parser.add_argument("--delay-ms", type=int, default=250, help="Polite delay in milliseconds between remote GitHub API requests (default: 250).")
    parser.add_argument("--skip-existing", action="store_true", default=False, help="Skip re-fetching repos already cached in --cache-dir.")
    parser.add_argument("--timeout", type=int, default=30, help="Per-request timeout in seconds for `gh api` calls (default: 30).")
    parser.add_argument("--max-repos", type=int, default=None, help="Optional limit on number of manifest entries to audit.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    digest = run_wild_corpus_audit(
        Path(args.manifest),
        out_dir=Path(args.out_dir),
        fetch_github=args.fetch_github,
        cache_dir=Path(args.cache_dir) if args.cache_dir else None,
        delay_ms=max(0, int(args.delay_ms)),
        skip_existing=args.skip_existing,
        timeout=max(5, int(args.timeout)),
        max_repos=args.max_repos,
    )
    print(
        f"Audited {digest['n_repos_ok']}/{digest['n_repos_total']} repos "
        f"({digest['n_repos_with_instructions']} with instructions, {digest['n_files']} files) -> {args.out_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
