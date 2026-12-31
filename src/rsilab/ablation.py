"""3-Way Causal Ablation harness materializer, evaluator, and reporter."""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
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
    cliffs_delta,
    holm_bonferroni,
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

_ABLATION_SET: frozenset[str] = frozenset(ABLATION_ORDER)
_METRICS: tuple[str, ...] = ("accuracy", "total_tokens", "duration_seconds")


def parse_variants_arg(raw: str | Sequence[str] | None) -> tuple[str, ...]:
    """Parse and validate a requested subset of ablation variants in canonical order."""
    if raw is None:
        return ABLATION_ORDER
    if isinstance(raw, str):
        tokens = [tok.strip() for tok in raw.split(",") if tok.strip()]
    else:
        tokens = [str(tok).strip() for tok in raw if str(tok).strip()]

    if not tokens:
        raise ValueError(
            f"At least one variant must be specified; valid choices: {', '.join(ABLATION_ORDER)}"
        )

    invalid = [tok for tok in tokens if tok not in _ABLATION_SET]
    if invalid:
        raise ValueError(
            f"Invalid ablation variant(s): {', '.join(invalid)}; "
            f"valid choices: {', '.join(ABLATION_ORDER)}"
        )

    requested = set(tokens)
    return tuple(k for k in ABLATION_ORDER if k in requested)


def parse_task_ids_arg(raw: str | Sequence[str] | None) -> tuple[str, ...] | None:
    """Parse and validate an optional comma-separated or sequence subset of task IDs."""
    if raw is None:
        return None
    if isinstance(raw, str):
        tokens = [tok.strip() for tok in raw.split(",") if tok.strip()]
    else:
        tokens = [str(tok).strip() for tok in raw if str(tok).strip()]

    if not tokens:
        raise ValueError("At least one task ID must be specified when --task-ids is provided")

    seen: set[str] = set()
    ordered: list[str] = []
    for tok in tokens:
        if tok not in seen:
            seen.add(tok)
            ordered.append(tok)
    return tuple(ordered)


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
    for metric in _METRICS:
        p_val = paired_permutation_pvalue(cand_vec[metric], base_vec[metric])
        out[metric] = {
            "diff_ci": paired_bootstrap_diff_ci(cand_vec[metric], base_vec[metric]),
            "p_value": p_val,
            "p_holm": p_val,
            "cliffs_delta": cliffs_delta(cand_vec[metric], base_vec[metric]),
        }
    return out


def _apply_holm_correction(
    variants_summary: dict[str, dict[str, Any]],
    selected: Sequence[str],
    *,
    baseline_key: str,
    comp_field: str,
) -> None:
    """Apply Holm-Bonferroni FWER adjustment across non-baseline comparisons for each metric."""
    if baseline_key not in variants_summary:
        return
    compared_keys = [
        k for k in selected if k != baseline_key and variants_summary[k].get(comp_field) is not None
    ]
    if baseline_key in variants_summary and variants_summary[baseline_key].get(comp_field) is not None:
        for metric in _METRICS:
            variants_summary[baseline_key][comp_field][metric]["p_holm"] = 1.0
    if not compared_keys:
        return
    for metric in _METRICS:
        raw_ps = [
            float(variants_summary[k][comp_field][metric]["p_value"])
            for k in compared_keys
        ]
        adj_ps = holm_bonferroni(raw_ps)
        for k, adj_p in zip(compared_keys, adj_ps):
            variants_summary[k][comp_field][metric]["p_holm"] = adj_p


def _fmt_comp_pp(comp: dict[str, Any] | None) -> str:
    if not comp:
        return "n/a"
    m = comp["accuracy"]
    return (
        f"{comp['accuracy_delta_pp']:+.1f}pp "
        f"(p={m['p_value']:.4f}, p_holm={m.get('p_holm', m['p_value']):.4f}, d={m.get('cliffs_delta', 0.0):+.2f})"
    )


def _fmt_comp_pct(comp: dict[str, Any] | None, delta_key: str, metric_key: str) -> str:
    if not comp:
        return "n/a"
    m = comp[metric_key]
    return (
        f"{comp[delta_key]:+.1f}% "
        f"(p={m['p_value']:.4f}, p_holm={m.get('p_holm', m['p_value']):.4f}, d={m.get('cliffs_delta', 0.0):+.2f})"
    )


def render_ablation_markdown(summary: dict[str, Any]) -> str:
    """Render causal ablation report as Markdown."""
    variants = summary["variants"]
    ordered_keys = [k for k in ABLATION_ORDER if k in variants]
    lines = [
        f"# 3-Way Causal Ablation Report: `{summary['ablation_id']}`",
        "",
        "## Configuration",
        f"- **Created:** `{summary['created_at']}`",
        f"- **Suite:** `{summary['suite']}` | **Split:** `{summary['split']}` | **Tasks:** `{summary['n_tasks']}`",
        f"- **Driver:** `{summary['driver']}` | **Exec Model:** `{summary['exec_model']}` | **Repeats:** `{summary['repeats']}` | **Parallel:** `{summary['parallel']}`",
        f"- **Variants:** `{', '.join(ordered_keys)}`",
        f"- **Seed:** `{summary['seed_harness']}` | **Textbook:** `{summary['textbook_harness']}` | **Evolved:** `{summary['evolved_harness']}`",
        "",
        f"## {len(ordered_keys)}-Harness Causal Comparison",
        "",
        "| Variant | Accuracy (95% CI) | vs Seed (pp, p, p_holm, Cliff's d) | Tokens/Task (95% CI) | Token % vs Seed (p, p_holm, d) | Token % vs Textbook (p, p_holm, d) | Duration s/Task (95% CI) | Dur % vs Seed (p, p_holm, d) | Dur % vs Textbook (p, p_holm, d) | Wrapper Rate |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for key in ordered_keys:
        row = variants[key]
        acc_ci = row["ci"]["accuracy"]
        tok_ci = row["ci"]["total_tokens"]
        dur_ci = row["ci"]["duration_seconds"]
        vs_seed = row.get("vs_seed")
        vs_tb = row.get("vs_textbook")

        acc_str = f"{acc_ci['mean'] * 100:.1f}% [{acc_ci['ci_low'] * 100:.1f}%, {acc_ci['ci_high'] * 100:.1f}%]"
        vs_seed_acc = _fmt_comp_pp(vs_seed)
        tok_str = f"{tok_ci['mean']:,.0f} [{tok_ci['ci_low']:,.0f}, {tok_ci['ci_high']:,.0f}]"
        tok_seed = _fmt_comp_pct(vs_seed, "token_delta_pct", "total_tokens")
        tok_tb = _fmt_comp_pct(vs_tb, "token_delta_pct", "total_tokens")
        dur_str = f"{dur_ci['mean']:.3f} [{dur_ci['ci_low']:.3f}, {dur_ci['ci_high']:.3f}]"
        dur_seed = _fmt_comp_pct(vs_seed, "duration_delta_pct", "duration_seconds")
        dur_tb = _fmt_comp_pct(vs_tb, "duration_delta_pct", "duration_seconds")
        wrap_str = f"{row['wrapper_invocation_rate'] * 100:.1f}%"

        lines.append(
            f"| `{key}` | {acc_str} | {vs_seed_acc} | {tok_str} | {tok_seed} | {tok_tb} | {dur_str} | {dur_seed} | {dur_tb} | {wrap_str} |"
        )

    lines.append("")
    return "\n".join(lines)


def write_ablation_csv(csv_path: Path, summary: dict[str, Any]) -> None:
    """Write flat CSV table for evaluated ablation harnesses."""
    fieldnames = [
        "variant",
        "harness_name",
        "prompt_chars",
        "accuracy_mean",
        "accuracy_ci_low",
        "accuracy_ci_high",
        "accuracy_delta_vs_seed_pp",
        "accuracy_p_vs_seed",
        "accuracy_p_holm_vs_seed",
        "accuracy_cliffs_delta_vs_seed",
        "accuracy_delta_vs_textbook_pp",
        "accuracy_p_vs_textbook",
        "accuracy_p_holm_vs_textbook",
        "accuracy_cliffs_delta_vs_textbook",
        "total_tokens",
        "mean_tokens_per_task",
        "tokens_ci_low",
        "tokens_ci_high",
        "token_delta_vs_seed_pct",
        "token_p_vs_seed",
        "token_p_holm_vs_seed",
        "token_cliffs_delta_vs_seed",
        "token_delta_vs_textbook_pct",
        "token_p_vs_textbook",
        "token_p_holm_vs_textbook",
        "token_cliffs_delta_vs_textbook",
        "total_duration_seconds",
        "mean_duration_per_task",
        "duration_ci_low",
        "duration_ci_high",
        "duration_delta_vs_seed_pct",
        "duration_p_vs_seed",
        "duration_p_holm_vs_seed",
        "duration_cliffs_delta_vs_seed",
        "duration_delta_vs_textbook_pct",
        "duration_p_vs_textbook",
        "duration_p_holm_vs_textbook",
        "duration_cliffs_delta_vs_textbook",
        "wrapper_invocation_rate",
    ]
    variants = summary["variants"]
    ordered_keys = [k for k in ABLATION_ORDER if k in variants]
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for key in ordered_keys:
            row = variants[key]
            acc_ci = row["ci"]["accuracy"]
            tok_ci = row["ci"]["total_tokens"]
            dur_ci = row["ci"]["duration_seconds"]
            vs_seed = row.get("vs_seed")
            vs_tb = row.get("vs_textbook")

            def _g(comp: dict[str, Any] | None, *path: str) -> Any:
                cur: Any = comp
                for p in path:
                    if not isinstance(cur, dict) or p not in cur:
                        return ""
                    cur = cur[p]
                return cur

            writer.writerow(
                {
                    "variant": key,
                    "harness_name": row["harness_name"],
                    "prompt_chars": row["prompt_chars"],
                    "accuracy_mean": acc_ci["mean"],
                    "accuracy_ci_low": acc_ci["ci_low"],
                    "accuracy_ci_high": acc_ci["ci_high"],
                    "accuracy_delta_vs_seed_pp": _g(vs_seed, "accuracy_delta_pp"),
                    "accuracy_p_vs_seed": _g(vs_seed, "accuracy", "p_value"),
                    "accuracy_p_holm_vs_seed": _g(vs_seed, "accuracy", "p_holm"),
                    "accuracy_cliffs_delta_vs_seed": _g(vs_seed, "accuracy", "cliffs_delta"),
                    "accuracy_delta_vs_textbook_pp": _g(vs_tb, "accuracy_delta_pp"),
                    "accuracy_p_vs_textbook": _g(vs_tb, "accuracy", "p_value"),
                    "accuracy_p_holm_vs_textbook": _g(vs_tb, "accuracy", "p_holm"),
                    "accuracy_cliffs_delta_vs_textbook": _g(vs_tb, "accuracy", "cliffs_delta"),
                    "total_tokens": row["total_tokens"],
                    "mean_tokens_per_task": tok_ci["mean"],
                    "tokens_ci_low": tok_ci["ci_low"],
                    "tokens_ci_high": tok_ci["ci_high"],
                    "token_delta_vs_seed_pct": _g(vs_seed, "token_delta_pct"),
                    "token_p_vs_seed": _g(vs_seed, "total_tokens", "p_value"),
                    "token_p_holm_vs_seed": _g(vs_seed, "total_tokens", "p_holm"),
                    "token_cliffs_delta_vs_seed": _g(vs_seed, "total_tokens", "cliffs_delta"),
                    "token_delta_vs_textbook_pct": _g(vs_tb, "token_delta_pct"),
                    "token_p_vs_textbook": _g(vs_tb, "total_tokens", "p_value"),
                    "token_p_holm_vs_textbook": _g(vs_tb, "total_tokens", "p_holm"),
                    "token_cliffs_delta_vs_textbook": _g(vs_tb, "total_tokens", "cliffs_delta"),
                    "total_duration_seconds": row["duration_seconds"],
                    "mean_duration_per_task": dur_ci["mean"],
                    "duration_ci_low": dur_ci["ci_low"],
                    "duration_ci_high": dur_ci["ci_high"],
                    "duration_delta_vs_seed_pct": _g(vs_seed, "duration_delta_pct"),
                    "duration_p_vs_seed": _g(vs_seed, "duration_seconds", "p_value"),
                    "duration_p_holm_vs_seed": _g(vs_seed, "duration_seconds", "p_holm"),
                    "duration_cliffs_delta_vs_seed": _g(vs_seed, "duration_seconds", "cliffs_delta"),
                    "duration_delta_vs_textbook_pct": _g(vs_tb, "duration_delta_pct"),
                    "duration_p_vs_textbook": _g(vs_tb, "duration_seconds", "p_value"),
                    "duration_p_holm_vs_textbook": _g(vs_tb, "duration_seconds", "p_holm"),
                    "duration_cliffs_delta_vs_textbook": _g(vs_tb, "duration_seconds", "cliffs_delta"),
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
    exec_model: str | None = None,
    repeats: int = 3,
    parallel: int = 1,
    task_timeout_sec: int = 180,
    variants: Sequence[str] | str | None = None,
    task_ids: Sequence[str] | str | None = None,
) -> dict[str, Any]:
    """Run 3-way causal ablation across selected harnesses and emit JSON, Markdown, and CSV artifacts."""
    workers = validate_parallel(parallel)
    selected = parse_variants_arg(variants)
    requested_task_ids = parse_task_ids_arg(task_ids)
    if exec_model is None or exec_model.strip().lower() in {"", "default"}:
        resolved_exec_model = DEFAULT_EXEC_MODEL if driver.name in {"agy", "mock"} else ""
    else:
        resolved_exec_model = exec_model.strip()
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
    if requested_task_ids is not None:
        available_ids = {t.task_id for t in tasks}
        unknown = [tid for tid in requested_task_ids if tid not in available_ids]
        if unknown:
            raise ValueError(
                f"Unknown task ID(s) for suite '{suite}' split '{split}': {', '.join(unknown)}"
            )
        wanted = set(requested_task_ids)
        tasks = [t for t in tasks if t.task_id in wanted]
    resolved_task_ids = [t.task_id for t in tasks]

    raw_results: dict[str, list[AttemptResult]] = {}
    vectors: dict[str, dict[str, list[float]]] = {}
    totals: dict[str, dict[str, float]] = {}

    for key in selected:
        snap = harnesses[key]
        res = evaluate_split(
            tasks=tasks,
            harness=snap,
            driver=driver,
            exec_model=resolved_exec_model,
            repeats=repeats,
            task_timeout_sec=task_timeout_sec,
            repo_root=repo_root,
            parallel=workers,
        )
        raw_results[key] = res
        vectors[key] = per_task_metric_vectors(res, resolved_task_ids)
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
    has_seed = "seed" in selected
    has_tb = "textbook_baseline" in selected
    for key in selected:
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
                for metric in _METRICS
            },
            "vs_seed": (
                _compare_pair(vec, vectors["seed"], tot, totals["seed"])
                if has_seed
                else None
            ),
            "vs_textbook": (
                _compare_pair(vec, vectors["textbook_baseline"], tot, totals["textbook_baseline"])
                if has_tb
                else None
            ),
        }

    _apply_holm_correction(
        variants_summary, selected, baseline_key="seed", comp_field="vs_seed"
    )
    _apply_holm_correction(
        variants_summary, selected, baseline_key="textbook_baseline", comp_field="vs_textbook"
    )

    summary: dict[str, Any] = {
        "ablation_id": out_path.name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "driver": driver.name,
        "exec_model": resolved_exec_model,
        "suite": suite,
        "split": split,
        "repeats": repeats,
        "parallel": workers,
        "n_tasks": len(resolved_task_ids),
        "task_ids": resolved_task_ids,
        "selected_variants": list(selected),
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
