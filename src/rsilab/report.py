"""Experiment summary calculation, statistical analysis, JSON export, and Markdown reporting."""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from rsilab.models import AttemptResult, ExperimentSummary, RoundRecord
from rsilab.stats import (
    bootstrap_ci,
    paired_bootstrap_diff_ci,
    paired_permutation_pvalue,
)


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


def per_task_metric_vectors(
    results: list[AttemptResult],
    task_ids: list[str] | None = None,
) -> dict[str, list[float]]:
    """Compute task-aligned vectors of per-task means for accuracy, tokens, and duration."""
    by_task: dict[str, list[AttemptResult]] = defaultdict(list)
    for res in results:
        by_task[res.task_id].append(res)
    ordered_ids = task_ids if task_ids is not None else sorted(by_task.keys())

    acc: list[float] = []
    tokens: list[float] = []
    durations: list[float] = []
    for tid in ordered_ids:
        items = by_task.get(tid, [])
        if not items:
            acc.append(0.0)
            tokens.append(0.0)
            durations.append(0.0)
        else:
            n = len(items)
            acc.append(sum(float(r.score) for r in items) / n)
            tokens.append(sum(float(r.total_tokens) for r in items) / n)
            durations.append(sum(float(r.duration_seconds) for r in items) / n)
    return {
        "accuracy": acc,
        "total_tokens": tokens,
        "duration_seconds": durations,
    }


def _pct_delta(new_val: float, base_val: float) -> float:
    if base_val <= 0.0:
        return 0.0
    return round(((new_val - base_val) / base_val) * 100.0, 2)


def _split_totals(results: list[AttemptResult]) -> dict[str, float]:
    total_tokens = sum(r.total_tokens for r in results)
    total_dur = round(sum(r.duration_seconds for r in results), 4)
    n = len(results)
    return {
        "attempts": n,
        "mean_score": overall_mean(results),
        "total_tokens": total_tokens,
        "mean_tokens_per_attempt": round(total_tokens / n, 2) if n else 0.0,
        "duration_seconds": total_dur,
        "mean_duration_per_attempt": round(total_dur / n, 4) if n else 0.0,
    }


def compute_split_efficiency(
    *,
    h0_train: list[AttemptResult],
    textbook_train: list[AttemptResult] | None,
    hfinal_train: list[AttemptResult],
    h0_heldout: list[AttemptResult],
    textbook_heldout: list[AttemptResult],
    hfinal_heldout: list[AttemptResult],
) -> dict[str, Any]:
    """Compute per-split token/duration totals and % deltas for Pareto storytelling."""
    def _build_split(
        h0_res: list[AttemptResult],
        tb_res: list[AttemptResult] | None,
        hf_res: list[AttemptResult],
    ) -> dict[str, Any]:
        h0_t = _split_totals(h0_res)
        hf_t = _split_totals(hf_res)
        harnesses: dict[str, Any] = {"h0": h0_t, "h_final": hf_t}
        deltas: dict[str, Any] = {
            "h_final_vs_h0": {
                "accuracy_delta_pp": round((hf_t["mean_score"] - h0_t["mean_score"]) * 100.0, 2),
                "token_delta_pct": _pct_delta(hf_t["total_tokens"], h0_t["total_tokens"]),
                "duration_delta_pct": _pct_delta(hf_t["duration_seconds"], h0_t["duration_seconds"]),
            }
        }
        if tb_res is not None:
            tb_t = _split_totals(tb_res)
            harnesses["textbook_baseline"] = tb_t
            deltas["textbook_vs_h0"] = {
                "accuracy_delta_pp": round((tb_t["mean_score"] - h0_t["mean_score"]) * 100.0, 2),
                "token_delta_pct": _pct_delta(tb_t["total_tokens"], h0_t["total_tokens"]),
                "duration_delta_pct": _pct_delta(tb_t["duration_seconds"], h0_t["duration_seconds"]),
            }
            deltas["h_final_vs_textbook"] = {
                "accuracy_delta_pp": round((hf_t["mean_score"] - tb_t["mean_score"]) * 100.0, 2),
                "token_delta_pct": _pct_delta(hf_t["total_tokens"], tb_t["total_tokens"]),
                "duration_delta_pct": _pct_delta(hf_t["duration_seconds"], tb_t["duration_seconds"]),
            }
        return {"harnesses": harnesses, "deltas": deltas}

    return {
        "train": _build_split(h0_train, textbook_train, hfinal_train),
        "heldout": _build_split(h0_heldout, textbook_heldout, hfinal_heldout),
    }


def compute_statistical_summary(
    *,
    h0_heldout: list[AttemptResult],
    textbook_heldout: list[AttemptResult],
    hfinal_heldout: list[AttemptResult],
) -> dict[str, Any]:
    """Compute per-harness 95% bootstrap CIs and paired permutation tests on heldout."""
    task_ids = sorted(
        {r.task_id for r in h0_heldout}
        | {r.task_id for r in textbook_heldout}
        | {r.task_id for r in hfinal_heldout}
    )

    h0_vec = per_task_metric_vectors(h0_heldout, task_ids)
    tb_vec = per_task_metric_vectors(textbook_heldout, task_ids)
    hf_vec = per_task_metric_vectors(hfinal_heldout, task_ids)

    heldout_ci: dict[str, dict[str, dict[str, float]]] = {}
    for key, vec in (
        ("h0", h0_vec),
        ("textbook_baseline", tb_vec),
        ("h_final", hf_vec),
    ):
        heldout_ci[key] = {
            metric: bootstrap_ci(vec[metric])
            for metric in ("accuracy", "total_tokens", "duration_seconds")
        }

    def _pair(a_vec: dict[str, list[float]], b_vec: dict[str, list[float]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for metric in ("accuracy", "total_tokens", "duration_seconds"):
            a_vals = a_vec[metric]
            b_vals = b_vec[metric]
            out[metric] = {
                "diff_ci": paired_bootstrap_diff_ci(a_vals, b_vals),
                "p_value": paired_permutation_pvalue(a_vals, b_vals),
            }
        return out

    return {
        "n_tasks": len(task_ids),
        "heldout_ci": heldout_ci,
        "paired_comparisons": {
            "h_final_vs_h0": _pair(hf_vec, h0_vec),
            "textbook_vs_h0": _pair(tb_vec, h0_vec),
            "h_final_vs_textbook": _pair(hf_vec, tb_vec),
        },
    }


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
    suite: str = "standard",
    gate_mode: str = "accuracy",
    min_efficiency_gain: float = 0.15,
) -> ExperimentSummary:
    """Compute final RSI comparison metrics, statistics, and Pareto tokenomics."""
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
                    "acceptance_type": (
                        rnd.gate_decision.acceptance_type if rnd.gate_decision else "accuracy"
                    ),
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
    stats_block = compute_statistical_summary(
        h0_heldout=h0_heldout,
        textbook_heldout=textbook_heldout,
        hfinal_heldout=hfinal_heldout,
    )
    split_eff = compute_split_efficiency(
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
        suite=suite,
        gate_mode=gate_mode,
        min_efficiency_gain=min_efficiency_gain,
        stats=stats_block,
        split_efficiency=split_eff,
    )


def _fmt_ci_pct(ci: dict[str, float] | None) -> str:
    if not ci:
        return "n/a"
    return f"{ci['mean'] * 100:.1f}% [{ci['ci_low'] * 100:.1f}%, {ci['ci_high'] * 100:.1f}%]"


def _fmt_ci_num(ci: dict[str, float] | None, decimals: int = 1) -> str:
    if not ci:
        return "n/a"
    return f"{ci['mean']:,.{decimals}f} [{ci['ci_low']:,.{decimals}f}, {ci['ci_high']:,.{decimals}f}]"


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

    heldout_ci = summary.stats.get("heldout_ci", {})
    paired = summary.stats.get("paired_comparisons", {})
    ho_eff = summary.split_efficiency.get("heldout", {})
    tr_eff = summary.split_efficiency.get("train", {})

    lines = [
        f"# agy-rsi-lab Experiment Report: `{summary.exp_id}`",
        "",
        "## Overview",
        f"- **Created:** `{summary.created_at}`",
        f"- **Suite:** `{summary.suite}` | **Gate Mode:** `{summary.gate_mode}` (min efficiency gain: `{summary.min_efficiency_gain * 100:.0f}%`)",
        f"- **Driver:** `{summary.driver}` | **Exec Model:** `{summary.exec_model}` | **Meta Model:** `{summary.meta_model}`",
        f"- **Budget:** `max_rounds={summary.max_rounds}`, `repeats={summary.repeats}`, `max_total_tokens={summary.max_total_tokens:,}`",
        f"- **Stop Reason:** `{summary.stopped_reason}`",
        f"- **Final Harness:** `{summary.hfinal_name}` (reused `h_0` held-out: `{summary.hfinal_reused_h0_heldout}`)",
        "",
        "## Headline Comparison (`h_0` vs `textbook_baseline` vs `h_final`)",
        "",
        "| Harness | Train Mean | Held-Out Mean (95% CI) | Held-Out Mean Tokens/Task (95% CI) | Held-Out Mean Duration s/Task (95% CI) |",
        "| --- | ---: | ---: | ---: | ---: |",
        (
            f"| `{summary.h0_name}` (seed) | {summary.h0_train_mean * 100:.1f}% | "
            f"{_fmt_ci_pct(heldout_ci.get('h0', {}).get('accuracy'))} | "
            f"{_fmt_ci_num(heldout_ci.get('h0', {}).get('total_tokens'), 0)} | "
            f"{_fmt_ci_num(heldout_ci.get('h0', {}).get('duration_seconds'), 3)} |"
        ),
        (
            f"| `{summary.textbook_name}` (human baseline) | {tb_train_str} | "
            f"{_fmt_ci_pct(heldout_ci.get('textbook_baseline', {}).get('accuracy'))} | "
            f"{_fmt_ci_num(heldout_ci.get('textbook_baseline', {}).get('total_tokens'), 0)} | "
            f"{_fmt_ci_num(heldout_ci.get('textbook_baseline', {}).get('duration_seconds'), 3)} |"
        ),
        (
            f"| `{summary.hfinal_name}` (evolved) | {summary.hfinal_train_mean * 100:.1f}% | "
            f"{_fmt_ci_pct(heldout_ci.get('h_final', {}).get('accuracy'))} | "
            f"{_fmt_ci_num(heldout_ci.get('h_final', {}).get('total_tokens'), 0)} | "
            f"{_fmt_ci_num(heldout_ci.get('h_final', {}).get('duration_seconds'), 3)} |"
        ),
        "",
        f"- **RSI Lift (`h_final` - `h_0`, held-out):** `{summary.rsi_lift_pp:+.2f} pp`",
        f"- **Delta vs Textbook Baseline (`h_final` - `textbook_baseline`, held-out):** `{summary.delta_vs_textbook_pp:+.2f} pp`",
        f"- **Gate Acceptance Ratio:** `{summary.rounds_accepted}/{summary.rounds_proposed}` ({summary.gate_acceptance_ratio * 100:.1f}%)",
        "",
        "## Paired Statistical Tests & Pareto Story (Sealed Held-Out)",
        "",
        "| Comparison | Accuracy Diff (95% CI, p) | Token Delta % (Diff 95% CI, p) | Duration Delta % (Diff 95% CI, p) |",
        "| --- | --- | --- | --- |",
    ]

    comparison_labels = [
        ("h_final_vs_h0", "`h_final` vs `h_0` (RSI Lift)"),
        ("textbook_vs_h0", "`textbook_baseline` vs `h_0` (Human Checklist Tax)"),
        ("h_final_vs_textbook", "`h_final` vs `textbook_baseline` (Pareto Gain)"),
    ]
    ho_deltas = ho_eff.get("deltas", {})
    for key, label in comparison_labels:
        comp = paired.get(key, {})
        d_eff = ho_deltas.get(key, {})
        acc_c = comp.get("accuracy", {})
        tok_c = comp.get("total_tokens", {})
        dur_c = comp.get("duration_seconds", {})
        acc_ci = acc_c.get("diff_ci", {})
        tok_ci = tok_c.get("diff_ci", {})
        dur_ci = dur_c.get("diff_ci", {})
        acc_str = (
            f"{acc_ci.get('mean_diff', 0.0) * 100:+.1f}pp "
            f"[{acc_ci.get('ci_low', 0.0) * 100:+.1f}, {acc_ci.get('ci_high', 0.0) * 100:+.1f}], "
            f"p={acc_c.get('p_value', 1.0):.4f}"
            if acc_ci
            else "n/a"
        )
        tok_str = (
            f"{d_eff.get('token_delta_pct', 0.0):+.1f}% "
            f"({tok_ci.get('mean_diff', 0.0):+,.0f} [{tok_ci.get('ci_low', 0.0):+,.0f}, {tok_ci.get('ci_high', 0.0):+,.0f}], "
            f"p={tok_c.get('p_value', 1.0):.4f})"
            if tok_ci
            else "n/a"
        )
        dur_str = (
            f"{d_eff.get('duration_delta_pct', 0.0):+.1f}% "
            f"({dur_ci.get('mean_diff', 0.0):+.3f}s [{dur_ci.get('ci_low', 0.0):+.3f}, {dur_ci.get('ci_high', 0.0):+.3f}], "
            f"p={dur_c.get('p_value', 1.0):.4f})"
            if dur_ci
            else "n/a"
        )
        lines.append(f"| {label} | {acc_str} | {tok_str} | {dur_str} |")

    lines.extend(
        [
            "",
            "## Per-Split Efficiency Breakdown (`train` & `heldout`)",
            "",
            "| Split | Harness | Mean Score | Total Tokens | Total Duration (s) |",
            "| --- | --- | ---: | ---: | ---: |",
        ]
    )
    for split_name, split_block in (("train", tr_eff), ("heldout", ho_eff)):
        harnesses_map = split_block.get("harnesses", {})
        for h_key in ("h0", "textbook_baseline", "h_final"):
            if h_key not in harnesses_map:
                continue
            item = harnesses_map[h_key]
            lines.append(
                f"| `{split_name}` | `{h_key}` | {item['mean_score'] * 100:.1f}% | "
                f"{int(item['total_tokens']):,} | {float(item['duration_seconds']):.3f} |"
            )

    lines.extend(
        [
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
            "| Round | Candidate | Patch Valid | Accepted | Type | Train Delta | Token Delta | Dur Delta | Causal Activation | Warnings | Notes |",
            "| ---: | --- | :---: | :---: | --- | ---: | ---: | ---: | ---: | --- | --- |",
        ]
    )

    for rnd in summary.rounds:
        gd = rnd.get("gate_decision")
        if gd:
            delta_str = f"{gd['delta'] * 100:+.2f} pp"
            tok_d_str = f"{gd.get('token_delta_pct', 0.0):+.1f}%"
            dur_d_str = f"{gd.get('duration_delta_pct', 0.0):+.1f}%"
            acc_type = str(gd.get("acceptance_type") or ("accuracy" if rnd["promoted"] else "rejected"))
            causal_str = f"{gd['causal_activation_rate'] * 100:.1f}%"
            warns = ", ".join(gd.get("warnings") or []) or "none"
            note = "; ".join(gd.get("reasons") or [])
        else:
            delta_str = "n/a"
            tok_d_str = "n/a"
            dur_d_str = "n/a"
            acc_type = "rejected"
            causal_str = "n/a"
            warns = "none"
            note = "; ".join(rnd.get("patch_errors") or ["patch rejected"])
        lines.append(
            f"| {rnd['round_index']} | `{rnd['candidate_harness_name']}` | "
            f"{'yes' if rnd['patch_valid'] else 'no'} | {'yes' if rnd['promoted'] else 'no'} | "
            f"`{acc_type}` | {delta_str} | {tok_d_str} | {dur_d_str} | {causal_str} | {warns} | {note} |"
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

    suite = summary_data.get("suite", "standard")
    gate_mode = summary_data.get("gate_mode", "accuracy")
    lines = [
        f"Experiment: {summary_data.get('exp_id')} (suite={suite}, gate={gate_mode}, driver={summary_data.get('driver')}, stop={summary_data.get('stopped_reason')})",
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
    ho_deltas = summary_data.get("split_efficiency", {}).get("heldout", {}).get("deltas", {})
    if "h_final_vs_textbook" in ho_deltas:
        pg = ho_deltas["h_final_vs_textbook"]
        lines.append(
            f"Pareto Gain vs Textbook:       tokens {pg['token_delta_pct']:+.1f}%, duration {pg['duration_delta_pct']:+.1f}%"
        )
    return "\n".join(lines)
