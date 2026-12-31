"""Markdown section parser, Checklist-Tax auditor, causal pruner, and bounded compiler."""

from __future__ import annotations

import difflib
import json
import re
import tempfile
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from rsilab.drivers import Driver
from rsilab.evolver import parse_meta_patch
from rsilab.gate import (
    assert_prior_rounds_train_only,
    assert_train_only,
    build_costliest_tasks,
)
from rsilab.harness import MAX_PROMPT_CHARS
from rsilab.models import AttemptResult
from rsilab.report import mean_score_by_task, overall_mean, per_task_metric_vectors
from rsilab.repo_tasks import (
    DEFAULT_SEED_MARKDOWN,
    RepoManifest,
    RepoTask,
    build_repo_harness_snapshot,
    evaluate_repo_tasks,
)
from rsilab.stats import (
    bootstrap_ci,
    cliffs_delta,
    holm_bonferroni,
    paired_bootstrap_diff_ci,
    paired_permutation_pvalue,
)

# Documented Checklist Tax classification thresholds.
ACCURACY_WIN_PP = 2.0
ACCURACY_REGRESSION_PP = -2.0
TAX_THRESHOLD_PCT = 10.0
EFFICIENCY_WIN_PCT = -10.0
PRUNE_TAX_SAVINGS_PCT = 5.0
EFFICIENCY_KEEP_THRESHOLD_PCT = 20.0

_FENCE_OPEN_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")
_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)\s*$")

_PACKS_DIR = Path(__file__).resolve().parent / "packs"
PACK_DESCRIPTIONS: dict[str, str] = {
    "turn-budget-core": "Universal 4-6 turn execution protocol (parallel intake, batched edits, stop-when-green)",
    "turn-budget-claude": "Drop-in CLAUDE.md turn-budget protocol tailored for Claude Code tool patterns",
    "turn-budget-agents": "Drop-in AGENTS.md turn-budget protocol for Codex, OpenCode, Antigravity, Gemini CLI",
}


# ---------------------------------------------------------------------------
# Drop-in Turn-Budget Packs
# ---------------------------------------------------------------------------

def list_packs() -> list[dict[str, Any]]:
    """List available built-in turn-budget Markdown packs."""
    packs: list[dict[str, Any]] = []
    if not _PACKS_DIR.is_dir():
        return packs
    for md_file in sorted(_PACKS_DIR.glob("*.md")):
        name = md_file.stem
        size = md_file.stat().st_size
        packs.append(
            {
                "name": name,
                "filename": md_file.name,
                "bytes": size,
                "description": PACK_DESCRIPTIONS.get(name, "Built-in agentmd protocol pack"),
            }
        )
    return packs


def load_pack(name: str) -> str:
    """Load the Markdown contents of a built-in pack by name."""
    cleaned = (name or "").strip()
    if cleaned.endswith(".md"):
        cleaned = cleaned[:-3]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", cleaned):
        raise ValueError(f"Invalid pack name: {name!r}")
    pack_path = _PACKS_DIR / f"{cleaned}.md"
    if not pack_path.is_file():
        available = [p["name"] for p in list_packs()]
        raise FileNotFoundError(
            f"Pack '{cleaned}' not found; available packs: {', '.join(available)}"
        )
    return pack_path.read_text(encoding="utf-8")


def export_pack(name: str, out_path: Path, *, force: bool = False) -> Path:
    """Export a built-in pack to out_path, refusing accidental overwrite unless force=True."""
    content = load_pack(name)
    dest = out_path.resolve()
    if dest.exists() and not force:
        raise FileExistsError(
            f"Refusing to overwrite existing file '{dest}'; pass --force to overwrite"
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content, encoding="utf-8")
    return dest


# ---------------------------------------------------------------------------
# Fenced-Code-Block-Aware Markdown Section Parser
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class MarkdownSection:
    """Single parsed section of an AGENTS.md / CLAUDE.md document."""

    slug: str
    heading: str
    level: int
    content: str
    is_preamble: bool = False
    char_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _ascii_slug(text: str, max_len: int = 32) -> str:
    raw = re.sub(r"^#{1,6}\s*", "", text or "").strip().lower()
    raw = raw.encode("ascii", errors="ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "_", raw).strip("_")
    return (slug[:max_len].strip("_") or "section")


def _scan_heading_lines(lines: list[str]) -> list[tuple[int, int, str]]:
    """Return list of (line_idx, level, heading_text) for Markdown headings OUTSIDE code fences."""
    headings: list[tuple[int, int, str]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    for idx, line in enumerate(lines):
        stripped_nl = line.rstrip("\r\n")
        if not in_fence:
            m_open = _FENCE_OPEN_RE.match(stripped_nl)
            if m_open:
                marker = m_open.group(1)
                fence_char = marker[0]
                fence_len = len(marker)
                # Note: backtick info strings cannot contain backticks per CommonMark,
                # so inline triple-backtick on one line doesn't open a block fence.
                rest = stripped_nl[m_open.end() :]
                if not (fence_char == "`" and "`" in rest):
                    in_fence = True
                    continue
            m_head = _HEADING_RE.match(stripped_nl)
            if m_head:
                level = len(m_head.group(1))
                headings.append((idx, level, m_head.group(2).strip()))
        else:
            close_pat = re.compile(rf"^[ \t]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$")
            if close_pat.match(stripped_nl):
                in_fence = False
                fence_char = ""
                fence_len = 0

    return headings


def _split_paragraphs_fence_aware(lines: list[str]) -> list[tuple[int, int]]:
    """Fallback paragraph splitter that keeps fenced code blocks intact."""
    if not lines:
        return []
    blocks: list[tuple[int, int]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    start = 0
    seen_non_blank = False

    for idx, line in enumerate(lines):
        stripped_nl = line.rstrip("\r\n")
        if not in_fence:
            m_open = _FENCE_OPEN_RE.match(stripped_nl)
            if m_open:
                marker = m_open.group(1)
                rest = stripped_nl[m_open.end() :]
                if not (marker[0] == "`" and "`" in rest):
                    if seen_non_blank and idx > start and lines[idx - 1].strip() == "":
                        blocks.append((start, idx))
                        start = idx
                    in_fence = True
                    fence_char = marker[0]
                    fence_len = len(marker)
                    seen_non_blank = True
                    continue
            if stripped_nl.strip() == "":
                if seen_non_blank:
                    # Wait until the next non-blank line to start a new block so trailing blank lines stay attached.
                    pass
            else:
                if seen_non_blank and idx > start and lines[idx - 1].strip() == "":
                    blocks.append((start, idx))
                    start = idx
                seen_non_blank = True
        else:
            close_pat = re.compile(rf"^[ \t]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$")
            if close_pat.match(stripped_nl):
                in_fence = False
                fence_char = ""
                fence_len = 0

    if start < len(lines):
        blocks.append((start, len(lines)))
    return blocks


def parse_markdown_sections(text: str) -> list[MarkdownSection]:
    """Parse Markdown into deterministic fence-aware sections with exact round-trip fidelity."""
    if not text:
        return []

    lines = text.splitlines(keepends=True)
    all_headings = _scan_heading_lines(lines)

    # Prefer `## ` headings; fall back to `# `, then `### `, then paragraph blocks.
    chosen: list[tuple[int, int, str]] = []
    for target_level in (2, 1, 3):
        matches = [h for h in all_headings if h[1] == target_level]
        if matches:
            chosen = matches
            break

    sections: list[MarkdownSection] = []
    used_slugs: set[str] = set()

    def _unique_slug(candidate: str) -> str:
        slug = candidate
        n = 2
        while slug in used_slugs:
            slug = f"{candidate}_{n}"
            n += 1
        used_slugs.add(slug)
        return slug

    if chosen:
        first_idx = chosen[0][0]
        if first_idx > 0:
            pre_content = "".join(lines[:first_idx])
            sections.append(
                MarkdownSection(
                    slug=_unique_slug("s00_preamble"),
                    heading="preamble",
                    level=0,
                    content=pre_content,
                    is_preamble=True,
                    char_count=len(pre_content),
                )
            )
        for sec_num, (start_idx, level, heading_text) in enumerate(chosen, start=1):
            end_idx = chosen[sec_num][0] if sec_num < len(chosen) else len(lines)
            content = "".join(lines[start_idx:end_idx])
            slug = _unique_slug(f"s{sec_num:02d}_{_ascii_slug(heading_text)}")
            sections.append(
                MarkdownSection(
                    slug=slug,
                    heading=heading_text,
                    level=level,
                    content=content,
                    is_preamble=False,
                    char_count=len(content),
                )
            )
        return sections

    # No headings found outside fences: split by paragraph blocks.
    para_spans = _split_paragraphs_fence_aware(lines)
    for sec_num, (start_idx, end_idx) in enumerate(para_spans, start=1):
        content = "".join(lines[start_idx:end_idx])
        first_non_empty = next(
            (ln.strip() for ln in lines[start_idx:end_idx] if ln.strip()),
            f"block_{sec_num}",
        )
        slug = _unique_slug(f"s{sec_num:02d}_{_ascii_slug(first_non_empty)}")
        sections.append(
            MarkdownSection(
                slug=slug,
                heading=first_non_empty[:60],
                level=0,
                content=content,
                is_preamble=False,
                char_count=len(content),
            )
        )
    return sections


def reassemble_sections(blocks: Sequence[MarkdownSection]) -> str:
    """Reassemble MarkdownSection blocks into a single Markdown string with exact round-trip preservation."""
    return "".join(b.content for b in blocks)


# ---------------------------------------------------------------------------
# Statistical Helpers & Checklist Tax Verdict
# ---------------------------------------------------------------------------

def _pct_delta(new_val: float, base_val: float) -> float:
    if base_val <= 0.0:
        return 0.0
    return round(((new_val - base_val) / base_val) * 100.0, 2)


def _ci_width(ci: dict[str, float]) -> float:
    return max(0.0, float(ci["ci_high"]) - float(ci["ci_low"]))


def _ci_width_reduction_pct(new_ci: dict[str, float], base_ci: dict[str, float]) -> float:
    base_w = _ci_width(base_ci)
    if base_w <= 1e-12:
        return 0.0
    new_w = _ci_width(new_ci)
    return round(((base_w - new_w) / base_w) * 100.0, 2)


def _summarize_variant(
    name: str,
    markdown_text: str,
    results: list[AttemptResult],
    task_ids: list[str],
) -> dict[str, Any]:
    tokens_available = bool(results) and all(r.tokens_available for r in results)
    vec = per_task_metric_vectors(results, task_ids)
    acc_ci = bootstrap_ci(vec["accuracy"])
    dur_ci = bootstrap_ci(vec["duration_seconds"])
    tok_ci = bootstrap_ci(vec["total_tokens"]) if tokens_available else None

    total_tokens = sum(r.total_tokens for r in results) if tokens_available else None
    total_dur = round(sum(r.duration_seconds for r in results), 4)
    costs = [r.cost_usd for r in results if r.cost_usd is not None]
    total_cost = round(sum(costs), 6) if costs else None

    return {
        "name": name,
        "char_count": len(markdown_text),
        "tokens_available": tokens_available,
        "mean_score": overall_mean(results),
        "per_task_scores": mean_score_by_task(results),
        "total_tokens": total_tokens,
        "total_duration_seconds": total_dur,
        "total_cost_usd": total_cost,
        "attempts": len(results),
        "passed_attempts": sum(1 for r in results if r.passed),
        "ci": {
            "accuracy": acc_ci,
            "total_tokens": tok_ci,
            "duration_seconds": dur_ci,
        },
        "_vectors": vec,
    }


def _compare_variants(
    cand: dict[str, Any],
    base: dict[str, Any],
) -> dict[str, Any]:
    c_vec = cand["_vectors"]
    b_vec = base["_vectors"]
    both_tokens = bool(cand["tokens_available"] and base["tokens_available"])

    acc_delta_pp = round((cand["mean_score"] - base["mean_score"]) * 100.0, 2)
    dur_delta_pct = _pct_delta(cand["total_duration_seconds"], base["total_duration_seconds"])
    tok_delta_pct = (
        _pct_delta(float(cand["total_tokens"]), float(base["total_tokens"]))
        if both_tokens and cand["total_tokens"] is not None and base["total_tokens"] is not None
        else None
    )

    acc_p = paired_permutation_pvalue(c_vec["accuracy"], b_vec["accuracy"])
    dur_p = paired_permutation_pvalue(c_vec["duration_seconds"], b_vec["duration_seconds"])
    dur_ci_red = _ci_width_reduction_pct(cand["ci"]["duration_seconds"], base["ci"]["duration_seconds"])

    tok_block: dict[str, Any] | None = None
    tok_ci_red: float | None = None
    if both_tokens:
        tok_p = paired_permutation_pvalue(c_vec["total_tokens"], b_vec["total_tokens"])
        tok_ci_red = _ci_width_reduction_pct(cand["ci"]["total_tokens"], base["ci"]["total_tokens"])
        tok_block = {
            "diff_ci": paired_bootstrap_diff_ci(c_vec["total_tokens"], b_vec["total_tokens"]),
            "p_value": tok_p,
            "p_holm": tok_p,
            "cliffs_delta": cliffs_delta(c_vec["total_tokens"], b_vec["total_tokens"]),
            "ci_width_reduction_pct": tok_ci_red,
        }

    regressed = [
        tid
        for tid, b_score in sorted(base["per_task_scores"].items())
        if b_score >= 1.0 and cand["per_task_scores"].get(tid, 0.0) < 1.0
    ]
    improved = [
        tid
        for tid, c_score in sorted(cand["per_task_scores"].items())
        if c_score > base["per_task_scores"].get(tid, 0.0)
    ]

    return {
        "tokens_available": both_tokens,
        "accuracy_delta_pp": acc_delta_pp,
        "token_delta_pct": tok_delta_pct,
        "duration_delta_pct": dur_delta_pct,
        "token_ci_width_reduction_pct": tok_ci_red,
        "duration_ci_width_reduction_pct": dur_ci_red,
        "improved_tasks": improved,
        "regressed_tasks": regressed,
        "accuracy": {
            "diff_ci": paired_bootstrap_diff_ci(c_vec["accuracy"], b_vec["accuracy"]),
            "p_value": acc_p,
            "p_holm": acc_p,
            "cliffs_delta": cliffs_delta(c_vec["accuracy"], b_vec["accuracy"]),
        },
        "total_tokens": tok_block,
        "duration_seconds": {
            "diff_ci": paired_bootstrap_diff_ci(c_vec["duration_seconds"], b_vec["duration_seconds"]),
            "p_value": dur_p,
            "p_holm": dur_p,
            "cliffs_delta": cliffs_delta(c_vec["duration_seconds"], b_vec["duration_seconds"]),
            "ci_width_reduction_pct": dur_ci_red,
        },
    }


def classify_checklist_tax_verdict(comparison: dict[str, Any]) -> tuple[str, str]:
    """Classify Checklist Tax verdict for `current` vs `seed` using documented thresholds."""
    acc_pp = float(comparison["accuracy_delta_pp"])
    tok_pct = comparison.get("token_delta_pct")
    dur_pct = float(comparison["duration_delta_pct"])
    regressed = comparison.get("regressed_tasks") or []

    if acc_pp <= ACCURACY_REGRESSION_PP or (len(regressed) > 0 and acc_pp < 0.0):
        return (
            "REGRESSION",
            f"Accuracy dropped {acc_pp:+.2f}pp (regressed tasks: {', '.join(regressed) or 'none'}).",
        )
    if acc_pp >= ACCURACY_WIN_PP:
        return (
            "WIN",
            f"Accuracy improved {acc_pp:+.2f}pp vs seed baseline.",
        )

    token_tax = tok_pct is not None and float(tok_pct) >= TAX_THRESHOLD_PCT
    latency_tax = dur_pct >= TAX_THRESHOLD_PCT
    token_win = tok_pct is not None and float(tok_pct) <= EFFICIENCY_WIN_PCT
    latency_win = dur_pct <= EFFICIENCY_WIN_PCT

    if token_tax and latency_tax:
        return (
            "DOUBLE_TAX",
            f"Flat accuracy ({acc_pp:+.2f}pp) with +{tok_pct:.1f}% tokens and +{dur_pct:.1f}% latency (Checklist Tax).",
        )
    if token_tax:
        return (
            "TOKEN_TAX",
            f"Flat accuracy ({acc_pp:+.2f}pp) with +{tok_pct:.1f}% token overhead.",
        )
    if latency_tax:
        return (
            "LATENCY_TAX",
            f"Flat accuracy ({acc_pp:+.2f}pp) with +{dur_pct:.1f}% duration overhead.",
        )
    if token_win or latency_win:
        tok_str = f"{tok_pct:+.1f}% tokens" if tok_pct is not None else "tokens n/a"
        return (
            "WIN",
            f"Maintained accuracy ({acc_pp:+.2f}pp) while improving efficiency ({tok_str}, {dur_pct:+.1f}% duration).",
        )
    return (
        "NEUTRAL",
        f"No material accuracy ({acc_pp:+.2f}pp) or efficiency change within +/-{TAX_THRESHOLD_PCT:.0f}% threshold.",
    )


def _strip_internal_vectors(variants_map: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    cleaned: dict[str, dict[str, Any]] = {}
    for k, v in variants_map.items():
        cleaned[k] = {fk: fv for fk, fv in v.items() if not fk.startswith("_")}
    return cleaned


# ---------------------------------------------------------------------------
# Audit (`agentmd audit`)
# ---------------------------------------------------------------------------

def render_audit_markdown(report: dict[str, Any]) -> str:
    """Render audit report as Markdown."""
    verdict = report["verdict"]
    variants = report["variants"]
    comps = report["comparisons"]
    cur_vs_seed = comps["current_vs_seed"]

    lines = [
        f"# agentmd Audit Report: `{report['target_file']}`",
        "",
        f"**Verdict:** `{verdict['label']}` — {verdict['reason']}",
        "",
        "## Configuration",
        f"- **Created:** `{report['created_at']}`",
        f"- **Driver:** `{report['driver']}` | **Model:** `{report['model'] or '(default)'}`",
        f"- **Split:** `{report['split']}` | **Tasks:** `{report['n_tasks']}` | **Repeats:** `{report['repeats']}` | **Parallel:** `{report['parallel']}`",
        f"- **Tokens Telemetry Available:** `{report['tokens_available']}`",
        "",
        "## Variant Summary (Per-Task Collapsed Means, 95% Bootstrap CI)",
        "",
        "| Variant | Chars | Accuracy (95% CI) | Tokens/Task (95% CI) | Duration s/Task (95% CI) |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]

    for key, row in variants.items():
        acc_ci = row["ci"]["accuracy"]
        tok_ci = row["ci"]["total_tokens"]
        dur_ci = row["ci"]["duration_seconds"]
        acc_s = f"{acc_ci['mean'] * 100:.1f}% [{acc_ci['ci_low'] * 100:.1f}%, {acc_ci['ci_high'] * 100:.1f}%]"
        tok_s = (
            f"{tok_ci['mean']:,.0f} [{tok_ci['ci_low']:,.0f}, {tok_ci['ci_high']:,.0f}]"
            if tok_ci is not None
            else "n/a"
        )
        dur_s = f"{dur_ci['mean']:.3f} [{dur_ci['ci_low']:.3f}, {dur_ci['ci_high']:.3f}]"
        lines.append(f"| `{key}` | {row['char_count']:,} | {acc_s} | {tok_s} | {dur_s} |")

    lines.extend(
        [
            "",
            "## Paired Statistical Comparisons",
            "",
            "| Comparison | Accuracy Diff (p, p_holm, Cliff's d) | Token Delta % (CI Width Red %, p_holm) | Duration Delta % (CI Width Red %, p_holm) |",
            "| --- | --- | --- | --- |",
        ]
    )
    for cname, comp in comps.items():
        acc_m = comp["accuracy"]
        dur_m = comp["duration_seconds"]
        tok_m = comp.get("total_tokens")
        acc_col = (
            f"{comp['accuracy_delta_pp']:+.1f}pp "
            f"(p={acc_m['p_value']:.4f}, p_holm={acc_m['p_holm']:.4f}, d={acc_m['cliffs_delta']:+.2f})"
        )
        if tok_m is not None and comp["token_delta_pct"] is not None:
            tok_col = (
                f"{comp['token_delta_pct']:+.1f}% "
                f"(CI red {comp['token_ci_width_reduction_pct']:+.1f}%, p_holm={tok_m['p_holm']:.4f})"
            )
        else:
            tok_col = "n/a (telemetry unavailable)"
        dur_col = (
            f"{comp['duration_delta_pct']:+.1f}% "
            f"(CI red {comp['duration_ci_width_reduction_pct']:+.1f}%, p_holm={dur_m['p_holm']:.4f})"
        )
        lines.append(f"| `{cname}` | {acc_col} | {tok_col} | {dur_col} |")

    lines.extend(
        [
            "",
            "## Thresholds Used",
            f"- `WIN`: accuracy lift >= `+{ACCURACY_WIN_PP:.1f}pp`, or flat accuracy with tokens/duration <= `{EFFICIENCY_WIN_PCT:.0f}%`.",
            f"- `TOKEN_TAX` / `LATENCY_TAX` / `DOUBLE_TAX`: flat accuracy with >= `+{TAX_THRESHOLD_PCT:.0f}%` token and/or duration overhead.",
            f"- `REGRESSION`: accuracy drop <= `{ACCURACY_REGRESSION_PP:.1f}pp` or regression on previously passing tasks.",
            f"- `current_vs_seed` regressed tasks: `{', '.join(cur_vs_seed['regressed_tasks']) or 'none'}`",
            "",
        ]
    )
    return "\n".join(lines)


def format_audit_terminal(report: dict[str, Any]) -> str:
    """Render concise terminal summary for `agentmd audit`."""
    v = report["verdict"]
    comp = report["comparisons"]["current_vs_seed"]
    tok_s = (
        f"{comp['token_delta_pct']:+.1f}% (CI width red {comp['token_ci_width_reduction_pct']:+.1f}%)"
        if comp["token_delta_pct"] is not None
        else "n/a (tokens unavailable)"
    )
    lines = [
        f"agentmd audit | target={report['target_file']} | driver={report['driver']} | tasks={report['n_tasks']} x {report['repeats']}",
        f"Verdict: {v['label']} — {v['reason']}",
        f"  current vs seed: acc {comp['accuracy_delta_pp']:+.1f}pp (p={comp['accuracy']['p_value']:.4f}) | tokens {tok_s} | dur {comp['duration_delta_pct']:+.1f}% (CI width red {comp['duration_ci_width_reduction_pct']:+.1f}%)",
    ]
    if "turn_budget_vs_current" in report["comparisons"]:
        tb = report["comparisons"]["turn_budget_vs_current"]
        tb_tok = (
            f"{tb['token_delta_pct']:+.1f}%"
            if tb["token_delta_pct"] is not None
            else "n/a"
        )
        lines.append(
            f"  turn_budget vs current: acc {tb['accuracy_delta_pp']:+.1f}pp | tokens {tb_tok} | dur {tb['duration_delta_pct']:+.1f}%"
        )
    return "\n".join(lines)


def run_audit(
    *,
    manifest: RepoManifest,
    driver: Driver,
    model: str,
    out_dir: Path,
    split: str = "all",
    repeats: int = 1,
    parallel: int = 1,
    timeout_override: int | None = None,
    compare_turn_budget: bool = False,
    turn_budget_pack: str = "turn-budget-core",
    current_markdown: str | None = None,
    seed_markdown: str = DEFAULT_SEED_MARKDOWN,
) -> dict[str, Any]:
    """Run paired task-level Checklist-Tax audit (`seed` vs `current`, optional `turn_budget`)."""
    tasks = manifest.tasks_for_split(split)
    if not tasks:
        raise ValueError(f"No tasks found for split '{split}' in {manifest.manifest_path}")
    task_ids = [t.id for t in tasks]

    if current_markdown is None:
        target_path = manifest.repo_path / Path(*PurePosixPath(manifest.target_file).parts)
        if not target_path.is_file():
            raise FileNotFoundError(
                f"Target instruction file '{manifest.target_file}' not found in {manifest.repo_path}"
            )
        current_markdown = target_path.read_text(encoding="utf-8")

    out_path = out_dir.resolve()
    out_path.mkdir(parents=True, exist_ok=True)

    variant_texts: dict[str, str] = {
        "seed": seed_markdown,
        "current": current_markdown,
    }
    if compare_turn_budget:
        variant_texts["turn_budget"] = load_pack(turn_budget_pack)

    raw_results: dict[str, list[AttemptResult]] = {}
    variants_summary: dict[str, dict[str, Any]] = {}
    for vname, md_text in variant_texts.items():
        res = evaluate_repo_tasks(
            manifest=manifest,
            tasks=tasks,
            candidate_markdown=md_text,
            harness_name=vname,
            driver=driver,
            model=model,
            repeats=repeats,
            parallel=parallel,
            timeout_override=timeout_override,
        )
        raw_results[vname] = res
        variants_summary[vname] = _summarize_variant(vname, md_text, res, task_ids)

    comparisons: dict[str, dict[str, Any]] = {
        "current_vs_seed": _compare_variants(variants_summary["current"], variants_summary["seed"]),
    }
    if compare_turn_budget:
        comparisons["turn_budget_vs_seed"] = _compare_variants(
            variants_summary["turn_budget"], variants_summary["seed"]
        )
        comparisons["turn_budget_vs_current"] = _compare_variants(
            variants_summary["turn_budget"], variants_summary["current"]
        )

    # Apply Holm-Bonferroni FWER adjustment across all computed comparisons per metric.
    comp_keys = list(comparisons.keys())
    for metric in ("accuracy", "duration_seconds"):
        raw_ps = [float(comparisons[k][metric]["p_value"]) for k in comp_keys]
        adj_ps = holm_bonferroni(raw_ps)
        for k, adj in zip(comp_keys, adj_ps):
            comparisons[k][metric]["p_holm"] = adj
    tok_keys = [k for k in comp_keys if comparisons[k].get("total_tokens") is not None]
    if tok_keys:
        raw_ps = [float(comparisons[k]["total_tokens"]["p_value"]) for k in tok_keys]
        adj_ps = holm_bonferroni(raw_ps)
        for k, adj in zip(tok_keys, adj_ps):
            comparisons[k]["total_tokens"]["p_holm"] = adj

    verdict_label, verdict_reason = classify_checklist_tax_verdict(comparisons["current_vs_seed"])

    report: dict[str, Any] = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "target_file": manifest.target_file,
        "driver": driver.name,
        "model": model,
        "split": split,
        "n_tasks": len(tasks),
        "task_ids": task_ids,
        "repeats": repeats,
        "parallel": parallel,
        "tokens_available": all(v["tokens_available"] for v in variants_summary.values()),
        "verdict": {
            "label": verdict_label,
            "reason": verdict_reason,
        },
        "variants": _strip_internal_vectors(variants_summary),
        "comparisons": comparisons,
    }

    (out_path / "raw_results.json").write_text(
        json.dumps(
            {k: [r.to_dict() for r in v] for k, v in raw_results.items()},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (out_path / "audit_report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (out_path / "audit_report.md").write_text(
        render_audit_markdown(report),
        encoding="utf-8",
    )
    return report


# ---------------------------------------------------------------------------
# Causal Section Pruner (`agentmd prune`)
# ---------------------------------------------------------------------------

def _unified_diff_markdown(old_md: str, new_md: str, label: str) -> str:
    return "".join(
        difflib.unified_diff(
            old_md.splitlines(keepends=True),
            new_md.splitlines(keepends=True),
            fromfile=f"a/{label}",
            tofile=f"b/{label}",
            lineterm="\n",
        )
    )


def render_prune_markdown(report: dict[str, Any]) -> str:
    """Render causal pruning report as Markdown."""
    conf = report["confirmation"]
    eff_thresh = float(report.get("efficiency_keep_threshold_pct", EFFICIENCY_KEEP_THRESHOLD_PCT))
    lines = [
        f"# agentmd Causal Prune Report: `{report['target_file']}`",
        "",
        "## Overview",
        f"- **Created:** `{report['created_at']}`",
        f"- **Strategy:** `{report['strategy']}` | **Driver:** `{report['driver']}` | **Model:** `{report['model'] or '(default)'}`",
        f"- **Tasks:** `{report['n_tasks']}` (`split={report['split']}`) | **Repeats:** `{report['repeats']}`",
        f"- **Efficiency Keep Threshold:** `+{eff_thresh:.1f}%`",
        f"- **Chars:** `{report['original_chars']:,}` -> `{report['final_chars']:,}` (`{report['char_reduction_pct']:+.1f}%`)",
        f"- **Confirmation Pass:** `{'PASS' if conf['passed'] else 'FALLBACK_TO_FULL'}` (interaction_fallback=`{report['interaction_fallback']}`, restores=`{len(report['restore_history'])}`)",
        f"- **In-Place Applied:** `{report['in_place_written']}`",
        "",
        "## Section Classification",
        "",
        "| Slug | Heading | Chars | Label | Final Status | Acc Effect (pp) | Token Effect (%) | Dur Effect (%) |",
        "| --- | --- | ---: | --- | --- | ---: | ---: | ---: |",
    ]
    for sec in report["sections"]:
        tok_eff = (
            f"{sec['token_effect_pct']:+.1f}%"
            if sec.get("token_effect_pct") is not None
            else "n/a"
        )
        lines.append(
            f"| `{sec['slug']}` | {sec['heading'][:40]} | {sec['char_count']:,} | "
            f"`{sec['classification']}` | `{sec['final_status']}` | "
            f"{sec['accuracy_effect_pp']:+.1f}pp | {tok_eff} | {sec['duration_effect_pct']:+.1f}% |"
        )

    if report["restore_history"]:
        lines.extend(["", "## Greedy Interaction Restore History", ""])
        for step in report["restore_history"]:
            eff_note = (
                f", efficiency_regressed=`{step['efficiency_regressed']}`"
                if "efficiency_regressed" in step
                else ""
            )
            lines.append(
                f"- **Restore #{step['iteration']}:** restored `{step['restored_slug']}` -> "
                f"mean `{step['mean_score'] * 100:.1f}%`, regressed `{step['regressed_tasks'] or 'none'}`{eff_note}"
            )

    tok_delta_s = (
        f"{conf['token_delta_pct']:+.1f}%"
        if conf.get("token_delta_pct") is not None
        else "n/a"
    )
    dur_delta_s = (
        f"{conf['duration_delta_pct']:+.1f}%"
        if conf.get("duration_delta_pct") is not None
        else "n/a"
    )
    eff_reg = bool(conf.get("efficiency_regressed", False))
    eff_reason = str(conf.get("efficiency_reason") or "none")
    lines.extend(
        [
            "",
            "## Confirmation Pass vs Full",
            f"- **Full Mean:** `{report['full_baseline']['mean_score'] * 100:.1f}%` | **Final Mean:** `{conf['mean_score'] * 100:.1f}%`",
            f"- **Regressed Tasks:** `{', '.join(conf['regressed_tasks']) or 'none'}`",
            f"- **Efficiency Delta vs Full:** tokens `{tok_delta_s}`, duration `{dur_delta_s}` | **Efficiency Regressed:** `{eff_reg}` (`{eff_reason}`)",
            "",
        ]
    )
    return "\n".join(lines)


def format_prune_terminal(report: dict[str, Any]) -> str:
    """Render concise terminal summary for `agentmd prune`."""
    conf = report["confirmation"]
    kept_n = sum(1 for s in report["sections"] if s["final_status"] in {"kept", "restored"})
    pruned_n = sum(1 for s in report["sections"] if s["final_status"] == "pruned")
    eff_note = (
        f", efficiency_regressed={conf.get('efficiency_regressed', False)}"
        + (f" ({conf['efficiency_reason']})" if conf.get("efficiency_reason") else "")
    )
    return (
        f"agentmd prune ({report['strategy']}) | {report['target_file']} | "
        f"sections kept={kept_n}, pruned={pruned_n} | chars {report['original_chars']} -> {report['final_chars']} ({report['char_reduction_pct']:+.1f}%)\n"
        f"  confirmation: {'PASS' if conf['passed'] else 'FALLBACK'} "
        f"(full={report['full_baseline']['mean_score'] * 100:.1f}%, final={conf['mean_score'] * 100:.1f}%, "
        f"restores={len(report['restore_history'])}, interaction_fallback={report['interaction_fallback']}, "
        f"in_place_written={report['in_place_written']}{eff_note})"
    )


def run_prune(
    *,
    manifest: RepoManifest,
    driver: Driver,
    model: str,
    out_dir: Path,
    strategy: str = "leave-one-out",
    keep_sections: Sequence[str] = (),
    max_restore: int = 2,
    efficiency_keep_threshold_pct: float = EFFICIENCY_KEEP_THRESHOLD_PCT,
    in_place: bool = False,
    out_md_path: Path | None = None,
    split: str = "train",
    repeats: int = 1,
    parallel: int = 1,
    timeout_override: int | None = None,
    source_markdown: str | None = None,
    source_file_path: Path | None = None,
) -> dict[str, Any]:
    """Run causal section pruning with mandatory Zero-Regression & efficiency parity confirmation."""
    if strategy not in {"leave-one-out", "single-section"}:
        raise ValueError(f"Invalid prune strategy '{strategy}'; expected 'leave-one-out' or 'single-section'")
    if max_restore < 0:
        raise ValueError("max_restore must be >= 0")
    if efficiency_keep_threshold_pct <= 0.0:
        raise ValueError("efficiency_keep_threshold_pct must be > 0")

    tasks = manifest.tasks_for_split(split)
    if not tasks:
        raise ValueError(f"No tasks found for split '{split}' in {manifest.manifest_path}")
    task_ids = [t.id for t in tasks]

    resolved_source_path = (
        source_file_path.resolve()
        if source_file_path is not None
        else (manifest.repo_path / Path(*PurePosixPath(manifest.target_file).parts)).resolve()
    )
    if source_markdown is None:
        if not resolved_source_path.is_file():
            raise FileNotFoundError(f"Target instruction file not found: {resolved_source_path}")
        source_markdown = resolved_source_path.read_text(encoding="utf-8")

    out_path = out_dir.resolve()
    out_path.mkdir(parents=True, exist_ok=True)
    target_stem = Path(manifest.target_file).stem
    final_out_md = (
        out_md_path.resolve()
        if out_md_path is not None
        else (out_path / f"{target_stem}.pruned.md").resolve()
    )

    sections = parse_markdown_sections(source_markdown)
    all_slugs = {s.slug for s in sections}
    pinned_req = set(keep_sections)
    unknown_pins = sorted(pinned_req - all_slugs)
    if unknown_pins:
        raise ValueError(
            f"Unknown --keep-section slug(s): {', '.join(unknown_pins)}; "
            f"available: {', '.join(s.slug for s in sections)}"
        )

    # 1. Full baseline evaluation
    full_results = evaluate_repo_tasks(
        manifest=manifest,
        tasks=tasks,
        candidate_markdown=source_markdown,
        harness_name="full",
        driver=driver,
        model=model,
        repeats=repeats,
        parallel=parallel,
        timeout_override=timeout_override,
    )
    full_summary = _summarize_variant("full", source_markdown, full_results, task_ids)
    full_scores = full_summary["per_task_scores"]
    full_passing = {tid for tid, sc in full_scores.items() if sc >= 1.0}

    seed_summary: dict[str, Any] | None = None
    if strategy == "single-section":
        seed_results = evaluate_repo_tasks(
            manifest=manifest,
            tasks=tasks,
            candidate_markdown=DEFAULT_SEED_MARKDOWN,
            harness_name="seed",
            driver=driver,
            model=model,
            repeats=repeats,
            parallel=parallel,
            timeout_override=timeout_override,
        )
        seed_summary = _summarize_variant("seed", DEFAULT_SEED_MARKDOWN, seed_results, task_ids)

    # 2. Per-section causal attribution
    section_records: list[dict[str, Any]] = []
    kept_slugs: set[str] = set()
    dropped_records: list[dict[str, Any]] = []

    for sec in sections:
        if sec.is_preamble or sec.slug in pinned_req:
            kept_slugs.add(sec.slug)
            section_records.append(
                {
                    "slug": sec.slug,
                    "heading": sec.heading,
                    "level": sec.level,
                    "char_count": sec.char_count,
                    "is_preamble": sec.is_preamble,
                    "classification": "KEEP_PINNED",
                    "final_status": "kept",
                    "accuracy_effect_pp": 0.0,
                    "token_effect_pct": 0.0 if full_summary["tokens_available"] else None,
                    "duration_effect_pct": 0.0,
                    "regressed_tasks": [],
                }
            )
            continue

        if strategy == "leave-one-out":
            cand_blocks = [s for s in sections if s.slug != sec.slug]
            cand_md = reassemble_sections(cand_blocks) or DEFAULT_SEED_MARKDOWN
            abl_results = evaluate_repo_tasks(
                manifest=manifest,
                tasks=tasks,
                candidate_markdown=cand_md,
                harness_name=f"loo_{sec.slug}",
                driver=driver,
                model=model,
                repeats=repeats,
                parallel=parallel,
                timeout_override=timeout_override,
            )
            abl_summary = _summarize_variant(f"loo_{sec.slug}", cand_md, abl_results, task_ids)
            abl_scores = abl_summary["per_task_scores"]
            regressed = sorted(
                tid for tid in full_passing if abl_scores.get(tid, 0.0) < 1.0
            )
            # Positive accuracy_effect_pp means this section contributes positively to accuracy.
            acc_effect_pp = round((full_summary["mean_score"] - abl_summary["mean_score"]) * 100.0, 2)
            # Positive token_savings_pct means removing section saved tokens (section was a tax).
            both_tok = bool(full_summary["tokens_available"] and abl_summary["tokens_available"])
            tok_savings_pct: float | None = None
            if both_tok and full_summary["total_tokens"] and abl_summary["total_tokens"] is not None:
                tok_savings_pct = round(
                    ((full_summary["total_tokens"] - abl_summary["total_tokens"]) / full_summary["total_tokens"]) * 100.0,
                    2,
                )
            dur_savings_pct = (
                round(
                    ((full_summary["total_duration_seconds"] - abl_summary["total_duration_seconds"]) / full_summary["total_duration_seconds"]) * 100.0,
                    2,
                )
                if full_summary["total_duration_seconds"] > 0.0
                else 0.0
            )

            tok_degradation_pct = (-tok_savings_pct) if tok_savings_pct is not None else None
            dur_degradation_pct = round(-dur_savings_pct, 2)

            if regressed or acc_effect_pp > 0.0:
                label = "KEEP_CRITICAL"
            elif acc_effect_pp >= 0.0 and (
                (tok_degradation_pct is not None and tok_degradation_pct >= efficiency_keep_threshold_pct)
                or dur_degradation_pct >= efficiency_keep_threshold_pct
            ):
                label = "KEEP_EFFICIENCY"
            elif (
                (tok_savings_pct is not None and tok_savings_pct >= PRUNE_TAX_SAVINGS_PCT)
                or dur_savings_pct >= PRUNE_TAX_SAVINGS_PCT
            ):
                label = "PRUNE_TAX"
            else:
                label = "PRUNE_DEAD_WEIGHT"

            rec = {
                "slug": sec.slug,
                "heading": sec.heading,
                "level": sec.level,
                "char_count": sec.char_count,
                "is_preamble": False,
                "classification": label,
                "final_status": "kept" if label.startswith("KEEP_") else "pruned",
                "accuracy_effect_pp": acc_effect_pp,
                "token_effect_pct": tok_degradation_pct,
                "duration_effect_pct": dur_degradation_pct,
                "removal_token_savings_pct": tok_savings_pct,
                "removal_duration_savings_pct": dur_savings_pct,
                "regressed_tasks": regressed,
            }
        else:
            # single-section strategy: evaluate preamble + this section vs seed
            assert seed_summary is not None
            cand_blocks = [s for s in sections if s.is_preamble or s.slug == sec.slug]
            cand_md = reassemble_sections(cand_blocks)
            s_results = evaluate_repo_tasks(
                manifest=manifest,
                tasks=tasks,
                candidate_markdown=cand_md,
                harness_name=f"single_{sec.slug}",
                driver=driver,
                model=model,
                repeats=repeats,
                parallel=parallel,
                timeout_override=timeout_override,
            )
            s_summary = _summarize_variant(f"single_{sec.slug}", cand_md, s_results, task_ids)
            acc_lift_pp = round((s_summary["mean_score"] - seed_summary["mean_score"]) * 100.0, 2)
            both_tok = bool(s_summary["tokens_available"] and seed_summary["tokens_available"])
            tok_overhead_pct: float | None = None
            if both_tok and seed_summary["total_tokens"] and s_summary["total_tokens"] is not None:
                tok_overhead_pct = _pct_delta(float(s_summary["total_tokens"]), float(seed_summary["total_tokens"]))
            dur_overhead_pct = _pct_delta(
                s_summary["total_duration_seconds"], seed_summary["total_duration_seconds"]
            )

            if acc_lift_pp > 0.0:
                label = "KEEP_CRITICAL"
            elif acc_lift_pp >= 0.0 and (
                (tok_overhead_pct is not None and tok_overhead_pct <= -efficiency_keep_threshold_pct)
                or dur_overhead_pct <= -efficiency_keep_threshold_pct
            ):
                label = "KEEP_EFFICIENCY"
            elif (
                (tok_overhead_pct is not None and tok_overhead_pct >= PRUNE_TAX_SAVINGS_PCT)
                or dur_overhead_pct >= PRUNE_TAX_SAVINGS_PCT
            ):
                label = "PRUNE_TAX"
            else:
                label = "PRUNE_DEAD_WEIGHT"

            rec = {
                "slug": sec.slug,
                "heading": sec.heading,
                "level": sec.level,
                "char_count": sec.char_count,
                "is_preamble": False,
                "classification": label,
                "final_status": "kept" if label.startswith("KEEP_") else "pruned",
                "accuracy_effect_pp": acc_lift_pp,
                "token_effect_pct": tok_overhead_pct,
                "duration_effect_pct": dur_overhead_pct,
                "removal_token_savings_pct": tok_overhead_pct,
                "removal_duration_savings_pct": dur_overhead_pct,
                "regressed_tasks": [],
            }

        section_records.append(rec)
        if rec["classification"].startswith("KEEP_"):
            kept_slugs.add(sec.slug)
        else:
            dropped_records.append(rec)

    # 3. Synthesize pruned Markdown & run MANDATORY confirmation pass
    def _build_md(active_slugs: set[str]) -> str:
        chosen = [s for s in sections if s.slug in active_slugs]
        return reassemble_sections(chosen) if chosen else DEFAULT_SEED_MARKDOWN

    pruned_md = _build_md(kept_slugs)

    def _confirm(md_text: str, tag: str) -> dict[str, Any]:
        res = evaluate_repo_tasks(
            manifest=manifest,
            tasks=tasks,
            candidate_markdown=md_text,
            harness_name=tag,
            driver=driver,
            model=model,
            repeats=repeats,
            parallel=parallel,
            timeout_override=timeout_override,
        )
        summ = _summarize_variant(tag, md_text, res, task_ids)
        scores = summ["per_task_scores"]
        regressed = sorted(tid for tid in full_passing if scores.get(tid, 0.0) < 1.0)
        acc_passed = (len(regressed) == 0) and (summ["mean_score"] >= full_summary["mean_score"])

        both_tok = bool(full_summary["tokens_available"] and summ["tokens_available"])
        tok_delta_pct = (
            _pct_delta(float(summ["total_tokens"]), float(full_summary["total_tokens"]))
            if both_tok and full_summary["total_tokens"] and summ["total_tokens"] is not None
            else None
        )
        dur_delta_pct = _pct_delta(
            summ["total_duration_seconds"],
            full_summary["total_duration_seconds"],
        )
        tok_eff_regressed = (
            tok_delta_pct is not None and tok_delta_pct >= efficiency_keep_threshold_pct
        )
        dur_eff_regressed = dur_delta_pct >= efficiency_keep_threshold_pct
        efficiency_regressed = tok_eff_regressed or dur_eff_regressed
        eff_reasons: list[str] = []
        if tok_eff_regressed and tok_delta_pct is not None:
            eff_reasons.append(
                f"tokens degraded {tok_delta_pct:+.1f}% >= +{efficiency_keep_threshold_pct:.1f}%"
            )
        if dur_eff_regressed:
            eff_reasons.append(
                f"duration degraded {dur_delta_pct:+.1f}% >= +{efficiency_keep_threshold_pct:.1f}%"
            )
        efficiency_reason = "; ".join(eff_reasons)
        passed_gate = acc_passed and (not efficiency_regressed)

        return {
            "passed": passed_gate,
            "accuracy_passed": acc_passed,
            "efficiency_regressed": efficiency_regressed,
            "efficiency_reason": efficiency_reason,
            "token_delta_pct": tok_delta_pct,
            "duration_delta_pct": dur_delta_pct,
            "mean_score": summ["mean_score"],
            "total_tokens": summ["total_tokens"],
            "total_duration_seconds": summ["total_duration_seconds"],
            "tokens_available": summ["tokens_available"],
            "regressed_tasks": regressed,
            "per_task_scores": scores,
        }

    confirmation = _confirm(pruned_md, "pruned_confirm_0")
    restore_history: list[dict[str, Any]] = []
    interaction_fallback = False

    # 4. Greedy interaction restore loop (up to max_restore iterations)
    remaining_dropped = list(dropped_records)

    def _efficiency_loss_score(rec: dict[str, Any]) -> float:
        if strategy == "leave-one-out":
            tok_loss = float(rec.get("token_effect_pct") or 0.0)
            dur_loss = float(rec.get("duration_effect_pct") or 0.0)
        else:
            tok_loss = -float(rec.get("token_effect_pct") or 0.0)
            dur_loss = -float(rec.get("duration_effect_pct") or 0.0)
        return max(tok_loss, dur_loss)

    restore_iter = 0
    while (not confirmation["passed"]) and remaining_dropped and restore_iter < max_restore:
        restore_iter += 1
        if confirmation["accuracy_passed"] and confirmation["efficiency_regressed"]:
            # Efficiency-parity failure: restore section with largest efficiency loss first.
            remaining_dropped.sort(
                key=lambda r: (
                    -_efficiency_loss_score(r),
                    0 if r["classification"] == "PRUNE_DEAD_WEIGHT" else 1,
                    r["slug"],
                )
            )
        else:
            # Accuracy regression: prioritize PRUNE_DEAD_WEIGHT, accuracy effect, then efficiency loss.
            remaining_dropped.sort(
                key=lambda r: (
                    0 if r["classification"] == "PRUNE_DEAD_WEIGHT" else 1,
                    -float(r.get("accuracy_effect_pp", 0.0)),
                    -_efficiency_loss_score(r),
                    r["slug"],
                )
            )
        to_restore = remaining_dropped.pop(0)
        kept_slugs.add(to_restore["slug"])
        to_restore["final_status"] = "restored"
        pruned_md = _build_md(kept_slugs)
        confirmation = _confirm(pruned_md, f"pruned_confirm_restore_{restore_iter}")
        restore_history.append(
            {
                "iteration": restore_iter,
                "restored_slug": to_restore["slug"],
                "passed": confirmation["passed"],
                "mean_score": confirmation["mean_score"],
                "regressed_tasks": confirmation["regressed_tasks"],
                "efficiency_regressed": confirmation["efficiency_regressed"],
                "efficiency_reason": confirmation["efficiency_reason"],
            }
        )

    if not confirmation["passed"]:
        # Zero-Regression / Efficiency Parity Veto fallback: revert cleanly to full source Markdown.
        interaction_fallback = True
        pruned_md = source_markdown
        kept_slugs = {s.slug for s in sections}
        for rec in section_records:
            rec["final_status"] = "kept"

    # Update final_status for kept/pruned clarity
    for rec in section_records:
        if rec["slug"] in kept_slugs:
            if rec["final_status"] != "restored":
                rec["final_status"] = "kept"
        else:
            rec["final_status"] = "pruned"

    diff_text = _unified_diff_markdown(source_markdown, pruned_md, manifest.target_file)
    final_out_md.parent.mkdir(parents=True, exist_ok=True)
    final_out_md.write_text(pruned_md, encoding="utf-8")
    (out_path / "pruned.diff").write_text(diff_text, encoding="utf-8")

    # Strict --in-place safety gate: ONLY overwrite source file if explicitly requested AND confirmed 0 regressions.
    in_place_written = False
    if (
        in_place
        and confirmation["passed"]
        and (not interaction_fallback)
        and len(confirmation["regressed_tasks"]) == 0
        and (not confirmation["efficiency_regressed"])
    ):
        resolved_source_path.write_text(pruned_md, encoding="utf-8")
        in_place_written = True

    orig_chars = len(source_markdown)
    final_chars = len(pruned_md)
    char_red_pct = round(((orig_chars - final_chars) / orig_chars) * 100.0, 2) if orig_chars > 0 else 0.0

    report: dict[str, Any] = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "target_file": manifest.target_file,
        "strategy": strategy,
        "driver": driver.name,
        "model": model,
        "split": split,
        "n_tasks": len(tasks),
        "task_ids": task_ids,
        "repeats": repeats,
        "parallel": parallel,
        "max_restore": max_restore,
        "efficiency_keep_threshold_pct": efficiency_keep_threshold_pct,
        "efficiency_regressed": confirmation["efficiency_regressed"],
        "efficiency_reason": confirmation["efficiency_reason"],
        "original_chars": orig_chars,
        "final_chars": final_chars,
        "char_reduction_pct": char_red_pct,
        "out_md_path": str(final_out_md),
        "in_place_requested": in_place,
        "in_place_written": in_place_written,
        "interaction_fallback": interaction_fallback,
        "full_baseline": {
            "mean_score": full_summary["mean_score"],
            "total_tokens": full_summary["total_tokens"],
            "total_duration_seconds": full_summary["total_duration_seconds"],
            "tokens_available": full_summary["tokens_available"],
        },
        "confirmation": confirmation,
        "sections": section_records,
        "restore_history": restore_history,
        "pruned_markdown": pruned_md,
        "unified_diff": diff_text,
    }

    (out_path / "prune_report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (out_path / "prune_report.md").write_text(
        render_prune_markdown(report),
        encoding="utf-8",
    )
    return report


# ---------------------------------------------------------------------------
# Bounded Offline Compiler (`agentmd compile`)
# ---------------------------------------------------------------------------

def assert_no_heldout_leak_in_text(text: str, known_heldout_ids: set[str], *, context: str = "meta_prompt") -> None:
    """Reject any held-out task ID appearing in Meta prompt or history text."""
    for hid in sorted(h for h in known_heldout_ids if isinstance(h, str) and h):
        pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(hid) + r"(?![A-Za-z0-9_])", re.IGNORECASE)
        if pat.search(text):
            raise ValueError(
                f"Split isolation violation: held-out task_id '{hid}' leaked into {context}"
            )


def build_compile_meta_prompt(
    *,
    target_file: str,
    current_markdown: str,
    train_feedback: dict[str, Any],
    prior_rounds: list[dict[str, Any]],
    known_heldout_ids: set[str],
    round_index: int,
    max_chars: int = MAX_PROMPT_CHARS,
    min_efficiency_gain: float = 0.15,
) -> str:
    """Build strictly train-only read-only meta-prompt for Markdown compilation."""
    assert_prior_rounds_train_only(prior_rounds, known_heldout_ids)
    feedback_json = json.dumps(train_feedback, indent=2, sort_keys=True)
    prior_json = json.dumps(prior_rounds[-6:], indent=2, sort_keys=True)

    prompt = (
        f"# agentmd Compiler Meta-Prompt (Round {round_index})\n"
        f"You are optimizing `{target_file}` based ONLY on training-split diagnostics.\n"
        "STRICT READ-ONLY MODE: Do NOT call Bash, shell, or file-edit tools. "
        "Output ONLY a single JSON object directly.\n\n"
        "Hard Constraints:\n"
        f"1. Output Markdown MUST be <= {max_chars} characters (bloat cap).\n"
        "2. Optimize general engineering discipline (accuracy, boundary checks, turn-budget efficiency, stop-when-green) — NEVER hardcode task IDs or answers.\n"
        f"3. Acceptance gate requires zero regressions on passing train tasks AND either strict accuracy lift OR >= {min_efficiency_gain * 100:.0f}% token/duration reduction.\n"
        '4. Output JSON schema: {"rationale": "...", "markdown": "...full updated markdown..."}\n\n'
        f"## Prior Rounds (Train Only)\n```json\n{prior_json}\n```\n\n"
        f"## Round {round_index} Train-Only Diagnostics\n```json\n{feedback_json}\n```\n\n"
        f"## Current `{target_file}`\n```markdown\n{current_markdown.rstrip()}\n```\n"
    )
    assert_no_heldout_leak_in_text(prompt, known_heldout_ids, context="compile_meta_prompt")
    return prompt


def _extract_markdown_proposal(response_text: str, target_file: str) -> tuple[str | None, str, str | None]:
    obj, err = parse_meta_patch(response_text)
    if obj is None:
        return None, "", err or "Could not parse JSON proposal"
    rationale = str(obj.get("rationale") or "")
    if isinstance(obj.get("markdown"), str) and obj["markdown"].strip():
        return obj["markdown"], rationale, None
    files = obj.get("files")
    if isinstance(files, dict):
        for key in (target_file, Path(target_file).name, "coding_session.md"):
            if isinstance(files.get(key), str) and files[key].strip():
                return files[key], rationale, None
    return None, rationale, "Meta JSON proposal missing non-empty 'markdown' field"


def _evaluate_compile_pareto_gate(
    *,
    current_results: list[AttemptResult],
    candidate_results: list[AttemptResult],
    known_heldout_ids: set[str],
    min_efficiency_gain: float,
) -> dict[str, Any]:
    assert_train_only(current_results, known_heldout_ids)
    assert_train_only(candidate_results, known_heldout_ids)

    curr_scores = mean_score_by_task(current_results)
    cand_scores = mean_score_by_task(candidate_results)
    curr_mean = overall_mean(current_results)
    cand_mean = overall_mean(candidate_results)

    regressed = sorted(
        tid for tid, sc in curr_scores.items() if sc >= 1.0 and cand_scores.get(tid, 0.0) < 1.0
    )
    improved = sorted(
        tid for tid, sc in cand_scores.items() if sc > curr_scores.get(tid, 0.0)
    )

    both_tokens = (
        bool(current_results)
        and bool(candidate_results)
        and all(r.tokens_available for r in current_results)
        and all(r.tokens_available for r in candidate_results)
    )
    curr_tokens = sum(r.total_tokens for r in current_results)
    cand_tokens = sum(r.total_tokens for r in candidate_results)
    tok_reduction = (
        (curr_tokens - cand_tokens) / curr_tokens if (both_tokens and curr_tokens > 0) else 0.0
    )
    tok_delta_pct = (
        round(((cand_tokens - curr_tokens) / curr_tokens) * 100.0, 2)
        if (both_tokens and curr_tokens > 0)
        else None
    )

    curr_dur = sum(r.duration_seconds for r in current_results)
    cand_dur = sum(r.duration_seconds for r in candidate_results)
    dur_reduction = (curr_dur - cand_dur) / curr_dur if curr_dur > 0 else 0.0
    dur_delta_pct = round(((cand_dur - curr_dur) / curr_dur) * 100.0, 2) if curr_dur > 0 else 0.0

    accepted = False
    acceptance_type = "rejected"
    reasons: list[str] = []

    if regressed:
        reasons.append(f"Zero-regression veto triggered on: {', '.join(regressed)}")
    elif cand_mean > curr_mean and len(improved) >= 1:
        accepted = True
        acceptance_type = "accuracy"
        reasons.append(
            f"Accepted (accuracy): train mean +{(cand_mean - curr_mean) * 100:.2f}pp ({len(improved)} improved, 0 regressions)"
        )
    elif cand_mean >= curr_mean and (
        round(tok_reduction, 12) >= min_efficiency_gain
        or round(dur_reduction, 12) >= min_efficiency_gain
    ):
        accepted = True
        acceptance_type = "pareto_efficiency"
        tok_s = f"{tok_delta_pct:+.1f}%" if tok_delta_pct is not None else "n/a"
        reasons.append(
            f"Accepted (pareto_efficiency): train mean {cand_mean:.4f} >= {curr_mean:.4f}, "
            f"tokens {tok_s}, duration {dur_delta_pct:+.1f}%"
        )
    else:
        reasons.append(
            f"Rejected: no Pareto dominance (mean {cand_mean:.4f} vs {curr_mean:.4f}, "
            f"tokens {tok_delta_pct}, dur {dur_delta_pct:+.1f}%)"
        )

    return {
        "accepted": accepted,
        "acceptance_type": acceptance_type,
        "reasons": reasons,
        "current_mean": curr_mean,
        "candidate_mean": cand_mean,
        "improved_tasks": improved,
        "regressed_tasks": regressed,
        "token_delta_pct": tok_delta_pct,
        "duration_delta_pct": dur_delta_pct,
    }


def render_compile_markdown(report: dict[str, Any]) -> str:
    """Render compile report as Markdown."""
    lines = [
        f"# agentmd Compile Report: `{report['target_file']}`",
        "",
        "## Overview",
        f"- **Created:** `{report['created_at']}`",
        f"- **Driver:** `{report['driver']}` | **Exec Model:** `{report['exec_model'] or '(default)'}` | **Meta Model:** `{report['meta_model'] or '(default)'}`",
        f"- **Train Tasks:** `{report['n_train_tasks']}` | **Sealed Held-Out Tasks:** `{report['n_heldout_tasks']}`",
        f"- **Rounds:** `{report['rounds_accepted']}/{report['rounds_proposed']}` accepted | **Chars:** `{report['initial_chars']:,}` -> `{report['final_chars']:,}` (cap `{report['max_chars']:,}`)",
        "",
        "## Evolution Rounds (Train Only)",
        "",
        "| Round | Valid | Accepted | Type | Train Mean | Token Delta | Dur Delta | Notes |",
        "| ---: | :---: | :---: | --- | ---: | ---: | ---: | --- |",
    ]
    for rnd in report["rounds"]:
        gd = rnd.get("gate_decision") or {}
        tok_s = f"{gd['token_delta_pct']:+.1f}%" if gd.get("token_delta_pct") is not None else "n/a"
        dur_s = f"{gd.get('duration_delta_pct', 0.0):+.1f}%" if gd else "n/a"
        mean_s = f"{gd.get('candidate_mean', 0.0) * 100:.1f}%" if gd else "n/a"
        note = "; ".join(gd.get("reasons") or rnd.get("errors") or [])
        lines.append(
            f"| {rnd['round_index']} | {'yes' if rnd['valid'] else 'no'} | "
            f"{'yes' if rnd['promoted'] else 'no'} | `{gd.get('acceptance_type', 'rejected')}` | "
            f"{mean_s} | {tok_s} | {dur_s} | {note} |"
        )

    if report.get("prune_summary"):
        ps = report["prune_summary"]
        lines.extend(
            [
                "",
                "## Post-Evolution Causal Prune (Train Split)",
                f"- **Chars:** `{ps['original_chars']:,}` -> `{ps['final_chars']:,}` (`{ps['char_reduction_pct']:+.1f}%`)",
                f"- **Confirmation Passed:** `{ps['confirmation_passed']}` (interaction_fallback=`{ps['interaction_fallback']}`)",
            ]
        )

    if report.get("heldout_verification"):
        hv = report["heldout_verification"]
        comp = hv["compiled_vs_initial"]
        tok_s = f"{comp['token_delta_pct']:+.1f}%" if comp["token_delta_pct"] is not None else "n/a"
        lines.extend(
            [
                "",
                "## Sealed Held-Out Verification (Single Final Evaluation)",
                f"- **Initial Mean:** `{hv['initial']['mean_score'] * 100:.1f}%` | **Compiled Mean:** `{hv['compiled']['mean_score'] * 100:.1f}%` (`{comp['accuracy_delta_pp']:+.1f}pp`, p=`{comp['accuracy']['p_value']:.4f}`)",
                f"- **Tokens Delta:** `{tok_s}` | **Duration Delta:** `{comp['duration_delta_pct']:+.1f}%`",
            ]
        )
    lines.append("")
    return "\n".join(lines)


def format_compile_terminal(report: dict[str, Any]) -> str:
    """Render concise terminal summary for `agentmd compile`."""
    base = (
        f"agentmd compile | {report['target_file']} | rounds={report['rounds_accepted']}/{report['rounds_proposed']} accepted | "
        f"chars {report['initial_chars']} -> {report['final_chars']}"
    )
    if report.get("heldout_verification"):
        hv = report["heldout_verification"]
        c = hv["compiled_vs_initial"]
        tok_s = f"{c['token_delta_pct']:+.1f}%" if c["token_delta_pct"] is not None else "n/a"
        base += (
            f"\n  sealed heldout ({report['n_heldout_tasks']} tasks): "
            f"acc {hv['initial']['mean_score'] * 100:.1f}% -> {hv['compiled']['mean_score'] * 100:.1f}% ({c['accuracy_delta_pp']:+.1f}pp) | "
            f"tokens {tok_s} | dur {c['duration_delta_pct']:+.1f}%"
        )
    return base


def run_compile(
    *,
    manifest: RepoManifest,
    driver: Driver,
    exec_model: str,
    meta_model: str,
    out_dir: Path,
    rounds: int = 2,
    repeats: int = 1,
    parallel: int = 1,
    min_efficiency_gain: float = 0.15,
    max_chars: int = MAX_PROMPT_CHARS,
    task_timeout_sec: int | None = None,
    meta_timeout_sec: int = 240,
    prune_winner: bool = True,
    max_restore: int = 2,
    initial_markdown: str | None = None,
) -> dict[str, Any]:
    """Run bounded steered offline Markdown evolution, automatic causal prune, and single held-out check."""
    if rounds < 1:
        raise ValueError("rounds must be >= 1")
    if max_chars <= 0 or max_chars > MAX_PROMPT_CHARS:
        raise ValueError(f"max_chars must be in (0, {MAX_PROMPT_CHARS}]")

    train_tasks = manifest.tasks_for_split("train")
    heldout_tasks = manifest.tasks_for_split("heldout")
    if not train_tasks:
        raise ValueError("Manifest must contain at least one 'train' task for compile")

    known_heldout_ids = {t.id for t in heldout_tasks}
    out_path = out_dir.resolve()
    out_path.mkdir(parents=True, exist_ok=True)
    rounds_dir = out_path / "rounds"
    rounds_dir.mkdir(parents=True, exist_ok=True)

    if initial_markdown is None:
        target_path = manifest.repo_path / Path(*PurePosixPath(manifest.target_file).parts)
        initial_markdown = (
            target_path.read_text(encoding="utf-8")
            if target_path.is_file()
            else DEFAULT_SEED_MARKDOWN
        )

    current_md = initial_markdown
    current_train_results = evaluate_repo_tasks(
        manifest=manifest,
        tasks=train_tasks,
        candidate_markdown=current_md,
        harness_name="compile_r0",
        driver=driver,
        model=exec_model,
        repeats=repeats,
        parallel=parallel,
        timeout_override=task_timeout_sec,
    )
    assert_train_only(current_train_results, known_heldout_ids)

    prior_rounds: list[dict[str, Any]] = []
    round_records: list[dict[str, Any]] = []

    for round_idx in range(1, rounds + 1):
        r_dir = rounds_dir / f"round_{round_idx}"
        r_dir.mkdir(parents=True, exist_ok=True)

        assert_train_only(current_train_results, known_heldout_ids)
        failed = [
            {
                "task_id": r.task_id,
                "family": r.family,
                "error_cluster": r.error_cluster,
                "error_excerpt": r.error_excerpt[:200],
            }
            for r in current_train_results
            if not r.passed
        ]
        train_feedback = {
            "split": "train",
            "train_mean_score": overall_mean(current_train_results),
            "failed_attempts": failed,
            "costliest_tasks": build_costliest_tasks(current_train_results, known_heldout_ids, top_k=8),
        }

        meta_prompt = build_compile_meta_prompt(
            target_file=manifest.target_file,
            current_markdown=current_md,
            train_feedback=train_feedback,
            prior_rounds=prior_rounds,
            known_heldout_ids=known_heldout_ids,
            round_index=round_idx,
            max_chars=max_chars,
            min_efficiency_gain=min_efficiency_gain,
        )
        (r_dir / "meta_prompt.txt").write_text(meta_prompt, encoding="utf-8")

        curr_snap = build_repo_harness_snapshot(
            name=f"compile_r{round_idx - 1}",
            target_file=manifest.target_file,
            markdown_text=current_md,
        )
        with tempfile.TemporaryDirectory(prefix=f"agentmd_meta_r{round_idx}_") as meta_tmp:
            meta_out = driver.run_meta(
                work_dir=Path(meta_tmp),
                prompt=meta_prompt,
                model=meta_model,
                timeout_sec=meta_timeout_sec,
                round_index=round_idx,
                current_harness=curr_snap,
            )

        (r_dir / "meta_response.txt").write_text(
            meta_out.response or meta_out.error_excerpt,
            encoding="utf-8",
        )

        if meta_out.status.upper() != "SUCCESS":
            rec = {
                "round_index": round_idx,
                "valid": False,
                "promoted": False,
                "rationale": "",
                "errors": [f"Meta driver failed ({meta_out.status}): {meta_out.error_excerpt}"],
                "gate_decision": None,
            }
            round_records.append(rec)
            prior_rounds.append(
                {
                    "round_index": round_idx,
                    "accepted": False,
                    "reasons": rec["errors"],
                    "regressed_tasks": [],
                    "improved_tasks": [],
                }
            )
            assert_prior_rounds_train_only(prior_rounds, known_heldout_ids)
            continue

        cand_md, rationale, parse_err = _extract_markdown_proposal(
            meta_out.response, manifest.target_file
        )
        errors: list[str] = []
        if parse_err or cand_md is None:
            errors.append(parse_err or "Missing markdown proposal")
        elif len(cand_md) > max_chars:
            errors.append(f"Bloat cap exceeded: {len(cand_md)} > {max_chars} chars")

        if errors or cand_md is None:
            rec = {
                "round_index": round_idx,
                "valid": False,
                "promoted": False,
                "rationale": rationale,
                "errors": errors,
                "gate_decision": None,
            }
            round_records.append(rec)
            prior_rounds.append(
                {
                    "round_index": round_idx,
                    "accepted": False,
                    "reasons": errors,
                    "regressed_tasks": [],
                    "improved_tasks": [],
                }
            )
            assert_prior_rounds_train_only(prior_rounds, known_heldout_ids)
            continue

        cand_results = evaluate_repo_tasks(
            manifest=manifest,
            tasks=train_tasks,
            candidate_markdown=cand_md,
            harness_name=f"compile_r{round_idx}",
            driver=driver,
            model=exec_model,
            repeats=repeats,
            parallel=parallel,
            timeout_override=task_timeout_sec,
        )
        gate = _evaluate_compile_pareto_gate(
            current_results=current_train_results,
            candidate_results=cand_results,
            known_heldout_ids=known_heldout_ids,
            min_efficiency_gain=min_efficiency_gain,
        )
        rec = {
            "round_index": round_idx,
            "valid": True,
            "promoted": bool(gate["accepted"]),
            "rationale": rationale,
            "errors": [],
            "candidate_chars": len(cand_md),
            "gate_decision": gate,
        }
        round_records.append(rec)
        prior_rounds.append(
            {
                "round_index": round_idx,
                "accepted": bool(gate["accepted"]),
                "acceptance_type": gate["acceptance_type"],
                "reasons": gate["reasons"],
                "regressed_tasks": gate["regressed_tasks"],
                "improved_tasks": gate["improved_tasks"],
                "token_delta_pct": gate["token_delta_pct"],
                "duration_delta_pct": gate["duration_delta_pct"],
                "rationale": rationale[:240],
            }
        )
        assert_prior_rounds_train_only(prior_rounds, known_heldout_ids)

        if gate["accepted"]:
            current_md = cand_md
            current_train_results = cand_results

    # Post-evolution causal prune on the winning candidate (train split ONLY)
    prune_summary: dict[str, Any] | None = None
    final_md = current_md
    if prune_winner and len(parse_markdown_sections(current_md)) >= 2:
        prune_rep = run_prune(
            manifest=manifest,
            driver=driver,
            model=exec_model,
            out_dir=out_path / "prune",
            strategy="leave-one-out",
            max_restore=max_restore,
            in_place=False,
            split="train",
            repeats=repeats,
            parallel=parallel,
            timeout_override=task_timeout_sec,
            source_markdown=current_md,
        )
        prune_summary = {
            "original_chars": prune_rep["original_chars"],
            "final_chars": prune_rep["final_chars"],
            "char_reduction_pct": prune_rep["char_reduction_pct"],
            "confirmation_passed": prune_rep["confirmation"]["passed"],
            "interaction_fallback": prune_rep["interaction_fallback"],
        }
        if prune_rep["confirmation"]["passed"] and not prune_rep["interaction_fallback"]:
            final_md = prune_rep["pruned_markdown"]

    # Single final verification on sealed held-out split (if present)
    heldout_verification: dict[str, Any] | None = None
    if heldout_tasks:
        ho_ids = [t.id for t in heldout_tasks]
        init_ho = evaluate_repo_tasks(
            manifest=manifest,
            tasks=heldout_tasks,
            candidate_markdown=initial_markdown,
            harness_name="initial_heldout",
            driver=driver,
            model=exec_model,
            repeats=repeats,
            parallel=parallel,
            timeout_override=task_timeout_sec,
        )
        if final_md == initial_markdown:
            comp_ho = init_ho
        else:
            comp_ho = evaluate_repo_tasks(
                manifest=manifest,
                tasks=heldout_tasks,
                candidate_markdown=final_md,
                harness_name="compiled_heldout",
                driver=driver,
                model=exec_model,
                repeats=repeats,
                parallel=parallel,
                timeout_override=task_timeout_sec,
            )
        init_v = _summarize_variant("initial", initial_markdown, init_ho, ho_ids)
        comp_v = _summarize_variant("compiled", final_md, comp_ho, ho_ids)
        ho_comp = _compare_variants(comp_v, init_v)
        heldout_verification = {
            "n_tasks": len(heldout_tasks),
            "task_ids": ho_ids,
            "initial": {k: v for k, v in init_v.items() if not k.startswith("_")},
            "compiled": {k: v for k, v in comp_v.items() if not k.startswith("_")},
            "compiled_vs_initial": ho_comp,
        }

    diff_text = _unified_diff_markdown(initial_markdown, final_md, manifest.target_file)
    (out_path / "compiled.md").write_text(final_md, encoding="utf-8")
    (out_path / "compiled.diff").write_text(diff_text, encoding="utf-8")

    report: dict[str, Any] = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "target_file": manifest.target_file,
        "driver": driver.name,
        "exec_model": exec_model,
        "meta_model": meta_model,
        "n_train_tasks": len(train_tasks),
        "n_heldout_tasks": len(heldout_tasks),
        "max_chars": max_chars,
        "min_efficiency_gain": min_efficiency_gain,
        "initial_chars": len(initial_markdown),
        "final_chars": len(final_md),
        "rounds_proposed": len(round_records),
        "rounds_accepted": sum(1 for r in round_records if r["promoted"]),
        "rounds": round_records,
        "prune_summary": prune_summary,
        "heldout_verification": heldout_verification,
        "compiled_md_path": str(out_path / "compiled.md"),
        "compiled_diff_path": str(out_path / "compiled.diff"),
    }

    (out_path / "compile_report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (out_path / "compile_report.md").write_text(
        render_compile_markdown(report),
        encoding="utf-8",
    )
    return report
