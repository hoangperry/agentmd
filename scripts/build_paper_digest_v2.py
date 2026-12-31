#!/usr/bin/env python3
"""Pure-stdlib Paper v2.0 unified experimental & mechanistic digest builder.

Aggregates all v1.1 clean runs, newly completed v2.0 live transfer suites
(Claude Sonnet 5.5 n=20 completion + OpenAI Codex CLI n=8 transfer),
quantitative mechanistic telemetry (turns, KV-cache prefix reads, timeout rates,
Pearson r & Spearman rho correlations, Baseline Verbosity Headroom law,
token break-even amortization), and real-repo agentmd trials into a single
auditable JSON digest (`all_metrics_digest_v2.json`).

Zero third-party dependencies (Python 3.11+ stdlib only), zero shell=True,
and zero hardcoded user paths.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import random
import statistics
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ABLATION_ORDER: tuple[str, ...] = (
    "seed",
    "textbook_baseline",
    "ablation_tool_only",
    "ablation_session_only",
    "ablation_rules_only",
    "evolved",
)

V11_EVOLUTION_IDS: tuple[str, ...] = (
    "live-2026-12-29",
    "l1-exp-gemini-hard",
    "l1-exp-claude-hard",
    "l1-steered-claude-hard",
    "l1-steered-gemini-hard",
)

V11_CLEAN_ABLATION_IDS: tuple[str, ...] = (
    "l1-ablation-gemini-hard",
    "l2-ablation-gemini-carbon-n20",
    "l2-transfer-gemini-hydrogen-n20",
    "l2-transfer-gemini-helium-n20",
    "l2-transfer-gemini-neon-n20",
    "l2-transfer-claude-sonnet-n8",
    "l2-transfer-claude-sonnet-n20",
)

CLAUDE_PARTIAL_MAP: tuple[tuple[str, str], ...] = (
    ("claude_r3_partial", "l1-ablation-claude-hard-partial-429"),
    ("claude_r2_partial", "l1-ablation-claude-hard-r2-partial-429"),
)

N20_LEGACY_PREFIXES: frozenset[str] = frozenset(f"hh0{i}_" for i in range(1, 9))
_CORE_METRICS: tuple[str, ...] = ("accuracy", "total_tokens", "duration_seconds")
_MECH_METRICS: tuple[str, ...] = ("num_turns", "cache_read_tokens")


# ---------------------------------------------------------------------------
# Pure-stdlib statistics (exact match with src/rsilab/stats.py)
# ---------------------------------------------------------------------------


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    q = max(0.0, min(1.0, q))
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def bootstrap_ci(
    values: Sequence[float],
    *,
    n_boot: int = 5000,
    alpha: float = 0.05,
    seed: int = 42,
) -> dict[str, float]:
    xs = [float(v) for v in values]
    n = len(xs)
    if n == 0:
        return {"mean": 0.0, "ci_low": 0.0, "ci_high": 0.0, "std": 0.0, "n": 0}
    mean_val = sum(xs) / n
    if n == 1:
        return {
            "mean": round(mean_val, 6),
            "ci_low": round(mean_val, 6),
            "ci_high": round(mean_val, 6),
            "std": 0.0,
            "n": 1,
        }
    std_val = statistics.stdev(xs)
    rng = random.Random(seed)
    boot_means = sorted(sum(rng.choices(xs, k=n)) / n for _ in range(n_boot))
    return {
        "mean": round(mean_val, 6),
        "ci_low": round(_percentile(boot_means, alpha / 2.0), 6),
        "ci_high": round(_percentile(boot_means, 1.0 - alpha / 2.0), 6),
        "std": round(std_val, 6),
        "n": n,
    }


def paired_bootstrap_diff_ci(
    a: Sequence[float],
    b: Sequence[float],
    *,
    n_boot: int = 5000,
    alpha: float = 0.05,
    seed: int = 42,
) -> dict[str, float]:
    if len(a) != len(b):
        raise ValueError(f"Paired sequences must have equal length: {len(a)} != {len(b)}")
    diffs = [float(x) - float(y) for x, y in zip(a, b)]
    n = len(diffs)
    if n == 0:
        return {"mean_diff": 0.0, "ci_low": 0.0, "ci_high": 0.0, "n": 0}
    mean_diff = sum(diffs) / n
    if n == 1:
        return {
            "mean_diff": round(mean_diff, 6),
            "ci_low": round(mean_diff, 6),
            "ci_high": round(mean_diff, 6),
            "n": 1,
        }
    rng = random.Random(seed)
    boot_diffs = sorted(sum(rng.choices(diffs, k=n)) / n for _ in range(n_boot))
    return {
        "mean_diff": round(mean_diff, 6),
        "ci_low": round(_percentile(boot_diffs, alpha / 2.0), 6),
        "ci_high": round(_percentile(boot_diffs, 1.0 - alpha / 2.0), 6),
        "n": n,
    }


def paired_permutation_pvalue(
    a: Sequence[float],
    b: Sequence[float],
    *,
    n_perm: int = 10000,
    seed: int = 42,
) -> float:
    if len(a) != len(b):
        raise ValueError(f"Paired sequences must have equal length: {len(a)} != {len(b)}")
    diffs = [float(x) - float(y) for x, y in zip(a, b)]
    n = len(diffs)
    scale = math.fsum(abs(d) for d in diffs)
    if n == 0 or scale <= 1e-12:
        return 1.0
    obs = abs(math.fsum(diffs))
    eps = max(1e-12, 1e-12 * scale)
    if n <= 12:
        total = 1 << n
        extreme = 0
        for signs in itertools.product((-1.0, 1.0), repeat=n):
            stat = abs(math.fsum(s * d for s, d in zip(signs, diffs)))
            if stat >= obs - eps:
                extreme += 1
        return round(extreme / total, 6)
    rng = random.Random(seed)
    extreme = 0
    for _ in range(n_perm):
        stat = abs(math.fsum(d if rng.getrandbits(1) else -d for d in diffs))
        if stat >= obs - eps:
            extreme += 1
    return round((extreme + 1) / (n_perm + 1), 6)


def cliffs_delta(xs: Sequence[float], ys: Sequence[float]) -> float:
    x_vals = [float(v) for v in xs]
    y_vals = [float(v) for v in ys]
    if not x_vals or not y_vals:
        return 0.0
    greater = 0
    less = 0
    for x in x_vals:
        for y in y_vals:
            if x > y:
                greater += 1
            elif x < y:
                less += 1
    delta = (greater - less) / (len(x_vals) * len(y_vals))
    return round(max(-1.0, min(1.0, delta)), 6)


def holm_bonferroni(p_values: Sequence[float]) -> list[float]:
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(
        ((max(0.0, min(1.0, float(p))), idx) for idx, p in enumerate(p_values)),
        key=lambda pair: (pair[0], pair[1]),
    )
    adjusted = [0.0] * m
    running_max = 0.0
    for rank, (p_val, orig_idx) in enumerate(indexed):
        running_max = max(running_max, p_val * (m - rank))
        adjusted[orig_idx] = round(max(0.0, min(1.0, running_max)), 6)
    return adjusted


def _midranks(values: Sequence[float]) -> list[float]:
    n = len(values)
    indexed = sorted(((float(v), i) for i, v in enumerate(values)), key=lambda t: t[0])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][0] == indexed[i][0]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][1]] = avg_rank
        i = j + 1
    return ranks


def pearson_r(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    x_vals = [float(x) for x in xs]
    y_vals = [float(y) for y in ys]
    mx = sum(x_vals) / len(x_vals)
    my = sum(y_vals) / len(y_vals)
    num = math.fsum((x - mx) * (y - my) for x, y in zip(x_vals, y_vals))
    dx = math.fsum((x - mx) ** 2 for x in x_vals)
    dy = math.fsum((y - my) ** 2 for y in y_vals)
    if dx <= 1e-18 or dy <= 1e-18:
        return None
    r = num / math.sqrt(dx * dy)
    return round(max(-1.0, min(1.0, r)), 6)


def spearman_rho(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    return pearson_r(_midranks(xs), _midranks(ys))


def correlation_bundle(xs: Sequence[float], ys: Sequence[float]) -> dict[str, Any]:
    n = min(len(xs), len(ys))
    r = pearson_r(xs, ys)
    rho = spearman_rho(xs, ys)
    note = ""
    if n < 2:
        note = "insufficient_samples"
    elif r is None:
        note = "constant_series_zero_variance"
    return {
        "n": n,
        "pearson_r": r,
        "spearman_rho": rho,
        "note": note,
    }


def _pct_delta(new_val: float, base_val: float) -> float:
    if base_val <= 0.0:
        return 0.0
    return round(((new_val - base_val) / base_val) * 100.0, 2)


def _ci_width(ci_obj: dict[str, float]) -> float:
    return max(0.0, float(ci_obj["ci_high"]) - float(ci_obj["ci_low"]))


def _ci_width_delta_pct(cand_ci: dict[str, float], base_ci: dict[str, float]) -> float | None:
    bw = _ci_width(base_ci)
    if bw <= 1e-12:
        return None
    cw = _ci_width(cand_ci)
    return round(((cw - bw) / bw) * 100.0, 2)


# ---------------------------------------------------------------------------
# Attempt-level vector extraction & suite synthesis
# ---------------------------------------------------------------------------


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _attempt_cache_share(attempt: dict[str, Any], driver: str) -> float:
    """Compute cache read share in [0, 1] respecting driver token accounting semantics.

    - In `codex`, `input_tokens` already includes `cached_input_tokens`.
    - In `agy`, `cache_read_tokens` is reported separately from uncached `input_tokens`.
    """
    inp = float(attempt.get("input_tokens") or 0)
    cache = float(attempt.get("cache_read_tokens") or 0)
    if cache <= 0.0:
        return 0.0
    if driver == "codex" and inp >= cache:
        return cache / inp if inp > 0.0 else 0.0
    denom = inp + cache
    return cache / denom if denom > 0.0 else 0.0


def _attempt_gross_tokens(attempt: dict[str, Any], driver: str) -> float:
    """Gross tokens processed including cached prefix reads."""
    tot = float(attempt.get("total_tokens") or 0)
    inp = float(attempt.get("input_tokens") or 0)
    cache = float(attempt.get("cache_read_tokens") or 0)
    if driver == "codex" and inp >= cache:
        return tot
    return tot + cache


def _per_task_vectors(
    attempts: list[dict[str, Any]],
    task_ids: list[str],
    *,
    driver: str,
) -> dict[str, list[float]]:
    by_task: dict[str, list[dict[str, Any]]] = {tid: [] for tid in task_ids}
    for row in attempts:
        tid = str(row["task_id"])
        if tid in by_task:
            by_task[tid].append(row)

    vecs: dict[str, list[float]] = {
        "accuracy": [],
        "total_tokens": [],
        "duration_seconds": [],
        "num_turns": [],
        "cache_read_tokens": [],
        "cache_read_ratio": [],
        "input_tokens": [],
        "output_tokens": [],
        "thinking_tokens": [],
        "gross_tokens": [],
    }
    for tid in task_ids:
        rows = by_task[tid]
        if not rows:
            raise ValueError(f"Missing attempts for task_id={tid}")
        k = float(len(rows))
        vecs["accuracy"].append(sum(float(r.get("score", 1.0 if r.get("passed") else 0.0)) for r in rows) / k)
        vecs["total_tokens"].append(sum(float(r.get("total_tokens", 0)) for r in rows) / k)
        vecs["duration_seconds"].append(sum(float(r.get("duration_seconds", 0.0)) for r in rows) / k)
        vecs["num_turns"].append(sum(float(r.get("num_turns", 0)) for r in rows) / k)
        vecs["cache_read_tokens"].append(sum(float(r.get("cache_read_tokens", 0)) for r in rows) / k)
        vecs["cache_read_ratio"].append(sum(_attempt_cache_share(r, driver) for r in rows) / k)
        vecs["input_tokens"].append(sum(float(r.get("input_tokens", 0)) for r in rows) / k)
        vecs["output_tokens"].append(sum(float(r.get("output_tokens", 0)) for r in rows) / k)
        vecs["thinking_tokens"].append(sum(float(r.get("thinking_tokens", 0)) for r in rows) / k)
        vecs["gross_tokens"].append(sum(_attempt_gross_tokens(r, driver) for r in rows) / k)
    return vecs


def _compare_pair_full(
    cand_vec: dict[str, list[float]],
    base_vec: dict[str, list[float]],
    cand_ci: dict[str, dict[str, float]],
    base_ci: dict[str, dict[str, float]],
    cand_totals: dict[str, float],
    base_totals: dict[str, float],
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "accuracy_delta_pp": round((cand_totals["mean_score"] - base_totals["mean_score"]) * 100.0, 2),
        "token_delta_pct": _pct_delta(cand_totals["total_tokens"], base_totals["total_tokens"]),
        "duration_delta_pct": _pct_delta(cand_totals["duration_seconds"], base_totals["duration_seconds"]),
        "turns_delta_pct": _pct_delta(cand_totals["mean_turns"], base_totals["mean_turns"]),
        "cache_read_delta_pct": _pct_delta(
            cand_totals["mean_cache_read_tokens"], base_totals["mean_cache_read_tokens"]
        ),
        "token_ci_width_delta_pct": _ci_width_delta_pct(cand_ci["total_tokens"], base_ci["total_tokens"]),
        "duration_ci_width_delta_pct": _ci_width_delta_pct(
            cand_ci["duration_seconds"], base_ci["duration_seconds"]
        ),
    }
    if out["token_ci_width_delta_pct"] is not None:
        out["token_ci_width_reduction_pct"] = round(-out["token_ci_width_delta_pct"], 2)
    else:
        out["token_ci_width_reduction_pct"] = None
    if out["duration_ci_width_delta_pct"] is not None:
        out["duration_ci_width_reduction_pct"] = round(-out["duration_ci_width_delta_pct"], 2)
    else:
        out["duration_ci_width_reduction_pct"] = None

    for metric in (*_CORE_METRICS, *_MECH_METRICS):
        p_val = paired_permutation_pvalue(cand_vec[metric], base_vec[metric])
        out[metric] = {
            "diff_ci": paired_bootstrap_diff_ci(cand_vec[metric], base_vec[metric]),
            "p_value": p_val,
            "p_holm": p_val,
            "cliffs_delta": cliffs_delta(cand_vec[metric], base_vec[metric]),
        }
    return out


def _apply_holm(
    variants_summary: dict[str, dict[str, Any]],
    selected: Sequence[str],
    *,
    baseline_key: str,
    comp_field: str,
) -> None:
    if baseline_key not in variants_summary:
        return
    compared = [
        k for k in selected if k != baseline_key and variants_summary[k].get(comp_field) is not None
    ]
    if variants_summary[baseline_key].get(comp_field) is not None:
        for metric in (*_CORE_METRICS, *_MECH_METRICS):
            variants_summary[baseline_key][comp_field][metric]["p_holm"] = 1.0
    if not compared:
        return
    for metric in (*_CORE_METRICS, *_MECH_METRICS):
        raw_ps = [float(variants_summary[k][comp_field][metric]["p_value"]) for k in compared]
        adj_ps = holm_bonferroni(raw_ps)
        for k, adj_p in zip(compared, adj_ps):
            variants_summary[k][comp_field][metric]["p_holm"] = adj_p


def compute_suite_summary_from_raw(
    *,
    ablation_id: str,
    raw_by_variant: dict[str, list[dict[str, Any]]],
    task_ids: list[str],
    driver: str,
    exec_model: str,
    suite: str,
    split: str,
    repeats: int,
    variant_meta: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute complete ablation summary + mechanistic metrics from raw attempt lists."""
    selected = [k for k in ABLATION_ORDER if k in raw_by_variant]
    vectors: dict[str, dict[str, list[float]]] = {}
    totals: dict[str, dict[str, Any]] = {}
    cis: dict[str, dict[str, dict[str, float]]] = {}

    for key in selected:
        rows = raw_by_variant[key]
        vec = _per_task_vectors(rows, task_ids, driver=driver)
        vectors[key] = vec
        n_att = len(rows)
        status_counts: dict[str, int] = {}
        for r in rows:
            st = str(r.get("status") or "UNKNOWN")
            status_counts[st] = status_counts.get(st, 0) + 1
        timeouts = status_counts.get("TIMEOUT", 0)
        mean_turns = sum(vec["num_turns"]) / len(vec["num_turns"])
        mean_cache = sum(vec["cache_read_tokens"]) / len(vec["cache_read_tokens"])
        mean_cache_ratio = sum(vec["cache_read_ratio"]) / len(vec["cache_read_ratio"])
        totals[key] = {
            "mean_score": round(sum(vec["accuracy"]) / len(vec["accuracy"]), 6),
            "total_tokens": int(sum(int(r.get("total_tokens", 0)) for r in rows)),
            "duration_seconds": round(sum(float(r.get("duration_seconds", 0.0)) for r in rows), 4),
            "wrapper_invocation_rate": (
                round(sum(1 for r in rows if r.get("tool_wrapper_invoked")) / n_att, 4)
                if n_att
                else 0.0
            ),
            "mean_turns": round(mean_turns, 6),
            "mean_cache_read_tokens": round(mean_cache, 2),
            "mean_cache_read_ratio": round(mean_cache_ratio, 6),
            "timeout_count": timeouts,
            "timeout_rate_pct": round((timeouts / n_att) * 100.0, 2) if n_att else 0.0,
            "status_counts": status_counts,
            "max_duration_seconds": round(max((float(r.get("duration_seconds", 0.0)) for r in rows), default=0.0), 3),
            "n_attempts": n_att,
        }
        cis[key] = {
            metric: bootstrap_ci(vec[metric])
            for metric in (*_CORE_METRICS, *_MECH_METRICS)
        }

    has_seed = "seed" in selected
    has_tb = "textbook_baseline" in selected
    variants_summary: dict[str, Any] = {}
    for key in selected:
        vmeta = (variant_meta or {}).get(key, {})
        tot = totals[key]
        variants_summary[key] = {
            "harness_name": vmeta.get("harness_name", key),
            "content_hash": vmeta.get("content_hash", ""),
            "prompt_chars": int(vmeta.get("prompt_chars", 0)),
            "mean_score": tot["mean_score"],
            "total_tokens": tot["total_tokens"],
            "duration_seconds": tot["duration_seconds"],
            "wrapper_invocation_rate": tot["wrapper_invocation_rate"],
            "mean_turns": tot["mean_turns"],
            "mean_cache_read_tokens": tot["mean_cache_read_tokens"],
            "mean_cache_read_ratio": tot["mean_cache_read_ratio"],
            "timeout_count": tot["timeout_count"],
            "timeout_rate_pct": tot["timeout_rate_pct"],
            "max_duration_seconds": tot["max_duration_seconds"],
            "status_counts": tot["status_counts"],
            "n_attempts": tot["n_attempts"],
            "ci": cis[key],
            "vs_seed": (
                _compare_pair_full(
                    vectors[key],
                    vectors["seed"],
                    cis[key],
                    cis["seed"],
                    tot,
                    totals["seed"],
                )
                if has_seed
                else None
            ),
            "vs_textbook": (
                _compare_pair_full(
                    vectors[key],
                    vectors["textbook_baseline"],
                    cis[key],
                    cis["textbook_baseline"],
                    tot,
                    totals["textbook_baseline"],
                )
                if has_tb
                else None
            ),
        }

    _apply_holm(variants_summary, selected, baseline_key="seed", comp_field="vs_seed")
    _apply_holm(variants_summary, selected, baseline_key="textbook_baseline", comp_field="vs_textbook")

    evolved_vs_session_only: dict[str, Any] | None = None
    if "evolved" in selected and "ablation_session_only" in selected:
        evolved_vs_session_only = _compare_pair_full(
            vectors["evolved"],
            vectors["ablation_session_only"],
            cis["evolved"],
            cis["ablation_session_only"],
            totals["evolved"],
            totals["ablation_session_only"],
        )
        evolved_vs_session_only["mean_token_diff_per_task"] = round(
            cis["evolved"]["total_tokens"]["mean"]
            - cis["ablation_session_only"]["total_tokens"]["mean"],
            2,
        )
        evolved_vs_session_only["mean_duration_diff_per_task"] = round(
            cis["evolved"]["duration_seconds"]["mean"]
            - cis["ablation_session_only"]["duration_seconds"]["mean"],
            3,
        )

    return {
        "ablation_id": ablation_id,
        "driver": driver,
        "exec_model": exec_model,
        "suite": suite,
        "split": split,
        "repeats": repeats,
        "n_tasks": len(task_ids),
        "task_ids": list(task_ids),
        "selected_variants": selected,
        "total_runs": sum(len(raw_by_variant[k]) for k in selected),
        "total_tokens": sum(totals[k]["total_tokens"] for k in selected),
        "variants": variants_summary,
        "evolved_vs_session_only": evolved_vs_session_only,
    }


def compute_ood_split(
    raw_by_variant: dict[str, list[dict[str, Any]]],
    *,
    driver: str,
) -> dict[str, Any]:
    """Compute legacy (hh01..08, n=8) vs strictly OOD (hh09..20, n=12) splits."""
    out: dict[str, Any] = {}
    for vk in [k for k in ABLATION_ORDER if k in raw_by_variant]:
        rows = raw_by_variant[vk]
        legacy = [r for r in rows if any(str(r["task_id"]).startswith(p) for p in N20_LEGACY_PREFIXES)]
        ood = [r for r in rows if not any(str(r["task_id"]).startswith(p) for p in N20_LEGACY_PREFIXES)]

        def _agg(subset: list[dict[str, Any]]) -> dict[str, Any]:
            n = len(subset)
            if n == 0:
                return {"n": 0, "passed": 0, "acc": 0.0, "total_tokens": 0, "mean_tokens": 0.0, "total_duration": 0.0, "mean_duration": 0.0}
            passed = sum(1 for r in subset if r.get("passed"))
            tot_tok = sum(int(r.get("total_tokens", 0)) for r in subset)
            tot_dur = sum(float(r.get("duration_seconds", 0.0)) for r in subset)
            tot_cache = sum(int(r.get("cache_read_tokens", 0)) for r in subset)
            tot_turns = sum(int(r.get("num_turns", 0)) for r in subset)
            timeouts = sum(1 for r in subset if r.get("status") == "TIMEOUT")
            cache_shares = [_attempt_cache_share(r, driver) for r in subset]
            return {
                "n": n,
                "passed": passed,
                "acc": round(passed / n, 6),
                "total_tokens": tot_tok,
                "mean_tokens": round(tot_tok / n, 2),
                "total_duration": round(tot_dur, 4),
                "mean_duration": round(tot_dur / n, 4),
                "mean_turns": round(tot_turns / n, 4),
                "mean_cache_read_tokens": round(tot_cache / n, 2),
                "mean_cache_read_ratio": round(sum(cache_shares) / n, 6),
                "timeout_count": timeouts,
            }

        out[vk] = {"hh01_08": _agg(legacy), "hh09_20": _agg(ood)}
    return out


def compute_mechanistic_suite_entry(
    *,
    suite_id: str,
    raw_by_variant: dict[str, list[dict[str, Any]]],
    task_ids: list[str],
    driver: str,
    exec_model: str,
    repeats: int,
    computed_summary: dict[str, Any],
) -> dict[str, Any]:
    """Compute per-variant and suite-level mechanistic telemetry + correlations."""
    selected = [k for k in ABLATION_ORDER if k in raw_by_variant]
    per_variant: dict[str, Any] = {}
    all_attempts: list[dict[str, Any]] = []

    for vk in selected:
        rows = raw_by_variant[vk]
        all_attempts.extend(rows)
        vrow = computed_summary["variants"][vk]
        vs = vrow.get("vs_seed")
        inp_mean = sum(float(r.get("input_tokens", 0)) for r in rows) / len(rows)
        out_mean = sum(float(r.get("output_tokens", 0)) for r in rows) / len(rows)
        thk_mean = sum(float(r.get("thinking_tokens", 0)) for r in rows) / len(rows)
        gross_mean = sum(_attempt_gross_tokens(r, driver) for r in rows) / len(rows)
        cache_over_total = (
            sum(
                (float(r.get("cache_read_tokens", 0)) / float(r.get("total_tokens", 1)))
                if float(r.get("total_tokens", 0)) > 0
                else 0.0
                for r in rows
            )
            / len(rows)
        )
        per_variant[vk] = {
            "n_attempts": vrow["n_attempts"],
            "n_completed": sum(1 for r in rows if r.get("status") == "SUCCESS"),
            "n_tasks": len(task_ids),
            "repeats": repeats,
            "status_counts": vrow["status_counts"],
            "mean_turns": vrow["mean_turns"],
            "mean_turns_completed": round(
                sum(float(r.get("num_turns", 0)) for r in rows if r.get("status") == "SUCCESS")
                / max(1, sum(1 for r in rows if r.get("status") == "SUCCESS")),
                4,
            ),
            "mean_tokens_completed": round(
                sum(float(r.get("total_tokens", 0)) for r in rows if r.get("status") == "SUCCESS")
                / max(1, sum(1 for r in rows if r.get("status") == "SUCCESS")),
                2,
            ),
            "turns_95_ci": vrow["ci"]["num_turns"],
            "turns_delta_pct_vs_seed": vs["turns_delta_pct"] if vs else None,
            "turns_p_vs_seed": vs["num_turns"]["p_value"] if vs else None,
            "turns_p_holm_vs_seed": vs["num_turns"]["p_holm"] if vs else None,
            "turns_cliffs_delta": vs["num_turns"]["cliffs_delta"] if vs else None,
            "mean_cache_read_tokens": vrow["mean_cache_read_tokens"],
            "cache_read_95_ci": vrow["ci"]["cache_read_tokens"],
            "cache_read_delta_pct_vs_seed": vs["cache_read_delta_pct"] if vs else None,
            "cache_read_p_vs_seed": vs["cache_read_tokens"]["p_value"] if vs else None,
            "cache_read_p_holm_vs_seed": vs["cache_read_tokens"]["p_holm"] if vs else None,
            "cache_read_cliffs_delta": vs["cache_read_tokens"]["cliffs_delta"] if vs else None,
            "mean_cache_read_ratio": vrow["mean_cache_read_ratio"],
            "mean_cache_read_over_total_ratio": round(cache_over_total, 4),
            "mean_input_tokens": round(inp_mean, 2),
            "mean_output_tokens": round(out_mean, 2),
            "mean_thinking_tokens": round(thk_mean, 2),
            "mean_gross_tokens": round(gross_mean, 2),
            "timeout_count": vrow["timeout_count"],
            "timeout_rate_pct": vrow["timeout_rate_pct"],
            "wrapper_activation_rate_pct": round(vrow["wrapper_invocation_rate"] * 100.0, 2),
            "max_duration_seconds": vrow["max_duration_seconds"],
        }

    turns_arr = [float(r.get("num_turns", 0)) for r in all_attempts]
    tok_arr = [float(r.get("total_tokens", 0)) for r in all_attempts]
    dur_arr = [float(r.get("duration_seconds", 0.0)) for r in all_attempts]
    cache_arr = [float(r.get("cache_read_tokens", 0)) for r in all_attempts]
    out_arr = [float(r.get("output_tokens", 0)) for r in all_attempts]

    completed = [r for r in all_attempts if r.get("status") == "SUCCESS"]
    c_turns = [float(r.get("num_turns", 0)) for r in completed]
    c_tok = [float(r.get("total_tokens", 0)) for r in completed]
    c_dur = [float(r.get("duration_seconds", 0.0)) for r in completed]
    c_cache = [float(r.get("cache_read_tokens", 0)) for r in completed]
    c_out = [float(r.get("output_tokens", 0)) for r in completed]

    return {
        "suite_id": suite_id,
        "driver": driver,
        "exec_model": exec_model,
        "n_tasks": len(task_ids),
        "repeats": repeats,
        "total_attempts": len(all_attempts),
        "completed_attempts": len(completed),
        "telemetry_notes": {
            "num_turns_semantics": (
                "agentic_tool_calls_plus_final_answer"
                if driver == "codex"
                else "cli_user_turns_constant_1_use_cache_read_tokens_as_turn_proxy"
            ),
            "cache_read_semantics": (
                "cached_input_tokens_subset_of_input_tokens"
                if driver == "codex"
                else "cumulative_kv_cache_prefix_reads_separate_from_uncached_input_tokens"
            ),
        },
        "variants": per_variant,
        "correlations": {
            "num_turns_vs_total_tokens": correlation_bundle(turns_arr, tok_arr),
            "num_turns_vs_duration_seconds": correlation_bundle(turns_arr, dur_arr),
            "cache_read_tokens_vs_total_tokens": correlation_bundle(cache_arr, tok_arr),
            "cache_read_tokens_vs_duration_seconds": correlation_bundle(cache_arr, dur_arr),
            "output_tokens_vs_duration_seconds": correlation_bundle(out_arr, dur_arr),
        },
        "correlations_completed_only": {
            "num_turns_vs_total_tokens": correlation_bundle(c_turns, c_tok),
            "num_turns_vs_duration_seconds": correlation_bundle(c_turns, c_dur),
            "cache_read_tokens_vs_total_tokens": correlation_bundle(c_cache, c_tok),
            "cache_read_tokens_vs_duration_seconds": correlation_bundle(c_cache, c_dur),
            "output_tokens_vs_duration_seconds": correlation_bundle(c_out, c_dur),
        },
    }


# ---------------------------------------------------------------------------
# Real-repo trial extractors (tech-sentiment-radar & agentmd v0.5)
# ---------------------------------------------------------------------------


def _extract_real_trial(real_trial_dir: Path | None) -> dict[str, Any] | None:
    if real_trial_dir is None or not real_trial_dir.is_dir():
        return None
    out: dict[str, Any] = {"present": True}
    live_tokens_by_trial: dict[str, int] = {}

    audit_agy_path = real_trial_dir / "audit-agy" / "audit_report.json"
    if audit_agy_path.is_file():
        d = _load_json(audit_agy_path)
        tot_tok = sum(int(v.get("total_tokens", 0)) for v in d.get("variants", {}).values())
        live_tokens_by_trial["audit_agy"] = tot_tok
        out["audit_agy"] = {
            "driver": d.get("driver"),
            "model": d.get("model"),
            "n_tasks": d.get("n_tasks"),
            "repeats": d.get("repeats"),
            "total_tokens": tot_tok,
            "verdict": d.get("verdict"),
            "variants": {
                k: {
                    "char_count": v.get("char_count"),
                    "mean_score": v.get("mean_score"),
                    "total_tokens": v.get("total_tokens"),
                    "mean_tokens": v.get("ci", {}).get("total_tokens", {}).get("mean"),
                    "total_duration_seconds": v.get("total_duration_seconds"),
                    "mean_duration_seconds": v.get("ci", {}).get("duration_seconds", {}).get("mean"),
                }
                for k, v in d.get("variants", {}).items()
            },
            "comparisons": d.get("comparisons"),
        }

    prune_v2_path = real_trial_dir / "prune-agy-v2" / "prune_report.json"
    if prune_v2_path.is_file():
        d = _load_json(prune_v2_path)
        out["prune_agy_v2"] = {
            "driver": d.get("driver"),
            "model": d.get("model"),
            "n_tasks": d.get("n_tasks"),
            "original_chars": d.get("original_chars"),
            "final_chars": d.get("final_chars"),
            "char_reduction_pct": d.get("char_reduction_pct"),
            "full_baseline": d.get("full_baseline"),
            "confirmation": d.get("confirmation"),
            "restore_history": d.get("restore_history"),
            "sections": [
                {
                    "slug": s.get("slug"),
                    "heading": s.get("heading"),
                    "char_count": s.get("char_count"),
                    "classification": s.get("classification"),
                    "final_status": s.get("final_status"),
                    "token_effect_pct": s.get("token_effect_pct"),
                    "duration_effect_pct": s.get("duration_effect_pct"),
                }
                for s in d.get("sections", [])
            ],
        }
        # Record known baseline + confirmation tokens (LOO rounds not stored in prune_report.json)
        base_t = int((d.get("full_baseline") or {}).get("total_tokens") or 0)
        conf_t = int((d.get("confirmation") or {}).get("total_tokens") or 0)
        live_tokens_by_trial["prune_agy_v2_baseline_and_confirm"] = base_t + conf_t

    audit_codex_path = real_trial_dir / "audit-codex" / "audit_report.json"
    if audit_codex_path.is_file():
        d = _load_json(audit_codex_path)
        tot_tok = sum(int(v.get("total_tokens", 0)) for v in d.get("variants", {}).values())
        live_tokens_by_trial["audit_codex"] = tot_tok
        out["audit_codex"] = {
            "driver": d.get("driver"),
            "model": d.get("model"),
            "n_tasks": d.get("n_tasks"),
            "repeats": d.get("repeats"),
            "total_tokens": tot_tok,
            "verdict": d.get("verdict"),
            "variants": {
                k: {
                    "char_count": v.get("char_count"),
                    "mean_score": v.get("mean_score"),
                    "total_tokens": v.get("total_tokens"),
                    "mean_tokens": v.get("ci", {}).get("total_tokens", {}).get("mean"),
                    "total_duration_seconds": v.get("total_duration_seconds"),
                    "mean_duration_seconds": v.get("ci", {}).get("duration_seconds", {}).get("mean"),
                }
                for k, v in d.get("variants", {}).items()
            },
            "comparisons": d.get("comparisons"),
        }

    out["recorded_tokens_by_trial"] = live_tokens_by_trial
    out["recorded_tokens_total"] = sum(live_tokens_by_trial.values())
    return out


def _extract_v05_trial(v05_trial_dir: Path | None) -> dict[str, Any] | None:
    if v05_trial_dir is None or not v05_trial_dir.is_dir():
        return None
    out: dict[str, Any] = {"present": True}

    for key, fname in (("lint_self", "lint-self.json"), ("lint_radar", "lint-radar.json")):
        p = v05_trial_dir / fname
        if p.is_file():
            d = _load_json(p)
            out[key] = {
                "repo_name": d.get("repo_name"),
                "elapsed_ms": d.get("elapsed_ms"),
                "summary": d.get("summary"),
                "n_findings": len(d.get("findings", [])),
                "rule_ids": sorted({str(f.get("rule_id")) for f in d.get("findings", [])}),
            }

    for key, subdir in (("mine_self", "mine-self"), ("mine_radar", "mine-radar")):
        p = v05_trial_dir / subdir / "mine_report.json"
        if p.is_file():
            d = _load_json(p)
            out[key] = {
                "repo_name": d.get("repo_name"),
                "target_file": d.get("target_file"),
                "verified": d.get("verified"),
                "elapsed_seconds": d.get("elapsed_seconds"),
                "summary": d.get("summary"),
                "task_ids": [t.get("task_id") for t in d.get("tasks", [])],
            }

    for key, subdir in (("audit_self", "audit-self"), ("audit_radar", "audit-radar")):
        p = v05_trial_dir / subdir / "audit_report.json"
        if p.is_file():
            d = _load_json(p)
            out[key] = {
                "driver": d.get("driver"),
                "n_tasks": d.get("n_tasks"),
                "target_file": d.get("target_file"),
                "target_file_exists": d.get("target_file_exists"),
                "verdict": d.get("verdict"),
                "comparisons": d.get("comparisons"),
            }

    return out


# ---------------------------------------------------------------------------
# Main digest assembly
# ---------------------------------------------------------------------------


def build_digest(
    *,
    runs_dir: Path,
    real_trial_dir: Path | None = None,
    v05_trial_dir: Path | None = None,
) -> dict[str, Any]:
    """Build the complete v2.0 unified experimental and mechanistic digest."""
    if not runs_dir.is_dir():
        raise FileNotFoundError(f"runs_dir does not exist: {runs_dir}")

    # 1. Load 5 v1.1 live evolutions
    evolutions: dict[str, Any] = {}
    v11_ev_tokens = 0
    for eid in V11_EVOLUTION_IDS:
        summary_path = runs_dir / eid / "summary.json"
        if not summary_path.is_file():
            raise FileNotFoundError(f"Missing evolution summary: {summary_path}")
        ev_data = _load_json(summary_path)
        evolutions[eid] = ev_data
        v11_ev_tokens += int(ev_data["total_tokens"])

    # 2. v0.1 live held-out summary (exact compatibility with generate_paper_tables.py)
    v01_raw = _load_json(runs_dir / "live-2026-12-29" / "heldout_results.json")
    v01_live_heldout: dict[str, Any] = {}
    for key in ("h0", "textbook_baseline", "h_final"):
        rs = v01_raw[key]
        n = len(rs)
        passed = sum(1 for r in rs if r.get("passed"))
        tot_tok = sum(int(r.get("total_tokens", 0)) for r in rs)
        tot_dur = sum(float(r.get("duration_seconds", 0.0)) for r in rs)
        v01_live_heldout[key] = {
            "n": n,
            "passed": passed,
            "acc": round(passed / n, 6) if n else 0.0,
            "total_tokens": tot_tok,
            "mean_tokens": round(tot_tok / n, 2) if n else 0.0,
            "total_duration": round(tot_dur, 4),
            "mean_duration": round(tot_dur / n, 4) if n else 0.0,
        }

    # 3. Clean Claude partial baselines (80 runs: seed + textbook_baseline only)
    claude_partial_baselines: dict[str, Any] = {}
    v11_partial_tokens = 0
    v11_partial_runs = 0
    for alias, dirname in CLAUDE_PARTIAL_MAP:
        ab_summary = _load_json(runs_dir / dirname / "ablation_summary.json")
        raw = _load_json(runs_dir / dirname / "raw_results.json")
        clean_raw = {k: raw[k] for k in ("seed", "textbook_baseline") if k in raw}
        vmeta = {
            k: {
                "harness_name": ab_summary["variants"][k]["harness_name"],
                "content_hash": ab_summary["variants"][k]["content_hash"],
                "prompt_chars": ab_summary["variants"][k]["prompt_chars"],
            }
            for k in clean_raw
            if k in ab_summary.get("variants", {})
        }
        recomputed = compute_suite_summary_from_raw(
            ablation_id=dirname,
            raw_by_variant=clean_raw,
            task_ids=list(ab_summary["task_ids"]),
            driver=str(ab_summary.get("driver", "agy")),
            exec_model=str(ab_summary.get("exec_model", "claude-sonnet-5-5-low")),
            suite=str(ab_summary.get("suite", "hard")),
            split=str(ab_summary.get("split", "heldout")),
            repeats=int(ab_summary.get("repeats", 1)),
            variant_meta=vmeta,
        )
        claude_partial_baselines[alias] = recomputed
        v11_partial_tokens += int(recomputed["total_tokens"])
        v11_partial_runs += int(recomputed["total_runs"])

    # 4. Load all 7 v1.1 clean ablation/transfer suites + mechanistic telemetry
    ablations: dict[str, Any] = {}
    ood_splits_n20: dict[str, Any] = {}
    mechanistic_suites: dict[str, Any] = {}
    raw_store: dict[str, tuple[dict[str, list[dict[str, Any]]], str]] = {}

    v11_ab_tokens = 0
    v11_ab_runs = 0

    for aid in V11_CLEAN_ABLATION_IDS:
        ab_summary = _load_json(runs_dir / aid / "ablation_summary.json")
        raw = _load_json(runs_dir / aid / "raw_results.json")
        driver = str(ab_summary.get("driver", "agy"))
        task_ids = list(ab_summary["task_ids"])
        repeats = int(ab_summary.get("repeats", 1))
        exec_model = str(ab_summary.get("exec_model", ""))

        # Preserve exact v1.1 ablation_summary.json fields for 0-drift compatibility,
        # while computing mechanistic stats from raw_results.json.
        ablations[aid] = ab_summary
        raw_store[aid] = (raw, driver)
        v11_ab_tokens += sum(int(r.get("total_tokens", 0)) for rs in raw.values() for r in rs)
        v11_ab_runs += sum(len(rs) for rs in raw.values())

        vmeta = {
            k: {
                "harness_name": v.get("harness_name", k),
                "content_hash": v.get("content_hash", ""),
                "prompt_chars": v.get("prompt_chars", 0),
            }
            for k, v in ab_summary.get("variants", {}).items()
        }
        recomputed = compute_suite_summary_from_raw(
            ablation_id=aid,
            raw_by_variant=raw,
            task_ids=task_ids,
            driver=driver,
            exec_model=exec_model,
            suite=str(ab_summary.get("suite", "")),
            split=str(ab_summary.get("split", "heldout")),
            repeats=repeats,
            variant_meta=vmeta,
        )
        mechanistic_suites[aid] = compute_mechanistic_suite_entry(
            suite_id=aid,
            raw_by_variant=raw,
            task_ids=task_ids,
            driver=driver,
            exec_model=exec_model,
            repeats=repeats,
            computed_summary=recomputed,
        )
        if len(task_ids) == 20:
            ood_splits_n20[aid] = compute_ood_split(raw, driver=driver)

    # 5. Exp B1: Complete 4-variant Claude Sonnet 5.5 n=20 (merge n20 + n20-rest)
    exp_b1_tokens = 0
    exp_b1_runs = 0
    claude_n20_merged: dict[str, Any] | None = None
    b1_dir = runs_dir / "l2-transfer-claude-sonnet-n20-rest"
    if (b1_dir / "ablation_summary.json").is_file() and (b1_dir / "raw_results.json").is_file():
        b1_summary = _load_json(b1_dir / "ablation_summary.json")
        b1_raw = _load_json(b1_dir / "raw_results.json")
        ablations["l2-transfer-claude-sonnet-n20-rest"] = b1_summary
        exp_b1_tokens = sum(int(r.get("total_tokens", 0)) for rs in b1_raw.values() for r in rs)
        exp_b1_runs = sum(len(rs) for rs in b1_raw.values())

        # Merge l2-transfer-claude-sonnet-n20 (seed, ablation_session_only) +
        # l2-transfer-claude-sonnet-n20-rest (textbook_baseline, evolved) at task level
        base_n20_summary = ablations["l2-transfer-claude-sonnet-n20"]
        base_n20_raw, _ = raw_store["l2-transfer-claude-sonnet-n20"]
        base_tids = list(base_n20_summary["task_ids"])
        rest_tids = list(b1_summary["task_ids"])
        if base_tids != rest_tids:
            raise ValueError("Task ID mismatch between Claude n=20 base and rest suites")

        merged_raw: dict[str, list[dict[str, Any]]] = {}
        merged_vmeta: dict[str, dict[str, Any]] = {}
        for src_sum, src_raw in ((base_n20_summary, base_n20_raw), (b1_summary, b1_raw)):
            for vk, rows in src_raw.items():
                merged_raw[vk] = rows
                sv = src_sum.get("variants", {}).get(vk, {})
                merged_vmeta[vk] = {
                    "harness_name": sv.get("harness_name", vk),
                    "content_hash": sv.get("content_hash", ""),
                    "prompt_chars": sv.get("prompt_chars", 0),
                }

        claude_n20_merged = compute_suite_summary_from_raw(
            ablation_id="l2-transfer-claude-sonnet-n20-merged",
            raw_by_variant=merged_raw,
            task_ids=base_tids,
            driver="agy",
            exec_model=str(base_n20_summary.get("exec_model", "claude-sonnet-5-5-low")),
            suite="hard_v2",
            split="heldout",
            repeats=1,
            variant_meta=merged_vmeta,
        )
        ablations["l2-transfer-claude-sonnet-n20-merged"] = claude_n20_merged
        ood_splits_n20["l2-transfer-claude-sonnet-n20-merged"] = compute_ood_split(
            merged_raw, driver="agy"
        )
        mechanistic_suites["l2-transfer-claude-sonnet-n20-merged"] = compute_mechanistic_suite_entry(
            suite_id="l2-transfer-claude-sonnet-n20-merged",
            raw_by_variant=merged_raw,
            task_ids=base_tids,
            driver="agy",
            exec_model=str(base_n20_summary.get("exec_model", "claude-sonnet-5-5-low")),
            repeats=1,
            computed_summary=claude_n20_merged,
        )
        raw_store["l2-transfer-claude-sonnet-n20-rest"] = (b1_raw, "agy")

    # 6. Exp B2: Codex n=8 4-variant transfer (3rd model family + 2nd runtime)
    exp_b2_tokens = 0
    exp_b2_runs = 0
    codex_n8: dict[str, Any] | None = None
    b2_dir = runs_dir / "l3-transfer-codex-n8"
    if (b2_dir / "ablation_summary.json").is_file() and (b2_dir / "raw_results.json").is_file():
        b2_summary = _load_json(b2_dir / "ablation_summary.json")
        b2_raw = _load_json(b2_dir / "raw_results.json")
        b2_tids = list(b2_summary["task_ids"])
        b2_vmeta = {
            k: {
                "harness_name": v.get("harness_name", k),
                "content_hash": v.get("content_hash", ""),
                "prompt_chars": v.get("prompt_chars", 0),
            }
            for k, v in b2_summary.get("variants", {}).items()
        }
        codex_n8 = compute_suite_summary_from_raw(
            ablation_id="l3-transfer-codex-n8",
            raw_by_variant=b2_raw,
            task_ids=b2_tids,
            driver=str(b2_summary.get("driver", "codex")),
            exec_model=str(b2_summary.get("exec_model", "")),
            suite=str(b2_summary.get("suite", "hard")),
            split=str(b2_summary.get("split", "heldout")),
            repeats=int(b2_summary.get("repeats", 1)),
            variant_meta=b2_vmeta,
        )
        codex_n8["attempts_summary"] = [
            {
                "variant": vk,
                "task_id": str(r.get("task_id", "")),
                "status": str(r.get("status", "")),
                "passed": bool(r.get("passed", False)),
                "num_turns": int(r.get("num_turns", 0)),
                "total_tokens": int(r.get("total_tokens", 0)),
                "cache_read_tokens": int(r.get("cache_read_tokens", 0)),
                "duration_seconds": round(float(r.get("duration_seconds", 0.0)), 3),
            }
            for vk in codex_n8["selected_variants"]
            for r in b2_raw[vk]
        ]
        ablations["l3-transfer-codex-n8"] = codex_n8
        mechanistic_suites["l3-transfer-codex-n8"] = compute_mechanistic_suite_entry(
            suite_id="l3-transfer-codex-n8",
            raw_by_variant=b2_raw,
            task_ids=b2_tids,
            driver=str(b2_summary.get("driver", "codex")),
            exec_model=str(b2_summary.get("exec_model", "")),
            repeats=int(b2_summary.get("repeats", 1)),
            computed_summary=codex_n8,
        )
        raw_store["l3-transfer-codex-n8"] = (b2_raw, "codex")
        exp_b2_tokens = int(codex_n8["total_tokens"])
        exp_b2_runs = int(codex_n8["total_runs"])

    # 7. Pooled correlations across all non-overlapping clean ablation/transfer runs
    pooled_all: list[tuple[dict[str, Any], str]] = []
    pooled_agy: list[tuple[dict[str, Any], str]] = []
    pooled_codex: list[tuple[dict[str, Any], str]] = []
    for sid, (rmap, drv) in raw_store.items():
        for rows in rmap.values():
            for r in rows:
                pooled_all.append((r, drv))
                if drv == "agy":
                    pooled_agy.append((r, drv))
                elif drv == "codex":
                    pooled_codex.append((r, drv))

    def _corr_for_pool(pool: list[tuple[dict[str, Any], str]]) -> dict[str, Any]:
        turns = [float(r.get("num_turns", 0)) for r, _ in pool]
        toks = [float(r.get("total_tokens", 0)) for r, _ in pool]
        durs = [float(r.get("duration_seconds", 0.0)) for r, _ in pool]
        caches = [float(r.get("cache_read_tokens", 0)) for r, _ in pool]
        outs = [float(r.get("output_tokens", 0)) for r, _ in pool]
        return {
            "n_attempts": len(pool),
            "num_turns_vs_total_tokens": correlation_bundle(turns, toks),
            "num_turns_vs_duration_seconds": correlation_bundle(turns, durs),
            "cache_read_tokens_vs_total_tokens": correlation_bundle(caches, toks),
            "cache_read_tokens_vs_duration_seconds": correlation_bundle(caches, durs),
            "output_tokens_vs_duration_seconds": correlation_bundle(outs, durs),
        }

    # 8. Baseline Verbosity Headroom law (cross-tier correlation)
    headroom_models_n20: list[tuple[str, str]] = [
        ("Gemini Carbon", "l2-ablation-gemini-carbon-n20"),
        ("Gemini Helium", "l2-transfer-gemini-helium-n20"),
        ("Gemini Hydrogen", "l2-transfer-gemini-hydrogen-n20"),
        ("Gemini Neon", "l2-transfer-gemini-neon-n20"),
        (
            "Claude Sonnet 5.5",
            "l2-transfer-claude-sonnet-n20-merged"
            if claude_n20_merged is not None
            else "l2-transfer-claude-sonnet-n20",
        ),
    ]
    headroom_points: list[dict[str, Any]] = []
    for label, sid in headroom_models_n20:
        ab = ablations[sid]
        mech = mechanistic_suites[sid]
        seed_tok = float(ab["variants"]["seed"]["ci"]["total_tokens"]["mean"])
        so_delta = float(ab["variants"]["ablation_session_only"]["vs_seed"]["token_delta_pct"])
        seed_cache = float(mech["variants"]["seed"]["mean_cache_read_tokens"])
        so_cache_delta = float(mech["variants"]["ablation_session_only"]["cache_read_delta_pct_vs_seed"])
        headroom_points.append(
            {
                "model": label,
                "suite_id": sid,
                "seed_mean_tokens": round(seed_tok, 2),
                "session_only_token_delta_pct": round(so_delta, 2),
                "seed_mean_cache_read_tokens": round(seed_cache, 2),
                "session_only_cache_read_delta_pct": round(so_cache_delta, 2),
            }
        )

    baseline_verbosity_headroom: dict[str, Any] = {
        "n20_five_models": {
            "points": headroom_points,
            "seed_tokens_vs_session_only_delta_pct": correlation_bundle(
                [p["seed_mean_tokens"] for p in headroom_points],
                [p["session_only_token_delta_pct"] for p in headroom_points],
            ),
            "seed_cache_reads_vs_session_only_cache_delta_pct": correlation_bundle(
                [p["seed_mean_cache_read_tokens"] for p in headroom_points],
                [p["session_only_cache_read_delta_pct"] for p in headroom_points],
            ),
        },
        "gemini_four_tiers": {
            "seed_tokens_vs_session_only_delta_pct": correlation_bundle(
                [p["seed_mean_tokens"] for p in headroom_points[:4]],
                [p["session_only_token_delta_pct"] for p in headroom_points[:4]],
            ),
        },
    }
    if codex_n8 is not None:
        c_seed = float(codex_n8["variants"]["seed"]["ci"]["total_tokens"]["mean"])
        c_so_delta = float(codex_n8["variants"]["ablation_session_only"]["vs_seed"]["token_delta_pct"])
        baseline_verbosity_headroom["codex_n8_reference_point"] = {
            "model": "Codex CLI (n=8, gross input tokens)",
            "suite_id": "l3-transfer-codex-n8",
            "seed_mean_tokens": round(c_seed, 2),
            "session_only_token_delta_pct": round(c_so_delta, 2),
        }

    # 9. Token break-even calculation for evolving h_r2 (l1-steered-gemini-hard)
    evo_cost_tokens = int(evolutions["l1-steered-gemini-hard"]["total_tokens"])
    breakeven_targets: list[tuple[str, str]] = [
        ("Gemini Carbon (n=20)", "l2-ablation-gemini-carbon-n20"),
        ("Gemini Helium (n=20)", "l2-transfer-gemini-helium-n20"),
        ("Gemini Hydrogen (n=20)", "l2-transfer-gemini-hydrogen-n20"),
        ("Gemini Neon (n=20)", "l2-transfer-gemini-neon-n20"),
        (
            "Claude Sonnet 5.5 (n=20)",
            "l2-transfer-claude-sonnet-n20-merged"
            if claude_n20_merged is not None
            else "l2-transfer-claude-sonnet-n20",
        ),
        ("Claude Sonnet 5.5 (n=8)", "l2-transfer-claude-sonnet-n8"),
    ]
    if codex_n8 is not None:
        breakeven_targets.append(("Codex CLI (n=8)", "l3-transfer-codex-n8"))

    def _breakeven_tasks(cost: int, savings_per_task: float) -> int | None:
        if savings_per_task <= 0.0:
            return None
        return int(math.ceil(cost / savings_per_task))

    breakeven_rows: dict[str, Any] = {}
    for label, sid in breakeven_targets:
        vs = ablations[sid]["variants"]
        seed_m = float(vs["seed"]["ci"]["total_tokens"]["mean"])
        so_m = float(vs["ablation_session_only"]["ci"]["total_tokens"]["mean"])
        tb_m = float(vs["textbook_baseline"]["ci"]["total_tokens"]["mean"]) if "textbook_baseline" in vs else None
        ev_m = float(vs["evolved"]["ci"]["total_tokens"]["mean"]) if "evolved" in vs else None

        sav_so_seed = round(seed_m - so_m, 2)
        sav_so_tb = round(tb_m - so_m, 2) if tb_m is not None else None
        sav_ev_seed = round(seed_m - ev_m, 2) if ev_m is not None else None
        breakeven_rows[sid] = {
            "label": label,
            "seed_mean_tokens": round(seed_m, 2),
            "session_only_mean_tokens": round(so_m, 2),
            "textbook_mean_tokens": round(tb_m, 2) if tb_m is not None else None,
            "evolved_mean_tokens": round(ev_m, 2) if ev_m is not None else None,
            "savings_per_task_session_only_vs_seed": sav_so_seed,
            "breakeven_tasks_session_only_vs_seed": _breakeven_tasks(evo_cost_tokens, sav_so_seed),
            "savings_per_task_session_only_vs_textbook": sav_so_tb,
            "breakeven_tasks_session_only_vs_textbook": (
                _breakeven_tasks(evo_cost_tokens, sav_so_tb) if sav_so_tb is not None else None
            ),
            "savings_per_task_evolved_vs_seed": sav_ev_seed,
            "breakeven_tasks_evolved_vs_seed": (
                _breakeven_tasks(evo_cost_tokens, sav_ev_seed) if sav_ev_seed is not None else None
            ),
        }

    # 10. Real-repo trials (listed separately from benchmark clean totals)
    real_repo_trials = {
        "tech_sentiment_radar": _extract_real_trial(real_trial_dir),
        "agentmd_v05": _extract_v05_trial(v05_trial_dir),
    }

    # 11. Grand clean token accounting
    v11_total_clean_tokens = v11_ev_tokens + v11_ab_tokens + v11_partial_tokens
    v2_benchmark_total_clean_tokens = v11_total_clean_tokens + exp_b1_tokens + exp_b2_tokens
    v11_eval_runs = v11_ab_runs + v11_partial_runs
    v2_eval_runs = v11_eval_runs + exp_b1_runs + exp_b2_runs

    token_accounting = {
        "v1_1_evolutions_tokens": v11_ev_tokens,
        "v1_1_evolutions_count": len(V11_EVOLUTION_IDS),
        "v1_1_clean_ablations_tokens": v11_ab_tokens,
        "v1_1_clean_ablations_runs": v11_ab_runs,
        "v1_1_claude_partial_baselines_tokens": v11_partial_tokens,
        "v1_1_claude_partial_baselines_runs": v11_partial_runs,
        "v1_1_total_clean_tokens": v11_total_clean_tokens,
        "v1_1_total_eval_runs": v11_eval_runs,
        "exp_b1_claude_n20_rest_tokens": exp_b1_tokens,
        "exp_b1_claude_n20_rest_runs": exp_b1_runs,
        "exp_b2_codex_n8_tokens": exp_b2_tokens,
        "exp_b2_codex_n8_runs": exp_b2_runs,
        "v2_benchmark_total_clean_tokens": v2_benchmark_total_clean_tokens,
        "v2_benchmark_total_eval_runs": v2_eval_runs,
        "real_repo_trials_recorded_tokens_separate": (
            int(real_repo_trials["tech_sentiment_radar"]["recorded_tokens_total"])
            if real_repo_trials["tech_sentiment_radar"]
            else 0
        ),
        "real_repo_trials_breakdown_separate": (
            real_repo_trials["tech_sentiment_radar"]["recorded_tokens_by_trial"]
            if real_repo_trials["tech_sentiment_radar"]
            else {}
        ),
    }

    return {
        "schema_version": "2.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "token_accounting": token_accounting,
        "evolutions": evolutions,
        "v01_live_heldout": v01_live_heldout,
        "claude_partial_baselines": claude_partial_baselines,
        "ablations": ablations,
        "ood_splits_n20": ood_splits_n20,
        "claude_sonnet_n20_merged": claude_n20_merged,
        "codex_n8": codex_n8,
        "mechanistic_telemetry": {
            "suites": mechanistic_suites,
            "pooled_correlations": {
                "all_clean_runs": _corr_for_pool(pooled_all),
                "agy_clean_runs": _corr_for_pool(pooled_agy),
                "codex_clean_runs": _corr_for_pool(pooled_codex),
                "codex_completed_runs": _corr_for_pool(
                    [(r, drv) for r, drv in pooled_codex if r.get("status") == "SUCCESS"]
                ),
                "agy_completed_runs": _corr_for_pool(
                    [(r, drv) for r, drv in pooled_agy if r.get("status") == "SUCCESS"]
                ),
            },
            "baseline_verbosity_headroom": baseline_verbosity_headroom,
            "token_breakeven": {
                "evolution_source": "l1-steered-gemini-hard",
                "evolution_total_tokens": evo_cost_tokens,
                "by_tier": breakeven_rows,
            },
        },
        "real_repo_trials": real_repo_trials,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build unified Paper v2.0 experimental and mechanistic JSON digest."
    )
    parser.add_argument(
        "--runs-dir",
        required=True,
        help="Path to agy-rsi-lab runs directory containing live evolution and ablation outputs.",
    )
    parser.add_argument(
        "--real-trial-dir",
        default=None,
        help="Optional path to real-repo tech-sentiment-radar trial directory.",
    )
    parser.add_argument(
        "--v05-trial-dir",
        default=None,
        help="Optional path to agentmd v0.5 lint/mine/audit trial directory.",
    )
    parser.add_argument(
        "--out",
        required=True,
        help="Output path for all_metrics_digest_v2.json.",
    )
    args = parser.parse_args(argv)

    digest = build_digest(
        runs_dir=Path(args.runs_dir).resolve(),
        real_trial_dir=Path(args.real_trial_dir).resolve() if args.real_trial_dir else None,
        v05_trial_dir=Path(args.v05_trial_dir).resolve() if args.v05_trial_dir else None,
    )

    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(digest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    ta = digest["token_accounting"]
    print(f"Wrote v2.0 digest -> {out_path}")
    print(
        f"  v1.1 clean tokens: {ta['v1_1_total_clean_tokens']:,} "
        f"(5 evolutions + {ta['v1_1_total_eval_runs']} eval runs)"
    )
    print(
        f"  Exp B1 (Claude n=20 rest): {ta['exp_b1_claude_n20_rest_tokens']:,} tokens "
        f"({ta['exp_b1_claude_n20_rest_runs']} runs)"
    )
    print(
        f"  Exp B2 (Codex n=8):        {ta['exp_b2_codex_n8_tokens']:,} tokens "
        f"({ta['exp_b2_codex_n8_runs']} runs)"
    )
    print(
        f"  v2.0 benchmark grand total: {ta['v2_benchmark_total_clean_tokens']:,} tokens "
        f"(5 evolutions + {ta['v2_benchmark_total_eval_runs']} eval runs)"
    )
    print(
        f"  Real-repo trials (separate): {ta['real_repo_trials_recorded_tokens_separate']:,} recorded tokens"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
