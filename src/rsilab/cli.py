"""Command-line interface for agy-rsi-lab."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from rsilab.drivers import (
    DEFAULT_EXEC_MODEL,
    DEFAULT_META_MODEL,
    AgyDriver,
    Driver,
    MockDriver,
)
from rsilab.evolver import evaluate_split, run_evolution
from rsilab.harness import load_harness
from rsilab.report import format_comparison_table, overall_mean
from rsilab.tasks import find_repo_root, load_tasks, verify_all_tasks


def _make_driver(driver_name: str) -> Driver:
    if driver_name == "agy":
        return AgyDriver()
    if driver_name == "mock":
        return MockDriver()
    raise ValueError(f"Unsupported driver: {driver_name}")


def _cmd_verify_tasks(args: argparse.Namespace) -> int:
    repo_root = find_repo_root()
    all_ok, rows = verify_all_tasks(repo_root)
    print(f"{'Task ID':<24} {'Split':<8} {'Starter Fail':<14} {'Ref Pass':<12} {'Status'}")
    print("-" * 74)
    for row in rows:
        s_col = f"{'YES' if row['starter_failed'] else 'NO'} ({row['starter_assertions']})"
        r_col = f"{'YES' if row['ref_passed'] else 'NO'} ({row['ref_assertions']})"
        st = "OK" if row["ok"] else f"FAIL: {row['ref_details']}"
        print(f"{row['task_id']:<24} {row['split']:<8} {s_col:<14} {r_col:<12} {st}")
    valid_count = sum(1 for r in rows if r["ok"])
    print("-" * 74)
    print(f"Verified {valid_count}/{len(rows)} tasks cleanly.")
    return 0 if all_ok and len(rows) == 16 else 1


def _cmd_eval(args: argparse.Namespace) -> int:
    repo_root = find_repo_root()
    harness_path = Path(args.harness)
    if not harness_path.is_absolute():
        harness_path = (Path.cwd() / harness_path).resolve()
    harness = load_harness(harness_path)
    tasks = load_tasks(repo_root, split=args.split, task_id=args.task)
    driver = _make_driver(args.driver)

    results = evaluate_split(
        tasks=tasks,
        harness=harness,
        driver=driver,
        exec_model=args.exec_model,
        repeats=args.repeats,
        task_timeout_sec=args.task_timeout,
        repo_root=repo_root,
    )

    mean = overall_mean(results)
    total_tokens = sum(r.total_tokens for r in results)
    summary_payload = {
        "harness": harness.to_dict(),
        "split": args.split,
        "driver": driver.name,
        "exec_model": args.exec_model,
        "repeats": args.repeats,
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

    print(f"Harness: {harness.name} | Split: {args.split} | Driver: {driver.name}")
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
    driver = _make_driver(args.driver)
    if args.out:
        out_dir = Path(args.out)
    else:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_dir = repo_root / "runs" / f"exp_{ts}"

    summary = run_evolution(
        repo_root=repo_root,
        driver=driver,
        out_dir=out_dir,
        exec_model=args.exec_model,
        meta_model=args.meta_model,
        max_rounds=args.rounds,
        repeats=args.repeats,
        task_timeout_sec=args.task_timeout,
        max_total_tokens=args.max_total_tokens,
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rsilab",
        description="agy-rsi-lab: Bounded Self-Improving Harness evaluation harness",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_verify = sub.add_parser(
        "verify-tasks",
        help="Verify all 16 frozen tasks (all starters FAIL, all reference solutions PASS).",
    )
    p_verify.set_defaults(func=_cmd_verify_tasks)

    p_eval = sub.add_parser("eval", help="Evaluate a harness on train, heldout, or all tasks.")
    p_eval.add_argument("--harness", required=True, help="Path to harness directory.")
    p_eval.add_argument(
        "--split",
        choices=("train", "heldout", "all"),
        default="train",
        help="Task split to evaluate.",
    )
    p_eval.add_argument(
        "--driver",
        choices=("agy", "mock"),
        default="mock",
        help="Execution driver.",
    )
    p_eval.add_argument("--task", default=None, help="Optional single task_id filter.")
    p_eval.add_argument(
        "--exec-model",
        default=DEFAULT_EXEC_MODEL,
        help=f"Executor model (default: {DEFAULT_EXEC_MODEL}).",
    )
    p_eval.add_argument("--repeats", type=int, default=1, help="Repeats per task.")
    p_eval.add_argument(
        "--task-timeout",
        type=int,
        default=150,
        help="Per-task timeout in seconds (default: 150).",
    )
    p_eval.add_argument("--out", default=None, help="Optional output directory.")
    p_eval.set_defaults(func=_cmd_eval)

    p_evolve = sub.add_parser("evolve", help="Run bounded RSI evolution and held-out comparison.")
    p_evolve.add_argument(
        "--driver",
        choices=("agy", "mock"),
        default="mock",
        help="Execution driver.",
    )
    p_evolve.add_argument(
        "--exec-model",
        default=DEFAULT_EXEC_MODEL,
        help=f"Executor model (default: {DEFAULT_EXEC_MODEL}).",
    )
    p_evolve.add_argument(
        "--meta-model",
        default=DEFAULT_META_MODEL,
        help=f"Meta-evolver model (default: {DEFAULT_META_MODEL}).",
    )
    p_evolve.add_argument("--rounds", type=int, default=3, help="Maximum RSI rounds.")
    p_evolve.add_argument("--repeats", type=int, default=1, help="Repeats per task.")
    p_evolve.add_argument(
        "--task-timeout",
        type=int,
        default=150,
        help="Per-task timeout in seconds (default: 150).",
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

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
