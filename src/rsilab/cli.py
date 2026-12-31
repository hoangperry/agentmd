"""Command-line interface for agy-rsi-lab."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from rsilab.ablation import parse_task_ids_arg, parse_variants_arg, run_ablation
from rsilab.cli_drivers import DRIVER_NAMES, get_driver
from rsilab.drivers import (
    DEFAULT_EXEC_MODEL,
    DEFAULT_META_MODEL,
    Driver,
)
from rsilab.evolver import evaluate_split, run_evolution, validate_parallel
from rsilab.harness import load_harness
from rsilab.paper_tables import aggregate_paper_tables
from rsilab.report import format_comparison_table, overall_mean
from rsilab.tasks import find_repo_root, load_tasks, verify_all_tasks


def _make_driver(
    driver_name: str,
    *,
    driver_cmd: str | None = None,
    safe_mode: bool = True,
    effort: str | None = None,
) -> Driver:
    return get_driver(
        driver_name,
        driver_cmd=driver_cmd,
        safe_mode=safe_mode,
        effort=effort,
    )


def _resolve_exec_model(driver_name: str, exec_model: str | None) -> str:
    if exec_model is not None:
        cleaned = exec_model.strip()
        if cleaned and cleaned.lower() != "default":
            return cleaned
    if driver_name in {"agy", "mock"}:
        return DEFAULT_EXEC_MODEL
    return ""


def _resolve_meta_model(driver_name: str, meta_model: str | None) -> str:
    if meta_model is not None:
        cleaned = meta_model.strip()
        if cleaned and cleaned.lower() != "default":
            return cleaned
    if driver_name in {"agy", "mock"}:
        return DEFAULT_META_MODEL
    return ""


def _add_driver_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--driver",
        choices=DRIVER_NAMES,
        default="mock",
        help=f"Execution driver (choices: {', '.join(DRIVER_NAMES)}; default: mock).",
    )
    parser.add_argument(
        "--driver-cmd",
        default=None,
        help="Command template for --driver custom (split via shlex.split, shell=False).",
    )
    parser.add_argument(
        "--effort",
        default=None,
        help="Optional reasoning effort passed to supporting drivers (claude, codex).",
    )
    parser.add_argument(
        "--safe-mode",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Run Claude driver with --safe-mode (default: enabled).",
    )


def _parse_parallel(raw: str) -> int:
    try:
        val = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid integer for --parallel: {raw!r}") from exc
    try:
        return validate_parallel(val)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _parse_variants(raw: str) -> tuple[str, ...]:
    try:
        return parse_variants_arg(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _parse_task_ids(raw: str) -> tuple[str, ...]:
    try:
        parsed = parse_task_ids_arg(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    assert parsed is not None
    return parsed


def _resolve_path(raw: str) -> Path:
    p = Path(raw)
    if not p.is_absolute():
        p = (Path.cwd() / p).resolve()
    return p


def _cmd_verify_tasks(args: argparse.Namespace) -> int:
    repo_root = find_repo_root()
    all_ok, rows = verify_all_tasks(repo_root, suite=args.suite)
    print(f"{'Task ID':<24} {'Suite':<9} {'Split':<8} {'Starter Fail':<14} {'Ref Pass':<12} {'Status'}")
    print("-" * 84)
    for row in rows:
        s_col = f"{'YES' if row['starter_failed'] else 'NO'} ({row['starter_assertions']})"
        r_col = f"{'YES' if row['ref_passed'] else 'NO'} ({row['ref_assertions']})"
        st = "OK" if row["ok"] else f"FAIL: {row['ref_details']}"
        print(f"{row['task_id']:<24} {row['suite']:<9} {row['split']:<8} {s_col:<14} {r_col:<12} {st}")
    valid_count = sum(1 for r in rows if r["ok"])
    print("-" * 84)
    print(f"Verified {valid_count}/{len(rows)} tasks cleanly (suite={args.suite}).")
    return 0 if all_ok and len(rows) > 0 else 1


def _cmd_eval(args: argparse.Namespace) -> int:
    repo_root = find_repo_root()
    harness = load_harness(_resolve_path(args.harness))
    tasks = load_tasks(repo_root, split=args.split, task_id=args.task, suite=args.suite)
    driver = _make_driver(
        args.driver,
        driver_cmd=getattr(args, "driver_cmd", None),
        safe_mode=getattr(args, "safe_mode", True),
        effort=getattr(args, "effort", None),
    )
    exec_model = _resolve_exec_model(args.driver, args.exec_model)

    results = evaluate_split(
        tasks=tasks,
        harness=harness,
        driver=driver,
        exec_model=exec_model,
        repeats=args.repeats,
        task_timeout_sec=args.task_timeout,
        repo_root=repo_root,
        parallel=args.parallel,
    )

    mean = overall_mean(results)
    total_tokens = sum(r.total_tokens for r in results)
    summary_payload = {
        "harness": harness.to_dict(),
        "suite": args.suite,
        "split": args.split,
        "driver": driver.name,
        "exec_model": exec_model,
        "repeats": args.repeats,
        "parallel": args.parallel,
        "mean_score": mean,
        "passed_attempts": sum(1 for r in results if r.passed),
        "total_attempts": len(results),
        "total_tokens": total_tokens,
        "results": [r.to_dict() for r in results],
    }

    if args.out:
        out_dir = Path(args.out).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "eval_results.json").write_text(
            json.dumps(summary_payload, indent=2) + "\n",
            encoding="utf-8",
        )

    print(
        f"Harness: {harness.name} | Suite: {args.suite} | Split: {args.split} "
        f"| Driver: {driver.name} | Parallel: {args.parallel}"
    )
    for r in results:
        print(
            f"  {r.task_id:<24} r={r.repeat_index} passed={str(r.passed):<5} "
            f"asserts={r.assertions_passed}/{r.assertions_total} "
            f"clean={r.final_state_clean} wrapper={r.tool_wrapper_invoked} "
            f"tokens={r.total_tokens} turns={r.num_turns} dur={r.duration_seconds:.2f}s "
            f"cluster={r.error_cluster or 'none'}"
        )
    print(f"Mean score: {mean * 100:.1f}% | Total tokens: {total_tokens:,}")
    return 0


def _cmd_evolve(args: argparse.Namespace) -> int:
    repo_root = find_repo_root()
    driver = _make_driver(
        args.driver,
        driver_cmd=getattr(args, "driver_cmd", None),
        safe_mode=getattr(args, "safe_mode", True),
        effort=getattr(args, "effort", None),
    )
    exec_model = _resolve_exec_model(args.driver, args.exec_model)
    meta_model = _resolve_meta_model(args.driver, args.meta_model)
    if args.out:
        out_dir = Path(args.out)
    else:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_dir = repo_root / "runs" / f"exp_{ts}"

    summary = run_evolution(
        repo_root=repo_root,
        driver=driver,
        out_dir=out_dir,
        exec_model=exec_model,
        meta_model=meta_model,
        max_rounds=args.rounds,
        repeats=args.repeats,
        task_timeout_sec=args.task_timeout,
        meta_timeout_sec=args.meta_timeout,
        max_total_tokens=args.max_total_tokens,
        suite=args.suite,
        gate_mode=args.gate_mode,
        min_efficiency_gain=args.min_efficiency_gain,
        parallel=args.parallel,
    )
    print(format_comparison_table(summary.to_dict()))
    print(f"\nArtifacts written to: {out_dir.resolve()}")
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    exp_dir = Path(args.exp_dir).resolve()
    summary_path = exp_dir / "summary.json"
    if not summary_path.is_file():
        print(f"Error: summary.json not found in {exp_dir}", file=sys.stderr)
        return 1
    data = json.loads(summary_path.read_text(encoding="utf-8"))
    print(format_comparison_table(data))
    return 0


def _cmd_ablate(args: argparse.Namespace) -> int:
    repo_root = find_repo_root()
    driver = _make_driver(
        args.driver,
        driver_cmd=getattr(args, "driver_cmd", None),
        safe_mode=getattr(args, "safe_mode", True),
        effort=getattr(args, "effort", None),
    )
    exec_model = _resolve_exec_model(args.driver, args.exec_model)
    out_dir = _resolve_path(args.out)

    summary = run_ablation(
        repo_root=repo_root,
        seed_harness_dir=_resolve_path(args.seed_harness),
        evolved_harness_dir=_resolve_path(args.evolved_harness),
        textbook_harness_dir=_resolve_path(args.textbook_harness),
        out_dir=out_dir,
        driver=driver,
        suite=args.suite,
        split=args.split,
        exec_model=exec_model,
        repeats=args.repeats,
        parallel=args.parallel,
        task_timeout_sec=args.task_timeout,
        variants=args.variants,
        task_ids=args.task_ids,
    )
    print(f"Ablation complete ({summary['ablation_id']}): {summary['n_tasks']} tasks x {summary['repeats']} repeats")
    for key, row in summary["variants"].items():
        acc = row["ci"]["accuracy"]["mean"] * 100.0
        tok = row["total_tokens"]
        dur = row["duration_seconds"]
        print(f"  {key:<24} acc={acc:5.1f}% tokens={tok:>8,} dur={dur:7.3f}s")
    print(f"Artifacts written to: {out_dir}")
    return 0


def _cmd_paper_tables(args: argparse.Namespace) -> int:
    exp_dirs = [_resolve_path(p) for p in args.exp_dirs]
    ablation_dirs = [_resolve_path(p) for p in (args.ablation_dirs or [])]
    out_dir = _resolve_path(args.out)
    payload = aggregate_paper_tables(
        exp_dirs=exp_dirs,
        ablation_dirs=ablation_dirs,
        out_dir=out_dir,
    )
    print(
        f"Aggregated {payload['n_experiments']} experiment(s) and "
        f"{payload['n_ablations']} ablation(s) into {out_dir}"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rsilab",
        description="agy-rsi-lab: Bounded Self-Improving Harness evaluation harness",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_verify = sub.add_parser(
        "verify-tasks",
        help="Verify frozen tasks (all starters FAIL, all reference solutions PASS).",
    )
    p_verify.add_argument(
        "--suite",
        choices=("standard", "hard", "hard_v2", "all"),
        default="standard",
        help="Task suite to verify (default: standard).",
    )
    p_verify.set_defaults(func=_cmd_verify_tasks)

    p_eval = sub.add_parser("eval", help="Evaluate a harness on train, heldout, or all tasks.")
    p_eval.add_argument("--harness", required=True, help="Path to harness directory.")
    p_eval.add_argument(
        "--suite",
        choices=("standard", "hard", "hard_v2", "all"),
        default="standard",
        help="Task suite to evaluate (default: standard).",
    )
    p_eval.add_argument(
        "--split",
        choices=("train", "heldout", "all"),
        default="train",
        help="Task split to evaluate.",
    )
    _add_driver_args(p_eval)
    p_eval.add_argument("--task", default=None, help="Optional single task_id filter.")
    p_eval.add_argument(
        "--exec-model",
        default=None,
        help=f"Executor model (default: {DEFAULT_EXEC_MODEL} for agy/mock; driver default otherwise).",
    )
    p_eval.add_argument("--repeats", type=int, default=1, help="Repeats per task.")
    p_eval.add_argument(
        "--parallel",
        type=_parse_parallel,
        default=1,
        help="Bounded parallelism workers in [1, 8] (default: 1).",
    )
    p_eval.add_argument(
        "--task-timeout",
        type=int,
        default=180,
        help="Per-task timeout in seconds (default: 180).",
    )
    p_eval.add_argument("--out", default=None, help="Optional output directory.")
    p_eval.set_defaults(func=_cmd_eval)

    p_evolve = sub.add_parser("evolve", help="Run bounded RSI evolution and held-out comparison.")
    p_evolve.add_argument(
        "--suite",
        choices=("standard", "hard", "hard_v2", "all"),
        default="standard",
        help="Task suite to evolve on (default: standard).",
    )
    p_evolve.add_argument(
        "--gate-mode",
        choices=("accuracy", "pareto"),
        default="pareto",
        help="Acceptance gate mode (default: pareto).",
    )
    p_evolve.add_argument(
        "--min-efficiency-gain",
        type=float,
        default=0.15,
        help="Minimum token/duration reduction ratio for Pareto efficiency dominance (default: 0.15).",
    )
    _add_driver_args(p_evolve)
    p_evolve.add_argument(
        "--exec-model",
        default=None,
        help=f"Executor model (default: {DEFAULT_EXEC_MODEL} for agy/mock; driver default otherwise).",
    )
    p_evolve.add_argument(
        "--meta-model",
        default=None,
        help=f"Meta-evolver model (default: {DEFAULT_META_MODEL} for agy/mock; driver default otherwise).",
    )
    p_evolve.add_argument("--rounds", type=int, default=3, help="Maximum RSI rounds.")
    p_evolve.add_argument("--repeats", type=int, default=1, help="Repeats per task.")
    p_evolve.add_argument(
        "--parallel",
        type=_parse_parallel,
        default=1,
        help="Bounded parallelism workers in [1, 8] (default: 1).",
    )
    p_evolve.add_argument(
        "--task-timeout",
        type=int,
        default=180,
        help="Per-task timeout in seconds (default: 180).",
    )
    p_evolve.add_argument(
        "--meta-timeout",
        type=int,
        default=240,
        help="Meta-evolver timeout in seconds (default: 240).",
    )
    p_evolve.add_argument(
        "--max-total-tokens",
        type=int,
        default=1_500_000,
        help="Hard cumulative token budget circuit breaker.",
    )
    p_evolve.add_argument("--out", default=None, help="Output directory for experiment artifacts.")
    p_evolve.set_defaults(func=_cmd_evolve)

    p_compare = sub.add_parser("compare", help="Display comparison summary from an experiment directory.")
    p_compare.add_argument("--exp-dir", required=True, help="Experiment directory containing summary.json.")
    p_compare.set_defaults(func=_cmd_compare)

    p_ablate = sub.add_parser(
        "ablate",
        help="Run 3-way causal ablation across seed, textbook, single-surface ablations, and evolved harnesses.",
    )
    p_ablate.add_argument("--seed-harness", required=True, help="Path to seed harness directory.")
    p_ablate.add_argument("--evolved-harness", required=True, help="Path to evolved harness directory.")
    p_ablate.add_argument("--textbook-harness", required=True, help="Path to textbook baseline harness directory.")
    p_ablate.add_argument(
        "--suite",
        choices=("standard", "hard", "hard_v2", "all"),
        default="standard",
        help="Task suite (default: standard).",
    )
    p_ablate.add_argument(
        "--variants",
        type=_parse_variants,
        default=None,
        help="Optional comma-separated subset of ablation variants (default: all 6).",
    )
    p_ablate.add_argument(
        "--task-ids",
        type=_parse_task_ids,
        default=None,
        help="Optional comma-separated subset of task IDs to evaluate (default: all tasks in suite/split).",
    )
    p_ablate.add_argument(
        "--split",
        choices=("train", "heldout", "all"),
        default="heldout",
        help="Task split to evaluate (default: heldout).",
    )
    _add_driver_args(p_ablate)
    p_ablate.add_argument(
        "--exec-model",
        default=None,
        help=f"Executor model (default: {DEFAULT_EXEC_MODEL} for agy/mock; driver default otherwise).",
    )
    p_ablate.add_argument("--repeats", type=int, default=3, help="Repeats per task (default: 3).")
    p_ablate.add_argument(
        "--parallel",
        type=_parse_parallel,
        default=1,
        help="Bounded parallelism workers in [1, 8] (default: 1).",
    )
    p_ablate.add_argument(
        "--task-timeout",
        type=int,
        default=180,
        help="Per-task timeout in seconds (default: 180).",
    )
    p_ablate.add_argument("--out", required=True, help="Output directory for ablation artifacts.")
    p_ablate.set_defaults(func=_cmd_ablate)

    p_paper = sub.add_parser(
        "paper-tables",
        help="Aggregate experiment and ablation summaries into publication-ready Markdown, CSV, and JSON tables.",
    )
    p_paper.add_argument(
        "--exp-dirs",
        nargs="+",
        required=True,
        help="One or more experiment directories containing summary.json.",
    )
    p_paper.add_argument(
        "--ablation-dirs",
        nargs="*",
        default=[],
        help="Optional ablation directories containing ablation_summary.json.",
    )
    p_paper.add_argument(
        "--latex",
        action="store_true",
        default=False,
        help="Emit LaTeX booktabs tables and vector SVG figures (always emitted by default in v0.3).",
    )
    p_paper.add_argument("--out", required=True, help="Output directory for paper tables.")
    p_paper.set_defaults(func=_cmd_paper_tables)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
