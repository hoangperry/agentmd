"""Bounded Recursive Self-Improvement (RSI) evolution loop with Pareto gate and bounded parallelism."""

from __future__ import annotations

import concurrent.futures
import json
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rsilab.drivers import DEFAULT_EXEC_MODEL, DEFAULT_META_MODEL, Driver
from rsilab.gate import (
    VALID_GATE_MODES,
    assert_prior_rounds_train_only,
    build_meta_feedback,
    evaluate_candidate,
    summarize_round_for_meta,
)
from rsilab.harness import (
    FORBIDDEN_WRAPPER_CALLS,
    FORBIDDEN_WRAPPER_IMPORTS,
    MAX_PROMPT_CHARS,
    MUTABLE_FILES,
    load_harness,
    save_harness,
    unified_diff_harnesses,
    validate_patch_payload,
)
from rsilab.models import AttemptResult, ExperimentSummary, HarnessSnapshot, RoundRecord, TaskSpec
from rsilab.report import compute_experiment_summary, overall_mean, write_experiment_artifacts
from rsilab.tasks import evaluate_task, load_tasks

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)
_FORBIDDEN_WRAPPER_IMPORTS_LIST = ", ".join(sorted(FORBIDDEN_WRAPPER_IMPORTS))
_FORBIDDEN_WRAPPER_CALLS_LIST = ", ".join(sorted(FORBIDDEN_WRAPPER_CALLS))

META_STATIC_PREFIX = f"""# Meta-Harness Evolver Protocol (Invariant Agent Anchor)
You are optimizing a 3-file coding agent harness based ONLY on training-split diagnostics.
STRICT READ-ONLY MODE: Meta-AGY runs strictly read-only with NO shell, Bash, command-execution, or file-edit tools. NEVER invoke Bash or any tool; compute and output ONLY the single JSON object directly from the prompt context.

Hard Rules:
1. You may ONLY propose edits to these exact 3 mutable files: {", ".join(MUTABLE_FILES)}.
2. NEVER reference or modify any external files, task files, verifiers, or paths outside the 3 mutable files.
3. Combined length of `coding_session.md` + `prompt_rules.md` MUST be <= {MAX_PROMPT_CHARS} characters.
4. `tool_wrapper.py` MUST use Python 3.11+ standard library only, compile cleanly via `py_compile`, and pass all static AST rules:
   - Forbidden imports (NEVER import or from-import any of these): {_FORBIDDEN_WRAPPER_IMPORTS_LIST}.
   - No relative imports and no dynamic `import_module` calls.
   - Forbidden builtin calls: {_FORBIDDEN_WRAPPER_CALLS_LIST}.
   - Subprocess calls MUST enforce `shell=False` (NEVER pass `shell=True`).
5. `tool_wrapper.py` MUST record invocation by writing to `os.environ.get("RSILAB_WRAPPER_MARKER")` when set, without creating stray files inside the workspace.
6. Optimize general engineering discipline (spec audit, edge-case checks, final-state hygiene, regression safety, and token/latency efficiency) — NEVER hardcode task-specific answers.
7. Strictly read-only: do NOT call Bash, shell, command, or file-edit tools. Respond directly with ONLY a single JSON object matching this exact schema:
{{
  "rationale": "concise explanation of targeted failure clusters or efficiency bottlenecks",
  "target_files": ["coding_session.md", "prompt_rules.md", "tool_wrapper.py"],
  "files": {{
    "coding_session.md": "...full file content...",
    "prompt_rules.md": "...full file content...",
    "tool_wrapper.py": "...full file content..."
  }}
}}
"""


def build_meta_prompt(
    feedback: dict[str, Any],
    current_harness: HarnessSnapshot,
    round_index: int,
    *,
    prior_rounds: list[dict[str, Any]] | None = None,
    known_heldout_ids: set[str] | None = None,
    max_prior_rounds: int = 6,
) -> str:
    """Build Agent Anchor meta-prompt with static rules first and train-only feedback after."""
    current_files_json = json.dumps(current_harness.files, indent=2, sort_keys=True)
    feedback_json = json.dumps(feedback, indent=2, sort_keys=True)
    pareto_note = ""
    if feedback.get("optimization_mode") == "pareto_efficiency":
        min_gain = float(feedback.get("min_efficiency_gain", 0.15)) * 100.0
        pareto_note = (
            "\n# Pareto Efficiency Objective (Train Accuracy Saturated at 100%)\n"
            f"All training tasks currently pass. Optimize the harness to reduce total tokens and/or duration "
            f"by at least {min_gain:.0f}% across the `costliest_tasks` leaderboard WITHOUT losing accuracy on any task "
            "(Zero-Regression Veto remains strictly active).\n"
        )
    prior_rounds_section = ""
    if prior_rounds:
        if known_heldout_ids is not None:
            assert_prior_rounds_train_only(prior_rounds, known_heldout_ids)
        bounded_prior = (
            list(prior_rounds)[-max_prior_rounds:] if max_prior_rounds > 0 else []
        )
        if bounded_prior:
            prior_rounds_json = json.dumps(bounded_prior, indent=2, sort_keys=True)
            prior_rounds_section = (
                "\n# Prior Round Gate & Validation Feedback (Do NOT repeat rejected errors)\n"
                + "```json\n"
                + prior_rounds_json
                + "\n```\n"
            )
    return (
        META_STATIC_PREFIX
        + pareto_note
        + prior_rounds_section
        + f"\n# Round {round_index} Train-Only Diagnostics\n"
        + "```json\n"
        + feedback_json
        + "\n```\n\n"
        + f"# Current Mutable Harness (`{current_harness.name}`)\n"
        + "```json\n"
        + current_files_json
        + "\n```\n"
    )


def parse_meta_patch(response_text: str) -> tuple[dict[str, Any] | None, str | None]:
    """Parse strict JSON patch payload from Meta-AGY response text."""
    text = (response_text or "").strip()
    if not text:
        return None, "Empty Meta-AGY response"

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed, None
    except json.JSONDecodeError:
        pass

    fenced_candidates: list[dict[str, Any]] = []
    for match in _JSON_BLOCK_RE.finditer(text):
        try:
            parsed = json.loads(match.group(1))
            if isinstance(parsed, dict):
                if "files" in parsed:
                    return parsed, None
                fenced_candidates.append(parsed)
        except json.JSONDecodeError:
            continue

    # Fallback: raw_decode scan handles prose containing `{...}` and JSON strings
    # containing embedded triple backticks that break non-greedy fence regexes.
    decoder = json.JSONDecoder()
    candidates: list[dict[str, Any]] = []
    idx = 0
    while True:
        brace_idx = text.find("{", idx)
        if brace_idx == -1:
            break
        try:
            obj, end_idx = decoder.raw_decode(text, brace_idx)
        except json.JSONDecodeError:
            idx = brace_idx + 1
            continue
        if isinstance(obj, dict):
            if "files" in obj:
                return obj, None
            candidates.append(obj)
        idx = max(end_idx, brace_idx + 1)

    if fenced_candidates:
        return fenced_candidates[-1], None
    if candidates:
        return candidates[-1], None

    return None, "Could not parse JSON object from Meta-AGY response"


def validate_parallel(parallel: int) -> int:
    """Validate bounded concurrency setting (1 <= parallel <= 8)."""
    if not isinstance(parallel, int) or isinstance(parallel, bool) or not (1 <= parallel <= 8):
        raise ValueError(f"parallel must be an integer between 1 and 8 inclusive, got {parallel!r}")
    return parallel


def evaluate_split(
    tasks: list[TaskSpec],
    harness: HarnessSnapshot,
    driver: Driver,
    *,
    exec_model: str,
    repeats: int,
    task_timeout_sec: int,
    repo_root: Path,
    parallel: int = 1,
) -> list[AttemptResult]:
    """Evaluate a harness across all tasks in a split for `repeats` attempts each.

    Supports bounded parallelism (`1 <= parallel <= 8`). Every attempt runs in its own
    isolated TemporaryDirectory with its own external wrapper marker and subprocess.
    Returned results are deterministically sorted by `(task_id, repeat_index)`.
    """
    workers = validate_parallel(parallel)
    jobs: list[tuple[int, TaskSpec]] = [
        (repeat_idx, task)
        for repeat_idx in range(repeats)
        for task in tasks
    ]

    if workers == 1 or len(jobs) <= 1:
        results = [
            evaluate_task(
                task=task,
                harness=harness,
                driver=driver,
                exec_model=exec_model,
                repeat_index=repeat_idx,
                task_timeout_sec=task_timeout_sec,
                repo_root=repo_root,
            )
            for repeat_idx, task in jobs
        ]
    else:
        results = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(
                    evaluate_task,
                    task=task,
                    harness=harness,
                    driver=driver,
                    exec_model=exec_model,
                    repeat_index=repeat_idx,
                    task_timeout_sec=task_timeout_sec,
                    repo_root=repo_root,
                )
                for repeat_idx, task in jobs
            ]
            for fut in concurrent.futures.as_completed(futures):
                results.append(fut.result())

    results.sort(key=lambda r: (r.task_id, r.repeat_index))
    return results


def run_evolution(
    *,
    repo_root: Path,
    driver: Driver,
    out_dir: Path,
    exec_model: str = DEFAULT_EXEC_MODEL,
    meta_model: str = DEFAULT_META_MODEL,
    max_rounds: int = 3,
    repeats: int = 1,
    task_timeout_sec: int = 180,
    meta_timeout_sec: int = 240,
    max_total_tokens: int = 1_500_000,
    eval_textbook_on_train: bool = True,
    suite: str = "standard",
    gate_mode: str = "accuracy",
    min_efficiency_gain: float = 0.15,
    parallel: int = 1,
    max_prior_rounds: int = 6,
) -> ExperimentSummary:
    """Run the complete bounded RSI loop and final sealed held-out comparison."""
    if gate_mode not in VALID_GATE_MODES:
        raise ValueError(f"Invalid gate_mode '{gate_mode}'; expected one of {sorted(VALID_GATE_MODES)}")
    workers = validate_parallel(parallel)

    exp_dir = out_dir.resolve()
    rounds_dir = exp_dir / "rounds"
    rounds_dir.mkdir(parents=True, exist_ok=True)

    exp_id = exp_dir.name
    created_at = datetime.now(timezone.utc).isoformat()

    h0 = load_harness(repo_root / "harnesses" / "h0_minimal", name="h0_minimal")
    textbook = load_harness(
        repo_root / "harnesses" / "textbook_baseline",
        name="textbook_baseline",
    )

    train_tasks = load_tasks(repo_root, split="train", suite=suite)
    heldout_tasks = load_tasks(repo_root, split="heldout", suite=suite)
    known_heldout_ids = {t.task_id for t in heldout_tasks}

    all_exec_results: list[AttemptResult] = []
    meta_tokens_total = 0
    meta_duration_total = 0.0
    total_tokens = 0

    # Step A: Evaluate seed h_0 on train
    h0_train = evaluate_split(
        train_tasks,
        h0,
        driver,
        exec_model=exec_model,
        repeats=repeats,
        task_timeout_sec=task_timeout_sec,
        repo_root=repo_root,
        parallel=workers,
    )
    all_exec_results.extend(h0_train)
    total_tokens += sum(r.total_tokens for r in h0_train)
    (exp_dir / "h0_train_results.json").write_text(
        json.dumps([r.to_dict() for r in h0_train], indent=2) + "\n",
        encoding="utf-8",
    )

    current_harness = h0
    current_train_results = h0_train
    round_records: list[RoundRecord] = []
    prior_rounds: list[dict[str, Any]] = []
    stopped_reason = "completed_max_rounds"

    # Step B: Bounded RSI evolution loop (train split ONLY)
    for round_idx in range(1, max_rounds + 1):
        if total_tokens >= max_total_tokens:
            stopped_reason = "token_budget_exceeded"
            break

        train_mean_now = overall_mean(current_train_results)
        if train_mean_now >= 1.0 and gate_mode == "accuracy":
            stopped_reason = "train_saturated"
            break

        round_dir = rounds_dir / f"round_{round_idx}"
        round_dir.mkdir(parents=True, exist_ok=True)

        include_costliest = gate_mode == "pareto"
        feedback = build_meta_feedback(
            current_train_results,
            known_heldout_ids,
            include_costliest=include_costliest,
        )
        if gate_mode == "pareto":
            feedback["gate_mode"] = "pareto"
            feedback["min_efficiency_gain"] = min_efficiency_gain
            if train_mean_now >= 1.0:
                feedback["optimization_mode"] = "pareto_efficiency"
            else:
                feedback["optimization_mode"] = "accuracy_or_pareto"

        (round_dir / "meta_feedback.json").write_text(
            json.dumps(feedback, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        meta_prompt = build_meta_prompt(
            feedback,
            current_harness,
            round_idx,
            prior_rounds=prior_rounds,
            known_heldout_ids=known_heldout_ids,
            max_prior_rounds=max_prior_rounds,
        )
        (round_dir / "meta_prompt.txt").write_text(meta_prompt, encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix=f"rsilab_meta_r{round_idx}_") as meta_tmp:
            meta_out = driver.run_meta(
                work_dir=Path(meta_tmp),
                prompt=meta_prompt,
                model=meta_model,
                timeout_sec=meta_timeout_sec,
                round_index=round_idx,
                current_harness=current_harness,
            )

        meta_retry_attempted = False
        meta_retry_succeeded = False
        meta_tokens_round = meta_out.total_tokens
        meta_duration_round = meta_out.duration_seconds

        if (
            meta_out.status == "DRIVER_ERROR"
            and "denied_actions" in (meta_out.error_excerpt or "").lower()
        ):
            meta_retry_attempted = True
            retry_prompt = (
                meta_prompt.rstrip()
                + "\n\nCRITICAL: Read-only mode — do NOT invoke Bash or any tool; return ONLY the JSON patch directly.\n"
            )
            (round_dir / "meta_prompt_retry.txt").write_text(retry_prompt, encoding="utf-8")
            with tempfile.TemporaryDirectory(prefix=f"rsilab_meta_r{round_idx}_retry_") as retry_tmp:
                retry_out = driver.run_meta(
                    work_dir=Path(retry_tmp),
                    prompt=retry_prompt,
                    model=meta_model,
                    timeout_sec=meta_timeout_sec,
                    round_index=round_idx,
                    current_harness=current_harness,
                )
            meta_tokens_round += retry_out.total_tokens
            meta_duration_round = round(meta_duration_round + retry_out.duration_seconds, 3)
            meta_out = retry_out
            meta_retry_succeeded = (
                meta_out.status not in {"TIMEOUT", "DRIVER_ERROR"}
                and meta_out.status.upper() == "SUCCESS"
            )

        meta_tokens_total += meta_tokens_round
        meta_duration_total += meta_duration_round
        total_tokens += meta_tokens_round

        (round_dir / "meta_response.txt").write_text(
            meta_out.response or meta_out.error_excerpt,
            encoding="utf-8",
        )

        candidate_name = f"h_r{round_idx}"
        if (
            meta_out.status in {"TIMEOUT", "DRIVER_ERROR"}
            or meta_out.status.upper() != "SUCCESS"
        ):
            rec = RoundRecord(
                round_index=round_idx,
                parent_harness_name=current_harness.name,
                candidate_harness_name=candidate_name,
                rationale="",
                target_files=[],
                patch_valid=False,
                patch_errors=[f"Meta driver failed ({meta_out.status}): {meta_out.error_excerpt}"],
                unified_diff="",
                meta_tokens=meta_tokens_round,
                meta_duration_seconds=meta_duration_round,
                train_results=[],
                gate_decision=None,
                promoted=False,
                meta_retry_attempted=meta_retry_attempted,
                meta_retry_succeeded=meta_retry_succeeded,
            )
            round_records.append(rec)
            prior_rounds.append(summarize_round_for_meta(rec, known_heldout_ids))
            (round_dir / "decision.json").write_text(
                json.dumps(rec.to_dict(), indent=2) + "\n",
                encoding="utf-8",
            )
            continue

        patch_obj, parse_err = parse_meta_patch(meta_out.response)
        if patch_obj is None:
            rec = RoundRecord(
                round_index=round_idx,
                parent_harness_name=current_harness.name,
                candidate_harness_name=candidate_name,
                rationale="",
                target_files=[],
                patch_valid=False,
                patch_errors=[parse_err or "Invalid Meta-AGY JSON patch"],
                unified_diff="",
                meta_tokens=meta_tokens_round,
                meta_duration_seconds=meta_duration_round,
                train_results=[],
                gate_decision=None,
                promoted=False,
                meta_retry_attempted=meta_retry_attempted,
                meta_retry_succeeded=meta_retry_succeeded,
            )
            round_records.append(rec)
            prior_rounds.append(summarize_round_for_meta(rec, known_heldout_ids))
            (round_dir / "decision.json").write_text(
                json.dumps(rec.to_dict(), indent=2) + "\n",
                encoding="utf-8",
            )
            continue

        rationale = str(patch_obj.get("rationale") or "")
        target_files = (
            [str(x) for x in patch_obj.get("target_files", [])]
            if isinstance(patch_obj.get("target_files"), list)
            else []
        )

        candidate_files, patch_errors = validate_patch_payload(
            patch_obj,
            current_harness.files,
        )
        diff_text = unified_diff_harnesses(
            current_harness.files,
            candidate_files,
            old_label=current_harness.name,
            new_label=candidate_name,
        )
        (round_dir / "diff.patch").write_text(diff_text, encoding="utf-8")

        if patch_errors:
            rec = RoundRecord(
                round_index=round_idx,
                parent_harness_name=current_harness.name,
                candidate_harness_name=candidate_name,
                rationale=rationale,
                target_files=target_files,
                patch_valid=False,
                patch_errors=patch_errors,
                unified_diff=diff_text,
                meta_tokens=meta_tokens_round,
                meta_duration_seconds=meta_duration_round,
                train_results=[],
                gate_decision=None,
                promoted=False,
                meta_retry_attempted=meta_retry_attempted,
                meta_retry_succeeded=meta_retry_succeeded,
            )
            round_records.append(rec)
            prior_rounds.append(summarize_round_for_meta(rec, known_heldout_ids))
            (round_dir / "decision.json").write_text(
                json.dumps(rec.to_dict(), indent=2) + "\n",
                encoding="utf-8",
            )
            continue

        candidate_dir = round_dir / "candidate_harness"
        candidate_harness = save_harness(
            candidate_dir,
            candidate_files,
            meta={
                "name": candidate_name,
                "generation": round_idx,
                "parent": current_harness.name,
                "rationale": rationale,
            },
            name=candidate_name,
        )

        candidate_train_results = evaluate_split(
            train_tasks,
            candidate_harness,
            driver,
            exec_model=exec_model,
            repeats=repeats,
            task_timeout_sec=task_timeout_sec,
            repo_root=repo_root,
            parallel=workers,
        )
        all_exec_results.extend(candidate_train_results)
        total_tokens += sum(r.total_tokens for r in candidate_train_results)
        (round_dir / "train_results.json").write_text(
            json.dumps([r.to_dict() for r in candidate_train_results], indent=2) + "\n",
            encoding="utf-8",
        )

        decision = evaluate_candidate(
            current_harness=current_harness,
            candidate_harness=candidate_harness,
            current_results=current_train_results,
            candidate_results=candidate_train_results,
            known_heldout_ids=known_heldout_ids,
            gate_mode=gate_mode,
            min_efficiency_gain=min_efficiency_gain,
        )

        rec = RoundRecord(
            round_index=round_idx,
            parent_harness_name=current_harness.name,
            candidate_harness_name=candidate_name,
            rationale=rationale,
            target_files=target_files,
            patch_valid=True,
            patch_errors=[],
            unified_diff=diff_text,
            meta_tokens=meta_tokens_round,
            meta_duration_seconds=meta_duration_round,
            train_results=candidate_train_results,
            gate_decision=decision,
            promoted=decision.accepted,
            meta_retry_attempted=meta_retry_attempted,
            meta_retry_succeeded=meta_retry_succeeded,
        )
        round_records.append(rec)
        prior_rounds.append(summarize_round_for_meta(rec, known_heldout_ids))
        (round_dir / "decision.json").write_text(
            json.dumps(rec.to_dict(), indent=2) + "\n",
            encoding="utf-8",
        )

        if decision.accepted:
            current_harness = candidate_harness
            current_train_results = candidate_train_results

    h_final = current_harness
    hfinal_train_results = current_train_results

    # Persist final harness snapshot under exp_dir/h_final
    save_harness(
        exp_dir / "h_final",
        h_final.files,
        meta={
            "name": h_final.name,
            "source_harness": h_final.name,
            "origin": "rsi_final",
        },
        name=h_final.name,
    )

    # Optional textbook_baseline train evaluation (post-evolution, strictly isolated)
    textbook_train_results: list[AttemptResult] | None = None
    if eval_textbook_on_train:
        textbook_train_results = evaluate_split(
            train_tasks,
            textbook,
            driver,
            exec_model=exec_model,
            repeats=repeats,
            task_timeout_sec=task_timeout_sec,
            repo_root=repo_root,
            parallel=workers,
        )
        all_exec_results.extend(textbook_train_results)
        total_tokens += sum(r.total_tokens for r in textbook_train_results)
        (exp_dir / "textbook_train_results.json").write_text(
            json.dumps([r.to_dict() for r in textbook_train_results], indent=2) + "\n",
            encoding="utf-8",
        )

    # Step C: Sealed held-out evaluation ONCE at the very end (never seen by Meta-AGY)
    h0_heldout = evaluate_split(
        heldout_tasks,
        h0,
        driver,
        exec_model=exec_model,
        repeats=repeats,
        task_timeout_sec=task_timeout_sec,
        repo_root=repo_root,
        parallel=workers,
    )
    all_exec_results.extend(h0_heldout)

    textbook_heldout = evaluate_split(
        heldout_tasks,
        textbook,
        driver,
        exec_model=exec_model,
        repeats=repeats,
        task_timeout_sec=task_timeout_sec,
        repo_root=repo_root,
        parallel=workers,
    )
    all_exec_results.extend(textbook_heldout)

    if h_final.content_hash == h0.content_hash:
        hfinal_reused_h0_heldout = True
        hfinal_heldout = h0_heldout
    else:
        hfinal_reused_h0_heldout = False
        hfinal_heldout = evaluate_split(
            heldout_tasks,
            h_final,
            driver,
            exec_model=exec_model,
            repeats=repeats,
            task_timeout_sec=task_timeout_sec,
            repo_root=repo_root,
            parallel=workers,
        )
        all_exec_results.extend(hfinal_heldout)

    (exp_dir / "heldout_results.json").write_text(
        json.dumps(
            {
                "h0": [r.to_dict() for r in h0_heldout],
                "textbook_baseline": [r.to_dict() for r in textbook_heldout],
                "h_final": [r.to_dict() for r in hfinal_heldout],
                "hfinal_reused_h0_heldout": hfinal_reused_h0_heldout,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    summary = compute_experiment_summary(
        exp_id=exp_id,
        created_at=created_at,
        driver=driver.name,
        exec_model=exec_model,
        meta_model=meta_model,
        max_rounds=max_rounds,
        repeats=repeats,
        max_total_tokens=max_total_tokens,
        stopped_reason=stopped_reason,
        h0_name=h0.name,
        textbook_name=textbook.name,
        hfinal_name=h_final.name,
        hfinal_reused_h0_heldout=hfinal_reused_h0_heldout,
        h0_train=h0_train,
        textbook_train=textbook_train_results,
        hfinal_train=hfinal_train_results,
        h0_heldout=h0_heldout,
        textbook_heldout=textbook_heldout,
        hfinal_heldout=hfinal_heldout,
        rounds=round_records,
        all_exec_results=all_exec_results,
        meta_tokens_total=meta_tokens_total,
        meta_duration_total=meta_duration_total,
        suite=suite,
        gate_mode=gate_mode,
        min_efficiency_gain=min_efficiency_gain,
    )
    write_experiment_artifacts(exp_dir, summary)
    return summary
