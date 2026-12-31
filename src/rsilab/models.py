"""Core data models for agy-rsi-lab."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class TaskSpec:
    """Immutable metadata for a frozen benchmark task."""

    task_id: str
    split: str  # "train" or "heldout"
    family: str
    task_dir: Path
    spec_path: Path
    starter_dir: Path
    verify_script: Path
    suite: str = "standard"  # "standard" or "hard"

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "split": self.split,
            "suite": self.suite,
            "family": self.family,
            "task_dir": str(self.task_dir),
        }


@dataclass
class AttemptResult:
    """Telemetry and grading result for one task rollout."""

    task_id: str
    split: str
    family: str
    harness_name: str
    repeat_index: int
    passed: bool
    score: float
    assertions_passed: int
    assertions_total: int
    duration_seconds: float
    num_turns: int
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    cache_read_tokens: int
    total_tokens: int
    final_state_clean: bool
    tool_wrapper_invoked: bool
    error_cluster: str
    error_excerpt: str
    status: str
    exit_code: int
    tokens_available: bool = True
    cost_usd: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AttemptResult:
        return cls(**data)


@dataclass(frozen=True)
class HarnessSnapshot:
    """Immutable snapshot of a 3-file mutable harness plus read-only provenance."""

    name: str
    harness_dir: str
    files: dict[str, str]
    content_hash: str
    meta: dict[str, Any] = field(default_factory=dict)
    prompt_chars: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "harness_dir": self.harness_dir,
            "content_hash": self.content_hash,
            "prompt_chars": self.prompt_chars,
            "meta": self.meta,
        }


@dataclass
class GateDecision:
    """Result of evaluating a candidate harness against the locked acceptance gate."""

    accepted: bool
    reasons: list[str]
    current_mean: float
    candidate_mean: float
    delta: float
    improved_tasks: list[str]
    regressed_tasks: list[str]
    unchanged_tasks: list[str]
    causal_activation_rate: float
    newly_passing_wrapper_rate: float | None
    tool_wrapper_modified: bool
    warnings: list[str] = field(default_factory=list)
    token_delta_pct: float = 0.0
    duration_delta_pct: float = 0.0
    acceptance_type: str = "rejected"  # "accuracy" | "pareto_efficiency" | "rejected"
    gate_mode: str = "accuracy"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RoundRecord:
    """Full provenance for one bounded RSI evolution round."""

    round_index: int
    parent_harness_name: str
    candidate_harness_name: str
    rationale: str
    target_files: list[str]
    patch_valid: bool
    patch_errors: list[str]
    unified_diff: str
    meta_tokens: int
    meta_duration_seconds: float
    train_results: list[AttemptResult]
    gate_decision: GateDecision | None
    promoted: bool
    meta_retry_attempted: bool = False
    meta_retry_succeeded: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "round_index": self.round_index,
            "parent_harness_name": self.parent_harness_name,
            "candidate_harness_name": self.candidate_harness_name,
            "rationale": self.rationale,
            "target_files": self.target_files,
            "patch_valid": self.patch_valid,
            "patch_errors": self.patch_errors,
            "unified_diff": self.unified_diff,
            "meta_tokens": self.meta_tokens,
            "meta_duration_seconds": self.meta_duration_seconds,
            "train_results": [r.to_dict() for r in self.train_results],
            "gate_decision": self.gate_decision.to_dict() if self.gate_decision else None,
            "promoted": self.promoted,
            "meta_retry_attempted": self.meta_retry_attempted,
            "meta_retry_succeeded": self.meta_retry_succeeded,
        }


@dataclass
class ExperimentSummary:
    """Aggregated summary of a full RSI comparison experiment."""

    exp_id: str
    created_at: str
    driver: str
    exec_model: str
    meta_model: str
    max_rounds: int
    repeats: int
    max_total_tokens: int
    stopped_reason: str
    h0_name: str
    textbook_name: str
    hfinal_name: str
    hfinal_reused_h0_heldout: bool
    h0_train_mean: float
    textbook_train_mean: float | None
    hfinal_train_mean: float
    h0_heldout_mean: float
    textbook_heldout_mean: float
    hfinal_heldout_mean: float
    rsi_lift_pp: float
    delta_vs_textbook_pp: float
    rounds_proposed: int
    rounds_accepted: int
    gate_acceptance_ratio: float
    total_tokens: int
    tokens_per_solved_task: float | None
    median_num_turns: float
    cache_read_ratio: float
    total_duration_seconds: float
    causal_warnings: list[str]
    rounds: list[dict[str, Any]]
    per_task_matrix: dict[str, dict[str, dict[str, float]]]
    accepted_diffs: list[dict[str, Any]] = field(default_factory=list)
    suite: str = "standard"
    gate_mode: str = "accuracy"
    min_efficiency_gain: float = 0.15
    stats: dict[str, Any] = field(default_factory=dict)
    split_efficiency: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
