"""Locked RSIBench-style acceptance gate, split isolation, and causal tracking."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from rsilab.harness import validate_harness_files
from rsilab.models import AttemptResult, GateDecision, HarnessSnapshot

CANONICAL_CLUSTERS: tuple[str, ...] = (
    "spec_edge_case",
    "final_state_violation",
    "runtime_or_syntax",
    "timeout_or_driver",
)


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


def build_meta_feedback(
    results: list[AttemptResult],
    known_heldout_ids: set[str],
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

    return {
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
    extra_candidate_paths: Iterable[str] | None = None,
) -> GateDecision:
    """Evaluate a candidate harness against locked RSIBench-style acceptance rules."""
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

    reasons: list[str] = []
    if validation_errors:
        reasons.extend(validation_errors)

    if set(curr_scores.keys()) != set(cand_scores.keys()):
        reasons.append("Mismatched task sets between current and candidate train results")

    if candidate_mean <= current_mean:
        reasons.append(
            f"No strict mean lift: candidate={candidate_mean:.4f} <= current={current_mean:.4f}"
        )

    if len(improved_tasks) < min_improved:
        reasons.append(
            f"Insufficient improved tasks: {len(improved_tasks)} < {min_improved}"
        )

    if regressed_tasks:
        reasons.append(
            "Zero-regression veto triggered on previously passing tasks: "
            + ", ".join(regressed_tasks)
        )

    accepted = len(reasons) == 0
    if accepted:
        reasons.append(
            f"Accepted: train mean +{delta * 100:.2f}pp ({len(improved_tasks)} improved, 0 regressions)"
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
    )
