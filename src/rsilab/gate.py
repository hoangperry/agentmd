"""Locked RSIBench-style acceptance gate (accuracy & Pareto), split isolation, and causal tracking."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
import json
import re
from typing import Any

from rsilab.harness import validate_harness_files
from rsilab.models import AttemptResult, GateDecision, HarnessSnapshot, RoundRecord

CANONICAL_CLUSTERS: tuple[str, ...] = (
    "spec_edge_case",
    "final_state_violation",
    "runtime_or_syntax",
    "timeout_or_driver",
)

VALID_GATE_MODES: frozenset[str] = frozenset({"accuracy", "pareto"})


def assert_train_only(
    results: Iterable[AttemptResult],
    known_heldout_ids: set[str],
) -> None:
    """Hard split-isolation guard: reject any held-out or non-train result immediately."""
    for res in results:
        if res.split != "train":
            raise ValueError(
                f"Split isolation violation: result for '{res.task_id}' has split='{res.split}', expected 'train'"
            )
        if res.task_id in known_heldout_ids:
            raise ValueError(
                f"Split isolation violation: held-out task_id '{res.task_id}' leaked into train feedback"
            )


def _sanitize_excerpt(text: str, max_len: int = 240) -> str:
    cleaned = " ".join((text or "").split())
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3] + "..."
    return cleaned


def assert_prior_rounds_train_only(
    prior_rounds: Iterable[dict[str, Any]],
    known_heldout_ids: set[str],
) -> None:
    """Hard split-isolation guard: reject any held-out task ID leaking into prior_rounds."""
    heldout_tokens = sorted(hid for hid in known_heldout_ids if isinstance(hid, str) and hid)
    if not heldout_tokens:
        return
    patterns: list[tuple[str, re.Pattern[str]]] = [
        (
            hid,
            re.compile(r"(?<![A-Za-z0-9_])" + re.escape(hid) + r"(?![A-Za-z0-9_])", re.IGNORECASE),
        )
        for hid in heldout_tokens
    ]
    for item in prior_rounds:
        for field_name in ("regressed_tasks", "improved_tasks"):
            vals = item.get(field_name) or []
            for tid in vals:
                tid_str = str(tid)
                for hid, pat in patterns:
                    if pat.search(tid_str):
                        raise ValueError(
                            f"Split isolation violation: held-out task_id '{hid}' leaked into prior_rounds.{field_name}"
                        )
        serialized = json.dumps(item, sort_keys=True)
        for hid, pat in patterns:
            if pat.search(serialized):
                raise ValueError(
                    f"Split isolation violation: held-out task_id '{hid}' leaked into prior_rounds payload"
                )


def summarize_round_for_meta(
    record: RoundRecord,
    known_heldout_ids: set[str],
) -> dict[str, Any]:
    """Build a sanitized, strictly train-only summary of one completed round for Meta-AGY steering."""
    gd = record.gate_decision
    if gd is not None:
        reasons = [_sanitize_excerpt(r, max_len=240) for r in gd.reasons]
        acceptance_type = gd.acceptance_type
        regressed_tasks = list(gd.regressed_tasks)
        improved_tasks = list(gd.improved_tasks)
        token_delta_pct = gd.token_delta_pct
        duration_delta_pct = gd.duration_delta_pct
    else:
        reasons = [_sanitize_excerpt(e, max_len=240) for e in record.patch_errors]
        acceptance_type = "rejected"
        regressed_tasks = []
        improved_tasks = []
        token_delta_pct = 0.0
        duration_delta_pct = 0.0

    entry: dict[str, Any] = {
        "round_index": record.round_index,
        "patch_valid": record.patch_valid,
        "patch_errors": [_sanitize_excerpt(e, max_len=240) for e in record.patch_errors],
        "accepted": bool(record.promoted),
        "acceptance_type": acceptance_type,
        "reasons": reasons,
        "regressed_tasks": regressed_tasks,
        "improved_tasks": improved_tasks,
        "token_delta_pct": token_delta_pct,
        "duration_delta_pct": duration_delta_pct,
        "rationale": _sanitize_excerpt(record.rationale, max_len=240),
    }
    assert_prior_rounds_train_only([entry], known_heldout_ids)
    return entry


def build_costliest_tasks(
    results: list[AttemptResult],
    known_heldout_ids: set[str],
    *,
    top_k: int = 8,
) -> list[dict[str, Any]]:
    """Rank strictly train-only tasks by total tokens and duration for Pareto optimization."""
    assert_train_only(results, known_heldout_ids)
    by_task: dict[str, list[AttemptResult]] = defaultdict(list)
    for res in results:
        by_task[res.task_id].append(res)

    leaderboard: list[dict[str, Any]] = []
    for task_id, items in by_task.items():
        n = len(items)
        total_tokens = sum(r.total_tokens for r in items)
        total_dur = sum(r.duration_seconds for r in items)
        mean_score = sum(r.score for r in items) / n
        mean_turns = sum(r.num_turns for r in items) / n
        leaderboard.append(
            {
                "task_id": task_id,
                "family": items[0].family,
                "mean_score": round(mean_score, 4),
                "total_tokens": total_tokens,
                "mean_tokens": round(total_tokens / n, 1),
                "total_duration_seconds": round(total_dur, 3),
                "mean_duration_seconds": round(total_dur / n, 3),
                "mean_turns": round(mean_turns, 2),
            }
        )

    leaderboard.sort(
        key=lambda row: (-row["total_tokens"], -row["total_duration_seconds"], row["task_id"])
    )
    return leaderboard[:top_k]


def build_meta_feedback(
    results: list[AttemptResult],
    known_heldout_ids: set[str],
    *,
    include_costliest: bool = False,
    top_k_costliest: int = 8,
) -> dict[str, Any]:
    """Build sanitized, strictly train-only clustered failure feedback for Meta-AGY."""
    assert_train_only(results, known_heldout_ids)

    by_cluster: dict[str, list[dict[str, Any]]] = {c: [] for c in CANONICAL_CLUSTERS}
    by_task: dict[str, list[AttemptResult]] = defaultdict(list)
    for res in results:
        by_task[res.task_id].append(res)

    passed_tasks: list[str] = []
    failed_tasks: list[str] = []
    wrapper_invocations = 0

    for res in results:
        if res.tool_wrapper_invoked:
            wrapper_invocations += 1
        if not res.passed:
            cluster = res.error_cluster if res.error_cluster in by_cluster else "spec_edge_case"
            by_cluster[cluster].append(
                {
                    "task_id": res.task_id,
                    "family": res.family,
                    "repeat_index": res.repeat_index,
                    "assertions_passed": res.assertions_passed,
                    "assertions_total": res.assertions_total,
                    "final_state_clean": res.final_state_clean,
                    "tool_wrapper_invoked": res.tool_wrapper_invoked,
                    "error_excerpt": _sanitize_excerpt(res.error_excerpt),
                }
            )

    for task_id in sorted(by_task):
        mean_score = sum(r.score for r in by_task[task_id]) / len(by_task[task_id])
        if mean_score >= 1.0:
            passed_tasks.append(task_id)
        else:
            failed_tasks.append(task_id)

    total_attempts = len(results)
    mean_pass = (sum(r.score for r in results) / total_attempts) if total_attempts else 0.0

    feedback: dict[str, Any] = {
        "split": "train",
        "total_attempts": total_attempts,
        "train_mean_score": round(mean_pass, 4),
        "passed_tasks": passed_tasks,
        "failed_tasks": failed_tasks,
        "tool_wrapper_invocation_rate": round(
            wrapper_invocations / total_attempts, 4
        )
        if total_attempts
        else 0.0,
        "failure_clusters": {k: v for k, v in by_cluster.items() if v},
    }

    if include_costliest:
        feedback["total_train_tokens"] = sum(r.total_tokens for r in results)
        feedback["total_train_duration_seconds"] = round(
            sum(r.duration_seconds for r in results), 3
        )
        feedback["costliest_tasks"] = build_costliest_tasks(
            results, known_heldout_ids, top_k=top_k_costliest
        )

    return feedback


def _per_task_means(results: list[AttemptResult]) -> dict[str, float]:
    grouped: dict[str, list[float]] = defaultdict(list)
    for res in results:
        grouped[res.task_id].append(float(res.score))
    return {
        tid: (sum(scores) / len(scores))
        for tid, scores in sorted(grouped.items())
    }


def evaluate_candidate(
    current_harness: HarnessSnapshot,
    candidate_harness: HarnessSnapshot,
    current_results: list[AttemptResult],
    candidate_results: list[AttemptResult],
    known_heldout_ids: set[str],
    *,
    min_improved: int = 1,
    gate_mode: str = "accuracy",
    min_efficiency_gain: float = 0.15,
    extra_candidate_paths: Iterable[str] | None = None,
) -> GateDecision:
    """Evaluate a candidate harness against locked RSIBench-style acceptance rules."""
    if gate_mode not in VALID_GATE_MODES:
        raise ValueError(f"Invalid gate_mode '{gate_mode}'; expected one of {sorted(VALID_GATE_MODES)}")
    if min_efficiency_gain < 0.0 or min_efficiency_gain >= 1.0:
        raise ValueError("min_efficiency_gain must be in [0.0, 1.0)")

    assert_train_only(current_results, known_heldout_ids)
    assert_train_only(candidate_results, known_heldout_ids)

    validation_errors = validate_harness_files(
        candidate_harness.files,
        extra_paths=extra_candidate_paths,
    )
    tool_wrapper_modified = (
        current_harness.files.get("tool_wrapper.py", "")
        != candidate_harness.files.get("tool_wrapper.py", "")
    )

    curr_scores = _per_task_means(current_results)
    cand_scores = _per_task_means(candidate_results)
    all_task_ids = sorted(set(curr_scores) | set(cand_scores))

    current_mean = (
        sum(curr_scores.values()) / len(curr_scores) if curr_scores else 0.0
    )
    candidate_mean = (
        sum(cand_scores.values()) / len(cand_scores) if cand_scores else 0.0
    )
    delta = round(candidate_mean - current_mean, 6)

    improved_tasks: list[str] = []
    regressed_tasks: list[str] = []
    unchanged_tasks: list[str] = []

    for tid in all_task_ids:
        c_val = curr_scores.get(tid, 0.0)
        n_val = cand_scores.get(tid, 0.0)
        if c_val == 1.0 and n_val < 1.0:
            regressed_tasks.append(tid)
        elif n_val > c_val:
            improved_tasks.append(tid)
        else:
            unchanged_tasks.append(tid)

    # Train-only efficiency deltas (negative delta_pct means savings / faster).
    curr_tokens = sum(r.total_tokens for r in current_results)
    cand_tokens = sum(r.total_tokens for r in candidate_results)
    token_reduction_ratio = (
        (curr_tokens - cand_tokens) / curr_tokens if curr_tokens > 0 else 0.0
    )
    token_delta_pct = (
        round(((cand_tokens - curr_tokens) / curr_tokens) * 100.0, 2)
        if curr_tokens > 0
        else 0.0
    )

    curr_duration = sum(r.duration_seconds for r in current_results)
    cand_duration = sum(r.duration_seconds for r in candidate_results)
    duration_reduction_ratio = (
        (curr_duration - cand_duration) / curr_duration if curr_duration > 0 else 0.0
    )
    duration_delta_pct = (
        round(((cand_duration - curr_duration) / curr_duration) * 100.0, 2)
        if curr_duration > 0
        else 0.0
    )

    # Causal Activation Rate across passing and newly-passing train rollouts.
    passing_rollouts = [r for r in candidate_results if r.passed]
    causal_activation_rate = (
        sum(1 for r in passing_rollouts if r.tool_wrapper_invoked) / len(passing_rollouts)
        if passing_rollouts
        else 0.0
    )

    improved_set = set(improved_tasks)
    newly_passing_rollouts = [
        r for r in candidate_results if r.passed and r.task_id in improved_set
    ]
    newly_passing_wrapper_rate: float | None = None
    if newly_passing_rollouts:
        newly_passing_wrapper_rate = sum(
            1 for r in newly_passing_rollouts if r.tool_wrapper_invoked
        ) / len(newly_passing_rollouts)

    warnings: list[str] = []
    if tool_wrapper_modified:
        if newly_passing_rollouts and newly_passing_wrapper_rate == 0.0:
            warnings.append("possible_non_causal_lift")
        elif not newly_passing_rollouts and passing_rollouts and causal_activation_rate == 0.0:
            warnings.append("possible_non_causal_lift")

    hard_reasons: list[str] = []
    if validation_errors:
        hard_reasons.extend(validation_errors)

    if set(curr_scores.keys()) != set(cand_scores.keys()):
        hard_reasons.append("Mismatched task sets between current and candidate train results")

    if regressed_tasks:
        hard_reasons.append(
            "Zero-regression veto triggered on previously passing tasks: "
            + ", ".join(regressed_tasks)
        )

    reasons: list[str] = list(hard_reasons)
    accepted = False
    acceptance_type = "rejected"

    if gate_mode == "accuracy":
        if candidate_mean <= current_mean:
            reasons.append(
                f"No strict mean lift: candidate={candidate_mean:.4f} <= current={current_mean:.4f}"
            )
        if len(improved_tasks) < min_improved:
            reasons.append(
                f"Insufficient improved tasks: {len(improved_tasks)} < {min_improved}"
            )
        if len(reasons) == 0:
            accepted = True
            acceptance_type = "accuracy"
            reasons.append(
                f"Accepted: train mean +{delta * 100:.2f}pp ({len(improved_tasks)} improved, 0 regressions)"
            )
    else:
        # Pareto mode: hard checks & Zero-Regression Veto apply FIRST.
        if not hard_reasons:
            accuracy_dominant = (
                candidate_mean > current_mean and len(improved_tasks) >= min_improved
            )
            eff_threshold = min_efficiency_gain
            pareto_efficient = candidate_mean >= current_mean and (
                round(token_reduction_ratio, 12) >= eff_threshold
                or round(duration_reduction_ratio, 12) >= eff_threshold
            )
            if accuracy_dominant:
                accepted = True
                acceptance_type = "accuracy"
                reasons.append(
                    f"Accepted (accuracy): train mean +{delta * 100:.2f}pp "
                    f"({len(improved_tasks)} improved, 0 regressions; "
                    f"tokens {token_delta_pct:+.1f}%, duration {duration_delta_pct:+.1f}%)"
                )
            elif pareto_efficient:
                accepted = True
                acceptance_type = "pareto_efficiency"
                reasons.append(
                    f"Accepted (pareto_efficiency): train mean {candidate_mean:.4f} >= {current_mean:.4f}, "
                    f"tokens {token_delta_pct:+.1f}%, duration {duration_delta_pct:+.1f}% "
                    f"(threshold >= {eff_threshold * 100:.1f}% reduction, 0 regressions)"
                )
            else:
                if candidate_mean < current_mean:
                    reasons.append(
                        f"Mean score decreased: candidate={candidate_mean:.4f} < current={current_mean:.4f}"
                    )
                else:
                    reasons.append(
                        f"No Pareto dominance: mean delta {delta * 100:+.2f}pp, "
                        f"tokens {token_delta_pct:+.1f}%, duration {duration_delta_pct:+.1f}% "
                        f"(need accuracy lift or >= {eff_threshold * 100:.1f}% token/duration reduction)"
                    )

    return GateDecision(
        accepted=accepted,
        reasons=reasons,
        current_mean=round(current_mean, 6),
        candidate_mean=round(candidate_mean, 6),
        delta=delta,
        improved_tasks=improved_tasks,
        regressed_tasks=regressed_tasks,
        unchanged_tasks=unchanged_tasks,
        causal_activation_rate=round(causal_activation_rate, 4),
        newly_passing_wrapper_rate=(
            round(newly_passing_wrapper_rate, 4)
            if newly_passing_wrapper_rate is not None
            else None
        ),
        tool_wrapper_modified=tool_wrapper_modified,
        warnings=warnings,
        token_delta_pct=token_delta_pct,
        duration_delta_pct=duration_delta_pct,
        acceptance_type=acceptance_type,
        gate_mode=gate_mode,
    )
