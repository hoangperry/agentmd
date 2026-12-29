"""3-Way Causal Ablation harness materializer, evaluator, and reporter."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rsilab.drivers import DEFAULT_EXEC_MODEL, Driver
from rsilab.evolver import evaluate_split, validate_parallel
from rsilab.harness import load_harness, save_harness
from rsilab.models import AttemptResult, HarnessSnapshot
from rsilab.report import overall_mean, per_task_metric_vectors
from rsilab.stats import (
    bootstrap_ci,
    paired_bootstrap_diff_ci,
    paired_permutation_pvalue,
)
from rsilab.tasks import load_tasks

ABLATION_ORDER: tuple[str, ...] = (
    "seed",
    "textbook_baseline",
    "ablation_tool_only",
    "ablation_session_only",
    "ablation_rules_only",
    "evolved",
)


def materialize_ablation_harnesses(
    seed: HarnessSnapshot,
    evolved: HarnessSnapshot,
    out_harnesses_dir: Path,
) -> dict[str, HarnessSnapshot]:
    """Materialize the 3 pure single-surface ablation harnesses on disk."""
    out_harnesses_dir.mkdir(parents=True, exist_ok=True)
    specs: list[tuple[str, dict[str, str], str]] = [
        (
            "ablation_tool_only",
            {
                "coding_session.md": seed.files["coding_session.md"],
                "prompt_rules.md": seed.files["prompt_rules.md"],
                "tool_wrapper.py": evolved.files["tool_wrapper.py"],
            },
            "tool_wrapper.py only from evolved; coding_session.md & prompt_rules.md from seed",
        ),
        (
            "ablation_session_only",
            {
                "coding_session.md": evolved.files["coding_session.md"],
                "prompt_rules.md": seed.files["prompt_rules.md"],
                "tool_wrapper.py": seed.files["tool_wrapper.py"],
            },
            "coding_session.md only from evolved; prompt_rules.md & tool_wrapper.py from seed",
        ),
        (
            "ablation_rules_only",
            {
                "coding_session.md": seed.files["coding_session.md"],
                "prompt_rules.md": evolved.files["prompt_rules.md"],
                "tool_wrapper.py": seed.files["tool_wrapper.py"],
            },
            "prompt_rules.md only from evolved; coding_session.md & tool_wrapper.py from seed",
        ),
    ]

    materialized: dict[str, HarnessSnapshot] = {}
    for name, files, description in specs:
        snap = save_harness(
            out_harnesses_dir / name,
            files,
            meta={
                "name": name,
                "origin": "causal_ablation",
                "seed_harness": seed.name,
                "evolved_harness": evolved.name,
                "description": description,
            },
            name=name,
        )
        materialized[name] = snap
    return materialized


def _pct_delta(new_val: float, base_val: float) -> float:
    if base_val <= 0.0:
        return 0.0
    return round(((new_val - base_val) / base_val) * 100.0, 2)


def _compare_pair(
    cand_vec: dict[str, list[float]],
    base_vec: dict[str, list[float]],
    cand_totals: dict[str, float],
    base_totals: dict[str, float],
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "accuracy_delta_pp": round((cand_totals["mean_score"] - base_totals["mean_score"]) * 100.0, 2),
        "token_delta_pct": _pct_delta(cand_totals["total_tokens"], base_totals["total_tokens"]),
        "duration_delta_pct": _pct_delta(cand_totals["duration_seconds"], base_totals["duration_seconds"]),
    }
    for metric in ("accuracy", "total_tokens", "duration_seconds"):
        out[metric] = {
            "diff_ci": paired_bootstrap_diff_ci(cand_vec[metric], base_vec[metric]),
            "p_value": paired_permutation_pvalue(cand_vec[metric], base_vec[metric]),
        }
    return out


def render_ablation_markdown(summary: dict[str, Any]) -> str:
    """Render 3-way causal ablation report as Markdown."""
    lines = [
        f"# 3-Way Causal Ablation Report: `{summary['ablation_id']}`",
        "",
        "## Configuration",
        f"- **Created:** `{summary['created_at']}`",
        f"- **Suite:** `{summary['suite']}` | **Split:** `{summary['split']}` | **Tasks:** `{summary['n_tasks']}`",
        f"- **Driver:** `{summary['driver']}` | **Exec Model:** `{summary['exec_model']}` | **Repeats:** `{summary['repeats']}` | **Parallel:** `{summary['parallel']}`",
        f"- **Seed:** `{summary['seed_harness']}` | **Textbook:** `{summary['textbook_harness']}` | **Evolved:** `{summary['evolved_harness']}`",
        "",
        "## 6-Harness Causal Comparison",
        "",
        "| Variant | Accuracy (95% CI) | vs Seed (pp, p) | Tokens/Task (95% CI) | Token % vs Seed (p) | Token % vs Textbook (p) | Duration s/Task (95% CI) | Dur % vs Seed (p) | Dur % vs Textbook (p) | Wrapper Rate |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for key in ABLATION_ORDER:
        row = summary["variants"][key]
        acc_ci = row["ci"]["accuracy"]
        tok_ci = row["ci"]["total_tokens"]
        dur_ci = row["ci"]["duration_seconds"]
        vs_seed = row["vs_seed"]
        vs_tb = row["vs_textbook"]

        acc_str = f"{acc_ci['mean'] * 100:.1f}% [{acc_ci['ci_low'] * 100:.1f}%, {acc_ci['ci_high'] * 100:.1f}%]"
        vs_seed_acc = f"{vs_seed['accuracy_delta_pp']:+.1f}pp (p={vs_seed['accuracy']['p_value']:.4f})"
        tok_str = f"{tok_ci['mean']:,.0f} [{tok_ci['ci_low']:,.0f}, {tok_ci['ci_high']:,.0f}]"
        tok_seed = f"{vs_seed['token_delta_pct']:+.1f}% (p={vs_seed['total_tokens']['p_value']:.4f})"
        tok_tb = f"{vs_tb['token_delta_pct']:+.1f}% (p={vs_tb['total_tokens']['p_value']:.4f})"
        dur_str = f"{dur_ci['mean']:.3f} [{dur_ci['ci_low']:.3f}, {dur_ci['ci_high']:.3f}]"
        dur_seed = f"{vs_seed['duration_delta_pct']:+.1f}% (p={vs_seed['duration_seconds']['p_value']:.4f})"
        dur_tb = f"{vs_tb['duration_delta_pct']:+.1f}% (p={vs_tb['duration_seconds']['p_value']:.4f})"
        wrap_str = f"{row['wrapper_invocation_rate'] * 100:.1f}%"

        lines.append(
            f"| `{key}` | {acc_str} | {vs_seed_acc} | {tok_str} | {tok_seed} | {tok_tb} | {dur_str} | {dur_seed} | {dur_tb} | {wrap_str} |"
        )

    lines.append("")
    return "\n".join(lines)


def write_ablation_csv(csv_path: Path, summary: dict[str, Any]) -> None:
    """Write flat CSV table for the 6 evaluated ablation harnesses."""
    fieldnames = [
        "variant",
        "harness_name",
        "prompt_chars",
        "accuracy_mean",
        "accuracy_ci_low",
        "accuracy_ci_high",
        "accuracy_delta_vs_seed_pp",
        "accuracy_p_vs_seed",
        "accuracy_delta_vs_textbook_pp",
        "accuracy_p_vs_textbook",
        "total_tokens",
        "mean_tokens_per_task",
        "tokens_ci_low",
        "tokens_ci_high",
        "token_delta_vs_seed_pct",
        "token_p_vs_seed",
        "token_delta_vs_textbook_pct",
        "token_p_vs_textbook",
        "total_duration_seconds",
        "mean_duration_per_task",
        "duration_ci_low",
        "duration_ci_high",
        "duration_delta_vs_seed_pct",
        "duration_p_vs_seed",
        "duration_delta_vs_textbook_pct",
        "duration_p_vs_textbook",
        "wrapper_invocation_rate",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for key in ABLATION_ORDER:
            row = summary["variants"][key]
            acc_ci = row["ci"]["accuracy"]
            tok_ci = row["ci"]["total_tokens"]
            dur_ci = row["ci"]["duration_seconds"]
            vs_seed = row["vs_seed"]
            vs_tb = row["vs_textbook"]
            writer.writerow(
                {
                    "variant": key,
                    "harness_name": row["harness_name"],
                    "prompt_chars": row["prompt_chars"],
                    "accuracy_mean": acc_ci["mean"],
                    "accuracy_ci_low": acc_ci["ci_low"],
                    "accuracy_ci_high": acc_ci["ci_high"],
                    "accuracy_delta_vs_seed_pp": vs_seed["accuracy_delta_pp"],
                    "accuracy_p_vs_seed": vs_seed["accuracy"]["p_value"],
                    "accuracy_delta_vs_textbook_pp": vs_tb["accuracy_delta_pp"],
                    "accuracy_p_vs_textbook": vs_tb["accuracy"]["p_value"],
                    "total_tokens": row["total_tokens"],
                    "mean_tokens_per_task": tok_ci["mean"],
                    "tokens_ci_low": tok_ci["ci_low"],
                    "tokens_ci_high": tok_ci["ci_high"],
                    "token_delta_vs_seed_pct": vs_seed["token_delta_pct"],
                    "token_p_vs_seed": vs_seed["total_tokens"]["p_value"],
                    "token_delta_vs_textbook_pct": vs_tb["token_delta_pct"],
                    "token_p_vs_textbook": vs_tb["total_tokens"]["p_value"],
                    "total_duration_seconds": row["duration_seconds"],
                    "mean_duration_per_task": dur_ci["mean"],
                    "duration_ci_low": dur_ci["ci_low"],
                    "duration_ci_high": dur_ci["ci_high"],
                    "duration_delta_vs_seed_pct": vs_seed["duration_delta_pct"],
                    "duration_p_vs_seed": vs_seed["duration_seconds"]["p_value"],
                    "duration_delta_vs_textbook_pct": vs_tb["duration_delta_pct"],
                    "duration_p_vs_textbook": vs_tb["duration_seconds"]["p_value"],
                    "wrapper_invocation_rate": row["wrapper_invocation_rate"],
                }
            )


def run_ablation(
    *,
    repo_root: Path,
    seed_harness_dir: Path,
    evolved_harness_dir: Path,
    textbook_harness_dir: Path,
    out_dir: Path,
    driver: Driver,
    suite: str = "standard",
    split: str = "heldout",
    exec_model: str = DEFAULT_EXEC_MODEL,
    repeats: int = 3,
    parallel: int = 1,
    task_timeout_sec: int = 180,
) -> dict[str, Any]:
    """Run 3-way causal ablation across 6 harnesses and emit JSON, Markdown, and CSV artifacts."""
    workers = validate_parallel(parallel)
    out_path = out_dir.resolve()
    out_path.mkdir(parents=True, exist_ok=True)

    seed_snap = load_harness(seed_harness_dir, name="seed")
    textbook_snap = load_harness(textbook_harness_dir, name="textbook_baseline")
    evolved_snap = load_harness(evolved_harness_dir, name="evolved")

    ablated = materialize_ablation_harnesses(
        seed=seed_snap,
        evolved=evolved_snap,
        out_harnesses_dir=out_path / "harnesses",
    )

    harnesses: dict[str, HarnessSnapshot] = {
        "seed": seed_snap,
        "textbook_baseline": textbook_snap,
        "ablation_tool_only": ablated["ablation_tool_only"],
        "ablation_session_only": ablated["ablation_session_only"],
        "ablation_rules_only": ablated["ablation_rules_only"],
        "evolved": evolved_snap,
    }

    tasks = load_tasks(repo_root, split=split, suite=suite)
    task_ids = [t.task_id for t in tasks]

    raw_results: dict[str, list[AttemptResult]] = {}
    vectors: dict[str, dict[str, list[float]]] = {}
    totals: dict[str, dict[str, float]] = {}

    for key in ABLATION_ORDER:
        snap = harnesses[key]
        res = evaluate_split(
            tasks=tasks,
            harness=snap,
            driver=driver,
            exec_model=exec_model,
            repeats=repeats,
            task_timeout_sec=task_timeout_sec,
            repo_root=repo_root,
            parallel=workers,
        )
        raw_results[key] = res
        vectors[key] = per_task_metric_vectors(res, task_ids)
        totals[key] = {
            "mean_score": overall_mean(res),
            "total_tokens": sum(r.total_tokens for r in res),
            "duration_seconds": round(sum(r.duration_seconds for r in res), 4),
            "wrapper_invocation_rate": (
                round(sum(1 for r in res if r.tool_wrapper_invoked) / len(res), 4)
                if res
                else 0.0
            ),
        }

    variants_summary: dict[str, Any] = {}
    for key in ABLATION_ORDER:
        snap = harnesses[key]
        vec = vectors[key]
        tot = totals[key]
        variants_summary[key] = {
            "harness_name": snap.name,
            "content_hash": snap.content_hash,
            "prompt_chars": snap.prompt_chars,
            "mean_score": tot["mean_score"],
            "total_tokens": int(tot["total_tokens"]),
            "duration_seconds": tot["duration_seconds"],
            "wrapper_invocation_rate": tot["wrapper_invocation_rate"],
            "ci": {
                metric: bootstrap_ci(vec[metric])
                for metric in ("accuracy", "total_tokens", "duration_seconds")
            },
            "vs_seed": _compare_pair(vec, vectors["seed"], tot, totals["seed"]),
            "vs_textbook": _compare_pair(
                vec, vectors["textbook_baseline"], tot, totals["textbook_baseline"]
            ),
        }

    summary: dict[str, Any] = {
        "ablation_id": out_path.name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "driver": driver.name,
        "exec_model": exec_model,
        "suite": suite,
        "split": split,
        "repeats": repeats,
        "parallel": workers,
        "n_tasks": len(task_ids),
        "task_ids": task_ids,
        "seed_harness": str(seed_harness_dir.resolve()),
        "textbook_harness": str(textbook_harness_dir.resolve()),
        "evolved_harness": str(evolved_harness_dir.resolve()),
        "variants": variants_summary,
    }

    (out_path / "raw_results.json").write_text(
        json.dumps(
            {k: [r.to_dict() for r in v] for k, v in raw_results.items()},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (out_path / "ablation_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (out_path / "ablation_report.md").write_text(
        render_ablation_markdown(summary),
        encoding="utf-8",
    )
    write_ablation_csv(out_path / "ablation_table.csv", summary)
    return summary
