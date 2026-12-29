"""Experiment summary calculation, JSON export, and Markdown reporting."""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from rsilab.models import AttemptResult, ExperimentSummary, RoundRecord


def mean_score_by_task(results: list[AttemptResult]) -> dict[str, float]:
    """Compute per-task mean score across repeats."""
    grouped: dict[str, list[float]] = defaultdict(list)
    for res in results:
        grouped[res.task_id].append(float(res.score))
    return {
        tid: round(sum(scores) / len(scores), 4)
        for tid, scores in sorted(grouped.items())
    }


def overall_mean(results: list[AttemptResult]) -> float:
    """Compute unweighted mean across tasks."""
    per_task = mean_score_by_task(results)
    if not per_task:
        return 0.0
    return round(sum(per_task.values()) / len(per_task), 4)


def build_per_task_matrix(
    *,
    h0_train: list[AttemptResult],
    textbook_train: list[AttemptResult] | None,
    hfinal_train: list[AttemptResult],
    h0_heldout: list[AttemptResult],
    textbook_heldout: list[AttemptResult],
    hfinal_heldout: list[AttemptResult],
) -> dict[str, dict[str, dict[str, float]]]:
    """Build split -> task_id -> {h0, textbook_baseline, h_final} score matrix."""
    matrix: dict[str, dict[str, dict[str, float]]] = {"train": {}, "heldout": {}}

    h0_tr = mean_score_by_task(h0_train)
    tb_tr = mean_score_by_task(textbook_train) if textbook_train else {}
    hf_tr = mean_score_by_task(hfinal_train)
    for tid in sorted(set(h0_tr) | set(tb_tr) | set(hf_tr)):
        row: dict[str, float] = {
            "h0": h0_tr.get(tid, 0.0),
            "h_final": hf_tr.get(tid, 0.0),
        }
        if tid in tb_tr:
            row["textbook_baseline"] = tb_tr[tid]
        matrix["train"][tid] = row

    h0_ho = mean_score_by_task(h0_heldout)
    tb_ho = mean_score_by_task(textbook_heldout)
    hf_ho = mean_score_by_task(hfinal_heldout)
    for tid in sorted(set(h0_ho) | set(tb_ho) | set(hf_ho)):
        matrix["heldout"][tid] = {
            "h0": h0_ho.get(tid, 0.0),
            "textbook_baseline": tb_ho.get(tid, 0.0),
            "h_final": hf_ho.get(tid, 0.0),
        }

    return matrix


def compute_experiment_summary(
    *,
    exp_id: str,
    created_at: str,
    driver: str,
    exec_model: str,
    meta_model: str,
    max_rounds: int,
    repeats: int,
    max_total_tokens: int,
    stopped_reason: str,
    h0_name: str,
    textbook_name: str,
    hfinal_name: str,
    hfinal_reused_h0_heldout: bool,
    h0_train: list[AttemptResult],
    textbook_train: list[AttemptResult] | None,
    hfinal_train: list[AttemptResult],
    h0_heldout: list[AttemptResult],
    textbook_heldout: list[AttemptResult],
    hfinal_heldout: list[AttemptResult],
    rounds: list[RoundRecord],
    all_exec_results: list[AttemptResult],
    meta_tokens_total: int,
    meta_duration_total: float,
) -> ExperimentSummary:
    """Compute final RSI comparison metrics and tokenomics."""
    h0_tr_mean = overall_mean(h0_train)
    tb_tr_mean = overall_mean(textbook_train) if textbook_train else None
    hf_tr_mean = overall_mean(hfinal_train)

    h0_ho_mean = overall_mean(h0_heldout)
    tb_ho_mean = overall_mean(textbook_heldout)
    hf_ho_mean = overall_mean(hfinal_heldout)

    rsi_lift_pp = round((hf_ho_mean - h0_ho_mean) * 100.0, 2)
    delta_vs_textbook_pp = round((hf_ho_mean - tb_ho_mean) * 100.0, 2)

    rounds_proposed = len(rounds)
    rounds_accepted = sum(1 for r in rounds if r.promoted)
    gate_acceptance_ratio = (
        round(rounds_accepted / rounds_proposed, 4) if rounds_proposed else 0.0
    )

    exec_tokens = sum(r.total_tokens for r in all_exec_results)
    total_tokens = exec_tokens + meta_tokens_total
    solved_attempts = sum(1 for r in all_exec_results if r.passed)
    tokens_per_solved = (
        round(total_tokens / solved_attempts, 2) if solved_attempts > 0 else None
    )

    turns_list = [r.num_turns for r in all_exec_results if r.num_turns > 0]
    median_turns = round(float(statistics.median(turns_list)), 2) if turns_list else 0.0

    total_input = sum(r.input_tokens for r in all_exec_results)
    total_cache_read = sum(r.cache_read_tokens for r in all_exec_results)
    cache_denom = total_input + total_cache_read
    cache_read_ratio = (
        round(total_cache_read / cache_denom, 4) if cache_denom > 0 else 0.0
    )

    total_duration = round(
        sum(r.duration_seconds for r in all_exec_results) + meta_duration_total,
        3,
    )

    causal_warnings: list[str] = []
    accepted_diffs: list[dict[str, Any]] = []
    for rnd in rounds:
        if rnd.gate_decision and rnd.gate_decision.warnings:
            for warn in rnd.gate_decision.warnings:
                causal_warnings.append(f"round_{rnd.round_index}: {warn}")
        if rnd.promoted:
            accepted_diffs.append(
                {
                    "round_index": rnd.round_index,
                    "from_harness": rnd.parent_harness_name,
                    "to_harness": rnd.candidate_harness_name,
                    "rationale": rnd.rationale,
                    "unified_diff": rnd.unified_diff,
                }
            )

    matrix = build_per_task_matrix(
        h0_train=h0_train,
        textbook_train=textbook_train,
        hfinal_train=hfinal_train,
        h0_heldout=h0_heldout,
        textbook_heldout=textbook_heldout,
        hfinal_heldout=hfinal_heldout,
    )

    return ExperimentSummary(
        exp_id=exp_id,
        created_at=created_at,
        driver=driver,
        exec_model=exec_model,
        meta_model=meta_model,
        max_rounds=max_rounds,
        repeats=repeats,
        max_total_tokens=max_total_tokens,
        stopped_reason=stopped_reason,
        h0_name=h0_name,
        textbook_name=textbook_name,
        hfinal_name=hfinal_name,
        hfinal_reused_h0_heldout=hfinal_reused_h0_heldout,
        h0_train_mean=h0_tr_mean,
        textbook_train_mean=tb_tr_mean,
        hfinal_train_mean=hf_tr_mean,
        h0_heldout_mean=h0_ho_mean,
        textbook_heldout_mean=tb_ho_mean,
        hfinal_heldout_mean=hf_ho_mean,
        rsi_lift_pp=rsi_lift_pp,
        delta_vs_textbook_pp=delta_vs_textbook_pp,
        rounds_proposed=rounds_proposed,
        rounds_accepted=rounds_accepted,
        gate_acceptance_ratio=gate_acceptance_ratio,
        total_tokens=total_tokens,
        tokens_per_solved_task=tokens_per_solved,
        median_num_turns=median_turns,
        cache_read_ratio=cache_read_ratio,
        total_duration_seconds=total_duration,
        causal_warnings=causal_warnings,
        rounds=[r.to_dict() for r in rounds],
        per_task_matrix=matrix,
        accepted_diffs=accepted_diffs,
    )


def render_report_markdown(summary: ExperimentSummary) -> str:
    """Render a comprehensive Markdown report comparing h_0, textbook_baseline, and h_final."""
    tb_train_str = (
        f"{summary.textbook_train_mean * 100:.1f}%"
        if summary.textbook_train_mean is not None
        else "n/a"
    )
    tokens_per_solved_str = (
        f"{summary.tokens_per_solved_task:,.1f}"
        if summary.tokens_per_solved_task is not None
        else "n/a"
    )

    lines = [
        f"# agy-rsi-lab Experiment Report: `{summary.exp_id}`",
        "",
        "## Overview",
        f"- **Created:** `{summary.created_at}`",
        f"- **Driver:** `{summary.driver}` | **Exec Model:** `{summary.exec_model}` | **Meta Model:** `{summary.meta_model}`",
        f"- **Budget:** `max_rounds={summary.max_rounds}`, `repeats={summary.repeats}`, `max_total_tokens={summary.max_total_tokens:,}`",
        f"- **Stop Reason:** `{summary.stopped_reason}`",
        f"- **Final Harness:** `{summary.hfinal_name}` (reused `h_0` held-out: `{summary.hfinal_reused_h0_heldout}`)",
        "",
        "## Headline Comparison (`h_0` vs `textbook_baseline` vs `h_final`)",
        "",
        "| Harness | Train Mean | Sealed Held-Out Mean |",
        "| --- | ---: | ---: |",
        f"| `{summary.h0_name}` (seed) | {summary.h0_train_mean * 100:.1f}% | {summary.h0_heldout_mean * 100:.1f}% |",
        f"| `{summary.textbook_name}` (human baseline) | {tb_train_str} | {summary.textbook_heldout_mean * 100:.1f}% |",
        f"| `{summary.hfinal_name}` (evolved) | {summary.hfinal_train_mean * 100:.1f}% | {summary.hfinal_heldout_mean * 100:.1f}% |",
        "",
        f"- **RSI Lift (`h_final` - `h_0`, held-out):** `{summary.rsi_lift_pp:+.2f} pp`",
        f"- **Delta vs Textbook Baseline (`h_final` - `textbook_baseline`, held-out):** `{summary.delta_vs_textbook_pp:+.2f} pp`",
        f"- **Gate Acceptance Ratio:** `{summary.rounds_accepted}/{summary.rounds_proposed}` ({summary.gate_acceptance_ratio * 100:.1f}%)",
        "",
        "## Tokenomics & Telemetry",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Total Tokens | {summary.total_tokens:,} |",
        f"| Tokens per Solved Task | {tokens_per_solved_str} |",
        f"| Median Turns | {summary.median_num_turns:.2f} |",
        f"| Cache Read Ratio | {summary.cache_read_ratio * 100:.1f}% |",
        f"| Total Duration (s) | {summary.total_duration_seconds:.3f} |",
        "",
        "## Round-by-Round Gate Decisions & Causal Activation",
        "",
        "| Round | Candidate | Patch Valid | Accepted | Train Delta | Causal Activation | Warnings | Notes |",
        "| ---: | --- | :---: | :---: | ---: | ---: | --- | --- |",
    ]

    for rnd in summary.rounds:
        gd = rnd.get("gate_decision")
        if gd:
            delta_str = f"{gd['delta'] * 100:+.2f} pp"
            causal_str = f"{gd['causal_activation_rate'] * 100:.1f}%"
            warns = ", ".join(gd.get("warnings") or []) or "none"
            note = "; ".join(gd.get("reasons") or [])
        else:
            delta_str = "n/a"
            causal_str = "n/a"
            warns = "none"
            note = "; ".join(rnd.get("patch_errors") or ["patch rejected"])
        lines.append(
            f"| {rnd['round_index']} | `{rnd['candidate_harness_name']}` | "
            f"{'yes' if rnd['patch_valid'] else 'no'} | {'yes' if rnd['promoted'] else 'no'} | "
            f"{delta_str} | {causal_str} | {warns} | {note} |"
        )

    if summary.causal_warnings:
        lines.extend(["", "### Causal Activation Warnings"])
        for w in summary.causal_warnings:
            lines.append(f"- `{w}`")

    lines.extend(["", "## Per-Task Score Matrix", ""])
    for split in ("train", "heldout"):
        lines.append(f"### Split: `{split}`")
        lines.append("")
        lines.append("| Task ID | `h_0` | `textbook_baseline` | `h_final` |")
        lines.append("| --- | ---: | ---: | ---: |")
        for tid, scores in sorted(summary.per_task_matrix.get(split, {}).items()):
            h0_v = f"{scores.get('h0', 0.0):.2f}"
            tb_v = (
                f"{scores['textbook_baseline']:.2f}"
                if "textbook_baseline" in scores
                else "n/a"
            )
            hf_v = f"{scores.get('h_final', 0.0):.2f}"
            lines.append(f"| `{tid}` | {h0_v} | {tb_v} | {hf_v} |")
        lines.append("")

    lines.append("## Accepted Generation Unified Diffs")
    lines.append("")
    if not summary.accepted_diffs:
        lines.append("_No candidate harness was promoted during evolution._")
    else:
        for item in summary.accepted_diffs:
            lines.append(
                f"### Round {item['round_index']}: `{item['from_harness']}` -> `{item['to_harness']}`"
            )
            lines.append(f"**Rationale:** {item['rationale']}")
            lines.append("")
            lines.append("```diff")
            lines.append((item["unified_diff"] or "(no diff)").rstrip())
            lines.append("```")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def write_experiment_artifacts(exp_dir: Path, summary: ExperimentSummary) -> tuple[Path, Path]:
    """Persist summary.json and report.md into exp_dir."""
    exp_dir.mkdir(parents=True, exist_ok=True)
    summary_path = exp_dir / "summary.json"
    report_path = exp_dir / "report.md"
    summary_path.write_text(
        json.dumps(summary.to_dict(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    report_path.write_text(render_report_markdown(summary), encoding="utf-8")
    return summary_path, report_path


def format_comparison_table(summary_data: dict[str, Any]) -> str:
    """Render a compact terminal comparison table from summary.json."""
    h0_ho = float(summary_data.get("h0_heldout_mean", 0.0)) * 100.0
    tb_ho = float(summary_data.get("textbook_heldout_mean", 0.0)) * 100.0
    hf_ho = float(summary_data.get("hfinal_heldout_mean", 0.0)) * 100.0
    h0_tr = float(summary_data.get("h0_train_mean", 0.0)) * 100.0
    hf_tr = float(summary_data.get("hfinal_train_mean", 0.0)) * 100.0
    tb_tr_raw = summary_data.get("textbook_train_mean")
    tb_tr = f"{float(tb_tr_raw) * 100.0:5.1f}%" if tb_tr_raw is not None else "   n/a"

    lines = [
        f"Experiment: {summary_data.get('exp_id')} (driver={summary_data.get('driver')}, stop={summary_data.get('stopped_reason')})",
        f"{'Harness':<24} {'Train':>8} {'Held-Out':>10}",
        "-" * 46,
        f"{summary_data.get('h0_name', 'h0_minimal'):<24} {h0_tr:7.1f}% {h0_ho:9.1f}%",
        f"{summary_data.get('textbook_name', 'textbook_baseline'):<24} {tb_tr:>8} {tb_ho:9.1f}%",
        f"{summary_data.get('hfinal_name', 'h_final'):<24} {hf_tr:7.1f}% {hf_ho:9.1f}%",
        "-" * 46,
        f"RSI Lift (held-out):           {float(summary_data.get('rsi_lift_pp', 0.0)):+.2f} pp",
        f"Delta vs Textbook (held-out):  {float(summary_data.get('delta_vs_textbook_pp', 0.0)):+.2f} pp",
        f"Gate Acceptance:               {summary_data.get('rounds_accepted')}/{summary_data.get('rounds_proposed')} ({float(summary_data.get('gate_acceptance_ratio', 0.0)) * 100:.1f}%)",
        f"Total Tokens:                  {int(summary_data.get('total_tokens', 0)):,}",
    ]
    return "\n".join(lines)
