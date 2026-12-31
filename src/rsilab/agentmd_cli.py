"""Neutral community CLI (`agentmd`) for multi-CLI instruction auditing, causal pruning & compiling."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from rsilab import __version__
from rsilab.cli_drivers import DRIVER_NAMES, detect_drivers, get_driver
from rsilab.drivers import DEFAULT_EXEC_MODEL, DEFAULT_META_MODEL
from rsilab.evolver import validate_parallel
from rsilab.fixer import (
    fix_instruction_file,
    render_fix_output,
)
from rsilab.harness import MAX_PROMPT_CHARS
from rsilab.linter import (
    lint_repository,
    render_lint_output,
    should_fail_lint,
)
from rsilab.syncer import (
    render_sync_output,
    sync_repository,
)
from rsilab.md_pruner import (
    EFFICIENCY_KEEP_THRESHOLD_PCT,
    export_pack,
    format_audit_terminal,
    format_compile_terminal,
    format_prune_terminal,
    list_packs,
    load_pack,
    run_audit,
    run_compile,
    run_prune,
)
from rsilab.repo_tasks import (
    init_repo_manifest,
    load_repo_manifest,
    verify_repo_manifest,
)
from rsilab.task_miner import (
    format_mine_terminal,
    mine_repo_tasks,
)


def _resolve_path(raw: str) -> Path:
    p = Path(raw)
    if not p.is_absolute():
        p = (Path.cwd() / p).resolve()
    return p


def _parse_parallel(raw: str) -> int:
    try:
        val = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid integer for --parallel: {raw!r}") from exc
    try:
        return validate_parallel(val)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _default_run_dir(prefix: str) -> Path:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return (Path.cwd() / ".agentmd" / "runs" / f"{prefix}_{ts}").resolve()


def _resolve_exec_model(driver_name: str, model: str | None) -> str:
    if model:
        return model
    if driver_name == "agy":
        return DEFAULT_EXEC_MODEL
    return ""


def _resolve_meta_model(driver_name: str, meta_model: str | None, exec_model: str | None) -> str:
    if meta_model:
        return meta_model
    if exec_model:
        return exec_model
    if driver_name == "agy":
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
        help="Command template for --driver custom (split via shlex.split, shell=False; supports {prompt_file}, {workdir}, {model}, {mode}, {harness_file}).",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Model identifier passed to the chosen CLI driver.",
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
        help="Run Claude driver with --safe-mode to avoid host ~/.claude leakage (default: enabled; use --no-safe-mode to disable).",
    )


def _cmd_lint(args: argparse.Namespace) -> int:
    repo_path = _resolve_path(args.path)
    report = lint_repository(repo_path, files=args.file or None)
    rendered = render_lint_output(report, args.format)
    if args.out:
        out_path = _resolve_path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
        s = report["summary"]
        print(
            f"Wrote {args.format} lint report -> {out_path} "
            f"(score={s['score']}/100 ({s['grade']}), findings={s['counts']['total']})"
        )
    else:
        if rendered:
            print(rendered, end="" if rendered.endswith("\n") else "\n")
    return 1 if should_fail_lint(report, args.fail_on) else 0


def _raw_path(raw: str) -> Path:
    p = Path(raw)
    if not p.is_absolute():
        return Path.cwd() / p
    return p


def _cmd_fix(args: argparse.Namespace) -> int:
    if args.target and args.file:
        raise ValueError("Specify either a positional file path or --file, not both.")

    if args.repo is not None:
        repo_path = _raw_path(args.repo)
        file_arg: str | Path | None = args.file if args.file is not None else args.target
    elif args.file is not None:
        repo_path = Path.cwd()
        file_arg = args.file
    elif args.target is not None:
        cand = Path(args.target)
        if cand.is_absolute():
            if not cand.is_symlink() and cand.is_dir():
                repo_path = cand
                file_arg = None
            else:
                try:
                    cand.relative_to(Path.cwd())
                    repo_path = Path.cwd()
                    file_arg = cand
                except ValueError:
                    repo_path = cand.parent
                    file_arg = cand
        else:
            full = Path.cwd() / cand
            if not full.is_symlink() and full.is_dir():
                repo_path = full
                file_arg = None
            else:
                repo_path = Path.cwd()
                file_arg = args.target
    else:
        repo_path = Path.cwd()
        file_arg = None

    if args.write:
        mode = "write"
    elif args.out is not None:
        mode = "out"
    else:
        mode = "dry-run"

    report = fix_instruction_file(
        repo_path,
        file_path=file_arg,
        mode=mode,
        out_path=args.out,
        rules=args.rules,
        add_turn_budget=not args.no_add_turn_budget,
        drop_stale_lines=args.drop_stale_lines,
    )
    rendered = render_fix_output(report, args.format)
    print(rendered, end="" if rendered.endswith("\n") else "\n")
    return 0


def _cmd_sync(args: argparse.Namespace) -> int:
    repo_path = _raw_path(args.repo)
    if args.write:
        mode = "write"
    elif args.check:
        mode = "check"
    else:
        mode = "dry-run"

    report = sync_repository(
        repo_path,
        source=args.source,
        targets=args.targets,
        select_all=args.all,
        mode=mode,
    )
    rendered = render_sync_output(report, args.format)
    print(rendered, end="" if rendered.endswith("\n") else "\n")
    if mode == "check":
        return 0 if report["in_sync"] else 1
    return 0


def _cmd_mine(args: argparse.Namespace) -> int:
    repo_path = _resolve_path(args.repo)
    out_dir = _resolve_path(args.out) if args.out else (Path.cwd() / ".agentmd" / "mined").resolve()
    report = mine_repo_tasks(
        repo_path=repo_path,
        out_dir=out_dir,
        limit=args.limit,
        scan_commits=args.scan_commits,
        max_source_files=args.max_source_files,
        max_diff_lines=args.max_diff_lines,
        bugfix_only=args.bugfix_only,
        verify=not args.no_verify,
        verify_cmd_template=args.verify_cmd,
        split_ratio=args.split_ratio,
        include_file_hints=not args.no_file_hints,
        timeout_seconds=args.timeout,
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_mine_terminal(report))
    return 0


def _cmd_drivers(args: argparse.Namespace) -> int:
    rows = detect_drivers()
    if args.json:
        print(json.dumps({"drivers": rows}, indent=2))
        return 0
    print(f"{'Driver':<12} {'Status':<13} {'Binary':<18} {'Description'}")
    print("-" * 86)
    for r in rows:
        print(f"{r['name']:<12} {r['status']:<13} {r['binary']:<18} {r['description']}")
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    repo_path = _resolve_path(args.repo)
    out_path = _resolve_path(args.out) if args.out else None
    info = init_repo_manifest(
        repo_path=repo_path,
        out_path=out_path,
        from_git=args.from_git,
        target_file=args.target_file,
        force=args.force,
    )
    if args.json:
        print(json.dumps(info, indent=2))
        return 0
    print(f"Initialized manifest: {info['manifest_path']}")
    print(
        f"  repo={info['repo_path']} | target={info['target_file']} | "
        f"runner={info['detected_runner']} ({' '.join(info['verify_cmd'])}) | tasks={info['num_tasks']}"
    )
    return 0


def _cmd_verify_tasks(args: argparse.Namespace) -> int:
    tasks_path = _resolve_path(args.tasks)
    result = verify_repo_manifest(tasks_path, dry_run=args.dry_run)
    if args.json:
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    mode = "dry-run" if result["dry_run"] else "execute"
    print(
        f"Manifest ({mode}): {result['manifest_path']} | "
        f"target={result['target_file']} | tasks={result['num_tasks']}"
    )
    print(f"{'Task ID':<28} {'Split':<8} {'Ref':<12} {'Status'}")
    print("-" * 80)
    for row in result["tasks"]:
        print(
            f"{row['task_id']:<28} {row['split']:<8} {str(row['base_ref'])[:12]:<12} {row['status']}"
        )
    ok_n = sum(1 for r in result["tasks"] if r["ok"])
    print("-" * 80)
    print(f"Verified {ok_n}/{result['num_tasks']} tasks ({'OK' if result['ok'] else 'FAILED'}).")
    return 0 if result["ok"] else 1


def _cmd_audit(args: argparse.Namespace) -> int:
    manifest = load_repo_manifest(_resolve_path(args.tasks))
    driver = get_driver(
        args.driver,
        driver_cmd=args.driver_cmd,
        safe_mode=args.safe_mode,
        effort=args.effort,
    )
    out_dir = _resolve_path(args.out) if args.out else _default_run_dir("audit")
    model = _resolve_exec_model(args.driver, args.model)
    report = run_audit(
        manifest=manifest,
        driver=driver,
        model=model,
        out_dir=out_dir,
        split=args.split,
        repeats=args.repeats,
        parallel=args.parallel,
        timeout_override=args.timeout,
        compare_turn_budget=args.compare_turn_budget,
        turn_budget_pack=args.turn_budget_pack,
    )
    print(format_audit_terminal(report))
    print(f"Report: {out_dir / 'audit_report.md'}  (JSON: {out_dir / 'audit_report.json'})")
    return 0


def _cmd_prune(args: argparse.Namespace) -> int:
    manifest = load_repo_manifest(_resolve_path(args.tasks))
    driver = get_driver(
        args.driver,
        driver_cmd=args.driver_cmd,
        safe_mode=args.safe_mode,
        effort=args.effort,
    )

    out_md_path: Path | None = None
    if args.out_dir:
        out_dir = _resolve_path(args.out_dir)
        if args.out:
            out_md_path = _resolve_path(args.out)
    elif args.out:
        raw_out = _resolve_path(args.out)
        if raw_out.suffix.lower() in {".md", ".markdown", ".txt"}:
            out_md_path = raw_out
            out_dir = raw_out.parent
        else:
            out_dir = raw_out
    else:
        out_dir = _default_run_dir("prune")

    model = _resolve_exec_model(args.driver, args.model)
    report = run_prune(
        manifest=manifest,
        driver=driver,
        model=model,
        out_dir=out_dir,
        strategy=args.strategy,
        keep_sections=args.keep_section or (),
        max_restore=args.max_restore,
        efficiency_keep_threshold_pct=args.efficiency_keep_pct,
        in_place=args.in_place,
        out_md_path=out_md_path,
        split=args.split,
        repeats=args.repeats,
        parallel=args.parallel,
        timeout_override=args.timeout,
    )
    print(format_prune_terminal(report))
    print(
        f"Pruned: {report['out_md_path']}  |  Diff: {out_dir / 'pruned.diff'}  |  Report: {out_dir / 'prune_report.md'}"
    )
    return 0


def _cmd_compile(args: argparse.Namespace) -> int:
    manifest = load_repo_manifest(_resolve_path(args.tasks))
    driver = get_driver(
        args.driver,
        driver_cmd=args.driver_cmd,
        safe_mode=args.safe_mode,
        effort=args.effort,
    )
    out_dir = _resolve_path(args.out) if args.out else _default_run_dir("compile")
    exec_model = _resolve_exec_model(args.driver, args.model)
    meta_model = _resolve_meta_model(args.driver, args.meta_model, exec_model)
    report = run_compile(
        manifest=manifest,
        driver=driver,
        exec_model=exec_model,
        meta_model=meta_model,
        out_dir=out_dir,
        rounds=args.rounds,
        repeats=args.repeats,
        parallel=args.parallel,
        min_efficiency_gain=args.min_efficiency_gain,
        max_chars=args.max_chars,
        task_timeout_sec=args.timeout,
        meta_timeout_sec=args.meta_timeout,
        prune_winner=not args.no_prune,
        max_restore=args.max_restore,
    )
    print(format_compile_terminal(report))
    print(
        f"Compiled: {report['compiled_md_path']}  |  Diff: {report['compiled_diff_path']}  |  Report: {out_dir / 'compile_report.md'}"
    )
    return 0


def _cmd_pack(args: argparse.Namespace) -> int:
    if args.list:
        packs = list_packs()
        if args.json:
            print(json.dumps({"packs": packs}, indent=2))
            return 0
        print(f"{'Pack Name':<22} {'Bytes':>7}  {'Description'}")
        print("-" * 86)
        for p in packs:
            print(f"{p['name']:<22} {p['bytes']:>7}  {p['description']}")
        return 0

    if args.show:
        print(load_pack(args.show), end="")
        return 0

    if args.export:
        if not args.out:
            print("Error: --export requires --out <path>", file=sys.stderr)
            return 2
        dest = export_pack(args.export, _resolve_path(args.out), force=args.force)
        print(f"Exported pack '{args.export}' -> {dest}")
        return 0

    print("Error: specify one of --list, --show <name>, or --export <name> --out <path>", file=sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentmd",
        description="agentmd: Neutral multi-CLI auditor, causal section pruner & compiler for AGENTS.md / CLAUDE.md.",
    )
    parser.add_argument("--version", action="version", version=f"agentmd {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # lint
    p_lint = sub.add_parser(
        "lint",
        help="Zero-cost instant static linter for AGENTS.md, CLAUDE.md, GEMINI.md, .cursorrules & Copilot instructions.",
    )
    p_lint.add_argument("path", nargs="?", default=".", help="Repository path to lint (default: .).")
    p_lint.add_argument("--file", action="append", default=[], help="Explicit instruction file to lint (repeatable).")
    p_lint.add_argument(
        "--format",
        choices=("text", "markdown", "json", "sarif", "github"),
        default="text",
        help="Output format (default: text).",
    )
    p_lint.add_argument(
        "--fail-on",
        choices=("none", "warn", "warning", "error"),
        default="none",
        help="Exit 1 when findings reach this severity threshold (default: none).",
    )
    p_lint.add_argument("--out", default=None, help="Write formatted lint output to file.")
    p_lint.set_defaults(func=_cmd_lint)

    # fix
    p_fix = sub.add_parser(
        "fix",
        help="Deterministic, fence-aware, 0-LLM-token auto-fixer for agent instruction files.",
    )
    p_fix.add_argument("target", nargs="?", default=None, help="Optional instruction file path (or repo directory).")
    p_fix.add_argument("--repo", default=None, help="Repository root path (default: .).")
    p_fix.add_argument("--file", default=None, help="Target instruction file relative to --repo.")
    fix_mode = p_fix.add_mutually_exclusive_group()
    fix_mode.add_argument("--dry-run", action="store_true", default=False, help="Preview fixes and diff without writing (default).")
    fix_mode.add_argument("--write", action="store_true", default=False, help="Atomically overwrite target instruction file in place.")
    fix_mode.add_argument("--out", default=None, help="Write fixed output to a separate destination file.")
    p_fix.add_argument("--rules", default=None, help="Comma-separated rule IDs to fix (e.g. AMD002,AMD003,AMD006,AMD007).")
    p_fix.add_argument("--no-add-turn-budget", action="store_true", default=False, help="Do not append the compact ## Turn Budget section for AMD007.")
    p_fix.add_argument("--drop-stale-lines", action="store_true", default=False, help="Opt-in to remove standalone bullets referencing missing paths/commands.")
    p_fix.add_argument(
        "--format",
        choices=("text", "markdown", "json"),
        default="text",
        help="Output format (default: text).",
    )
    p_fix.set_defaults(func=_cmd_fix)

    # sync
    p_sync = sub.add_parser(
        "sync",
        help="Compile one canonical source file into CLAUDE.md, GEMINI.md, Cursor .mdc & Copilot instructions with drift checks.",
    )
    p_sync.add_argument("--repo", default=".", help="Repository root path (default: .).")
    p_sync.add_argument("--source", default=None, help="Canonical source file path (default: auto-detect AGENTS.md).")
    sync_sel = p_sync.add_mutually_exclusive_group()
    sync_sel.add_argument("--targets", default=None, help="Comma-separated subset of targets: claude,gemini,cursor,copilot.")
    sync_sel.add_argument("--all", action="store_true", default=False, help="Sync all canonical targets (excluding source itself).")
    sync_mode = p_sync.add_mutually_exclusive_group()
    sync_mode.add_argument("--dry-run", action="store_true", default=False, help="Preview diffs and status without writing (default).")
    sync_mode.add_argument("--write", action="store_true", default=False, help="Atomically write managed blocks to selected targets.")
    sync_mode.add_argument("--check", action="store_true", default=False, help="CI drift gate: exit 0 if all targets are in sync, exit 1 otherwise.")
    p_sync.add_argument(
        "--format",
        choices=("text", "markdown", "json"),
        default="text",
        help="Output format (default: text).",
    )
    p_sync.set_defaults(func=_cmd_sync)

    # mine
    p_mine = sub.add_parser(
        "mine",
        help="Mine verified real-git regression tasks (dual-invariant checked) into a ready-to-run tasks.json.",
    )
    p_mine.add_argument("--repo", default=".", help="Target git repository (read-only; default: .).")
    p_mine.add_argument("--out", default=None, help="Output directory for tasks.json, patches/, and mine_report.* (default: .agentmd/mined).")
    p_mine.add_argument("--limit", type=int, default=6, help="Maximum accepted tasks to mine (default: 6).")
    p_mine.add_argument("--scan-commits", type=int, default=50, help="Number of recent non-merge commits to scan (default: 50).")
    p_mine.add_argument("--max-source-files", type=int, default=6, help="Maximum changed source files per commit (default: 6).")
    p_mine.add_argument("--max-diff-lines", type=int, default=300, help="Maximum source+test diff lines per commit (default: 300).")
    p_mine.add_argument("--bugfix-only", action="store_true", default=False, help="Restrict candidates strictly to bugfix-like commit subjects.")
    p_mine.add_argument("--no-verify", action="store_true", default=False, help="Skip dual-invariant git execution verification.")
    p_mine.add_argument(
        "--verify-cmd",
        default=None,
        help="Custom verify command template (split via shlex.split, shell=False; supports {test_files}).",
    )
    p_mine.add_argument("--split-ratio", type=float, default=0.5, help="Fraction of tasks assigned to train split (default: 0.5).")
    p_mine.add_argument("--no-file-hints", action="store_true", default=False, help="Omit changed source-file hints from generated prompts.")
    p_mine.add_argument("--timeout", type=int, default=60, help="Per-verification timeout in seconds (default: 60).")
    p_mine.add_argument("--json", action="store_true", default=False, help="Emit mine report JSON to stdout.")
    p_mine.set_defaults(func=_cmd_mine)

    # drivers
    p_drivers = sub.add_parser("drivers", help="Detect installed CLI drivers and their availability.")
    p_drivers.add_argument("--json", action="store_true", default=False, help="Emit JSON output.")
    p_drivers.set_defaults(func=_cmd_drivers)

    # init
    p_init = sub.add_parser("init", help="Scaffold a Schema 1.0 .agentmd/tasks.json manifest.")
    p_init.add_argument("--repo", default=".", help="Path to target git repository (default: .).")
    p_init.add_argument("--out", default=None, help="Output path for manifest (default: <repo>/.agentmd/tasks.json).")
    p_init.add_argument("--from-git", type=int, default=0, help="Scaffold N candidate regression tasks from recent non-merge commits.")
    p_init.add_argument("--target-file", default=None, help="Override detected AGENTS.md / CLAUDE.md path.")
    p_init.add_argument("--force", action="store_true", default=False, help="Overwrite existing manifest.")
    p_init.add_argument("--json", action="store_true", default=False, help="Emit JSON output.")
    p_init.set_defaults(func=_cmd_init)

    # verify-tasks
    p_verify = sub.add_parser("verify-tasks", help="Validate manifest schema, path safety, and verify_cmd.")
    p_verify.add_argument("--tasks", default=".agentmd/tasks.json", help="Path to tasks.json manifest.")
    p_verify.add_argument("--dry-run", action="store_true", default=False, help="Validate schema, paths, and refs without running test suites.")
    p_verify.add_argument("--json", action="store_true", default=False, help="Emit JSON output.")
    p_verify.set_defaults(func=_cmd_verify_tasks)

    # audit
    p_audit = sub.add_parser("audit", help="Audit AGENTS.md / CLAUDE.md against seed baseline for Checklist Tax.")
    p_audit.add_argument("--tasks", default=".agentmd/tasks.json", help="Path to tasks.json manifest.")
    _add_driver_args(p_audit)
    p_audit.add_argument("--split", choices=("train", "heldout", "all"), default="all", help="Task split to evaluate (default: all).")
    p_audit.add_argument("--repeats", type=int, default=1, help="Repeats per task (default: 1).")
    p_audit.add_argument("--parallel", type=_parse_parallel, default=1, help="Bounded parallelism in [1, 8] (default: 1).")
    p_audit.add_argument("--timeout", type=int, default=None, help="Optional per-task timeout override in seconds.")
    p_audit.add_argument("--compare-turn-budget", action="store_true", default=False, help="Also benchmark against built-in turn-budget pack.")
    p_audit.add_argument("--turn-budget-pack", default="turn-budget-core", help="Pack name for --compare-turn-budget (default: turn-budget-core).")
    p_audit.add_argument("--out", default=None, help="Output directory for audit reports.")
    p_audit.set_defaults(func=_cmd_audit)

    # prune
    p_prune = sub.add_parser("prune", help="Causally prune dead-weight and tax sections with Zero-Regression confirmation.")
    p_prune.add_argument("--tasks", default=".agentmd/tasks.json", help="Path to tasks.json manifest.")
    _add_driver_args(p_prune)
    p_prune.add_argument("--strategy", choices=("leave-one-out", "single-section"), default="leave-one-out", help="Pruning attribution strategy (default: leave-one-out).")
    p_prune.add_argument("--keep-section", action="append", default=[], help="Pin a section slug so it is never pruned (repeatable).")
    p_prune.add_argument("--max-restore", type=int, default=2, help="Max greedy restore iterations on interaction regressions (default: 2).")
    p_prune.add_argument(
        "--efficiency-keep-pct",
        type=float,
        default=EFFICIENCY_KEEP_THRESHOLD_PCT,
        help=f"Protection threshold (%%) to keep efficiency-driving sections whose removal worsens tokens or duration at saturated accuracy (default: {EFFICIENCY_KEEP_THRESHOLD_PCT:.1f}).",
    )
    p_prune.add_argument("--in-place", action="store_true", default=False, help="Overwrite target file ONLY if mandatory confirmation passes with 0 regressions.")
    p_prune.add_argument("--out", default=None, help="Output path for pruned Markdown (default: <out-dir>/<target_stem>.pruned.md).")
    p_prune.add_argument("--out-dir", default=None, help="Output directory for prune reports and diff.")
    p_prune.add_argument("--split", choices=("train", "heldout", "all"), default="train", help="Task split to prune on (default: train).")
    p_prune.add_argument("--repeats", type=int, default=1, help="Repeats per task (default: 1).")
    p_prune.add_argument("--parallel", type=_parse_parallel, default=1, help="Bounded parallelism in [1, 8] (default: 1).")
    p_prune.add_argument("--timeout", type=int, default=None, help="Optional per-task timeout override in seconds.")
    p_prune.set_defaults(func=_cmd_prune)

    # compile
    p_compile = sub.add_parser("compile", help="Bounded steered offline compilation, pruning, and sealed held-out verification.")
    p_compile.add_argument("--tasks", default=".agentmd/tasks.json", help="Path to tasks.json manifest.")
    _add_driver_args(p_compile)
    p_compile.add_argument("--meta-model", default=None, help="Optional model for read-only meta-optimization rounds.")
    p_compile.add_argument("--rounds", type=int, default=2, help="Maximum evolution rounds (default: 2).")
    p_compile.add_argument("--repeats", type=int, default=1, help="Repeats per task (default: 1).")
    p_compile.add_argument("--parallel", type=_parse_parallel, default=1, help="Bounded parallelism in [1, 8] (default: 1).")
    p_compile.add_argument("--min-efficiency-gain", type=float, default=0.15, help="Minimum token/duration reduction ratio for Pareto promotion (default: 0.15).")
    p_compile.add_argument("--max-chars", type=int, default=MAX_PROMPT_CHARS, help=f"Maximum Markdown character bloat cap (default: {MAX_PROMPT_CHARS}).")
    p_compile.add_argument("--timeout", type=int, default=None, help="Optional per-task timeout override in seconds.")
    p_compile.add_argument("--meta-timeout", type=int, default=240, help="Meta-optimization timeout in seconds (default: 240).")
    p_compile.add_argument("--no-prune", action="store_true", default=False, help="Skip automatic post-evolution causal prune.")
    p_compile.add_argument("--max-restore", type=int, default=2, help="Max greedy restore iterations during post-evolution prune (default: 2).")
    p_compile.add_argument("--out", default=None, help="Output directory for compiled Markdown, diff, and reports.")
    p_compile.set_defaults(func=_cmd_compile)

    # pack
    p_pack = sub.add_parser("pack", help="List, inspect, or export built-in turn-budget Markdown packs.")
    grp = p_pack.add_mutually_exclusive_group(required=True)
    grp.add_argument("--list", action="store_true", default=False, help="List built-in packs.")
    grp.add_argument("--show", default=None, metavar="NAME", help="Print a pack's Markdown to stdout.")
    grp.add_argument("--export", default=None, metavar="NAME", help="Export a pack to --out <path>.")
    p_pack.add_argument("--out", default=None, help="Destination file path for --export.")
    p_pack.add_argument("--force", action="store_true", default=False, help="Allow overwriting an existing file with --export.")
    p_pack.add_argument("--json", action="store_true", default=False, help="Emit JSON output (with --list).")
    p_pack.set_defaults(func=_cmd_pack)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ValueError, FileNotFoundError, FileExistsError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
