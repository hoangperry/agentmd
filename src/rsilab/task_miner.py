"""Automated real-git regression task miner (`agentmd mine`) with dual-invariant verification."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from rsilab import __version__
from rsilab.linter import discover_instruction_files
from rsilab.repo_tasks import (
    DEFAULT_PEER_FILES,
    SCHEMA_VERSION,
    RepoManifest,
    RepoTask,
    _git_has_ref,
    _infer_family,
    _slugify_id,
    detect_target_file,
    detect_test_runner,
    materialize_repo_workspace,
    run_verify_cmd,
    validate_relative_path,
)

MINE_SCHEMA_VERSION = "1.0"
MAX_FAILURE_SNIPPET_CHARS = 1200

_BUGFIX_SUBJECT_RE = re.compile(
    r"\b("
    r"fix|fixes|fixed|bug|bugfix|regress|regression|patch|error|crash|edge|"
    r"handle|prevent|guard|resolve|correct|hotfix|sanitize|escape|harden|"
    r"security|block|detect"
    r")\b",
    re.IGNORECASE,
)

_LOCKFILES: frozenset[str] = frozenset(
    {
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "bun.lockb",
        "bun.lock",
        "poetry.lock",
        "Cargo.lock",
        "uv.lock",
        "Gemfile.lock",
        "go.sum",
        "composer.lock",
        "Pipfile.lock",
    }
)
_INSTRUCTION_FILES: frozenset[str] = frozenset(
    {
        "AGENTS.md",
        "CLAUDE.md",
        "GEMINI.md",
        ".cursorrules",
        "copilot-instructions.md",
    }
)
_IGNORED_PREFIXES: tuple[str, ...] = (
    "docs/",
    "doc/",
    "briefings/",
    "paper/",
    "data/",
    "dist/",
    "build/",
    ".github/",
    ".cursor/",
    ".agentmd/",
    "runs/",
    "tests/reference_solutions/",
    "tasks/",
)
_BINARY_OR_DOC_EXTS: frozenset[str] = frozenset(
    {
        ".md", ".markdown", ".rst", ".txt", ".mdc", ".tex", ".bib",
        ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp", ".bmp",
        ".pdf", ".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z",
        ".woff", ".woff2", ".ttf", ".otf", ".eot",
        ".mp3", ".mp4", ".wav", ".mov", ".avi",
        ".db", ".sqlite", ".sqlite3", ".pyc", ".pyo", ".so", ".dylib", ".dll", ".exe",
    }
)
_SOURCE_CODE_EXTS: frozenset[str] = frozenset(
    {
        ".py", ".pyi",
        ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts",
        ".go", ".rs", ".java", ".kt", ".kts", ".scala",
        ".rb", ".php", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".swift",
        ".sh", ".bash", ".zsh", ".sql", ".css", ".scss", ".html", ".vue", ".svelte",
    }
)
_JS_TEST_RE = re.compile(r"\.(?:test|spec)\.(?:[cm]?[jt]sx?)$", re.IGNORECASE)
_PY_TEST_RE = re.compile(r"^(?:test_.*\.py|.*_test\.py)$", re.IGNORECASE)


def _is_git_repo(repo_path: Path) -> bool:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return proc.returncode == 0 and proc.stdout.strip().lower() == "true"
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _is_runnable_test_path(rel_posix: str) -> bool:
    parts = PurePosixPath(rel_posix).parts
    if not parts:
        return False
    fname = parts[-1]
    if _PY_TEST_RE.match(fname):
        return True
    if _JS_TEST_RE.search(fname):
        return True
    if fname.endswith("_test.go"):
        return True
    if fname.endswith(".rs") and len(parts) >= 2 and parts[0] == "tests":
        return True
    return False


def _classify_commit_path(rel_posix: str) -> str:
    """Classify a repo-relative path into 'test_runnable', 'test_support', 'source', or 'ignore'."""
    norm = rel_posix.strip().lstrip("./")
    if not norm:
        return "ignore"
    for pref in _IGNORED_PREFIXES:
        if norm.startswith(pref):
            return "ignore"

    pure = PurePosixPath(norm)
    fname = pure.name
    suffix = pure.suffix.lower()
    parts = pure.parts

    if fname in _LOCKFILES or fname in _INSTRUCTION_FILES or fname in {"LICENSE", "CHANGELOG", ".gitignore"}:
        return "ignore"

    # Runnable test modules take priority before general test dir checks.
    if _is_runnable_test_path(norm):
        return "test_runnable"

    # Non-code docs/binary assets outside tests are ignored.
    in_test_dir = any(p in {"tests", "test", "__tests__"} for p in parts[:-1])
    if in_test_dir:
        # Support files inside tests/ (e.g., fixtures, helpers, conftest.py) ride along in the test patch.
        if suffix in {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".db", ".sqlite", ".pyc"}:
            return "ignore"
        return "test_support"

    if suffix in _BINARY_OR_DOC_EXTS:
        return "ignore"
    if suffix in _SOURCE_CODE_EXTS:
        return "source"
    return "ignore"


def _list_recent_commits(repo_path: Path, scan_commits: int) -> list[dict[str, str]]:
    """Read-only git log listing recent non-merge first-parent commits."""
    proc = subprocess.run(
        [
            "git",
            "log",
            "--no-merges",
            "--first-parent",
            f"-n{int(scan_commits)}",
            "--format=%H%x1f%h%x1f%s%x1e",
        ],
        cwd=str(repo_path),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return []
    commits: list[dict[str, str]] = []
    for rec in proc.stdout.split("\x1e"):
        if not rec.strip():
            continue
        fields = rec.split("\x1f")
        if len(fields) < 3:
            continue
        commits.append(
            {
                "sha": fields[0].strip(),
                "short_sha": fields[1].strip(),
                "subject": fields[2].strip(),
            }
        )
    return commits


def _inspect_commit_changes(repo_path: Path, sha: str) -> dict[str, Any]:
    """Inspect changed files, diff line counts, and file statuses between <sha>~1 and <sha>."""
    parent_ref = f"{sha}~1"
    if not _git_has_ref(repo_path, parent_ref):
        return {"has_parent": False}

    # --no-renames keeps path attribution straightforward for git diff -- <test_files>
    numstat_proc = subprocess.run(
        ["git", "diff", "--no-renames", "--numstat", parent_ref, sha],
        cwd=str(repo_path),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    status_proc = subprocess.run(
        ["git", "diff", "--no-renames", "--name-status", parent_ref, sha],
        cwd=str(repo_path),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if numstat_proc.returncode != 0 or status_proc.returncode != 0:
        return {"has_parent": False}

    statuses: dict[str, str] = {}
    for ln in status_proc.stdout.splitlines():
        parts = ln.split("\t", 1)
        if len(parts) == 2:
            statuses[parts[1].strip()] = parts[0].strip()

    source_files: list[str] = []
    test_patch_files: list[str] = []
    runnable_test_files: list[str] = []
    deleted_test_files: list[str] = []
    diff_lines = 0

    for ln in numstat_proc.stdout.splitlines():
        parts = ln.split("\t")
        if len(parts) < 3:
            continue
        add_s, del_s, raw_path = parts[0].strip(), parts[1].strip(), parts[2].strip()
        is_binary = add_s == "-" or del_s == "-"
        kind = _classify_commit_path(raw_path)
        if kind == "ignore" or (is_binary and kind == "source"):
            continue
        line_delta = 0 if is_binary else (int(add_s) + int(del_s))
        st = statuses.get(raw_path, "M")

        if kind == "source":
            source_files.append(raw_path)
            diff_lines += line_delta
        elif kind == "test_runnable":
            test_patch_files.append(raw_path)
            diff_lines += line_delta
            if st.startswith("D"):
                deleted_test_files.append(raw_path)
            else:
                runnable_test_files.append(raw_path)
        elif kind == "test_support":
            test_patch_files.append(raw_path)
            diff_lines += line_delta

    return {
        "has_parent": True,
        "parent_ref": parent_ref,
        "source_files": sorted(set(source_files)),
        "test_patch_files": sorted(set(test_patch_files)),
        "runnable_test_files": sorted(set(runnable_test_files)),
        "deleted_test_files": sorted(set(deleted_test_files)),
        "diff_lines": diff_lines,
    }


def _detect_task_env(repo_path: Path, source_files: list[str], runnable_test_files: list[str]) -> dict[str, str] | None:
    """Detect optional safe env overrides (e.g., PYTHONPATH=src for src-layout Python repos)."""
    has_py_tests = any(p.endswith(".py") for p in runnable_test_files)
    if has_py_tests and ((repo_path / "src").is_dir() or any(p.startswith("src/") for p in source_files)):
        return {"PYTHONPATH": "src"}
    return None


def _build_verify_cmd(
    repo_path: Path,
    runnable_test_files: list[str],
    verify_cmd_template: str | None = None,
) -> list[str]:
    """Construct a safe shell=False verify_cmd list targeting the commit's runnable test files."""
    if verify_cmd_template is not None:
        raw_tokens = shlex.split(verify_cmd_template)
        if not raw_tokens:
            raise ValueError("--verify-cmd template must not be empty")
        expanded: list[str] = []
        for tok in raw_tokens:
            if tok == "{test_files}":
                expanded.extend(runnable_test_files)
            elif "{test_files}" in tok:
                # Replace placeholder inside a single token safely without shell expansion.
                expanded.append(tok.replace("{test_files}", runnable_test_files[0]))
            else:
                expanded.append(tok)
        if not expanded:
            raise ValueError("--verify-cmd expanded to an empty command")
        return expanded

    py_tests = [p for p in runnable_test_files if p.endswith(".py")]
    if py_tests:
        pyproject = repo_path / "pyproject.toml"
        has_pytest_cfg = (
            (repo_path / "pytest.ini").is_file()
            or (repo_path / "conftest.py").is_file()
            or (pyproject.is_file() and "pytest" in pyproject.read_text(encoding="utf-8", errors="ignore"))
        )
        if has_pytest_cfg and shutil.which("pytest"):
            return ["pytest", "-q", *py_tests]
        return ["python3", "-m", "unittest", *py_tests]

    js_tests = [p for p in runnable_test_files if _JS_TEST_RE.search(p)]
    if js_tests:
        runner_name, _default_cmd = detect_test_runner(repo_path)
        if runner_name == "vitest":
            return ["npx", "vitest", "run", *js_tests]
        return ["npm", "test", "--", *js_tests]

    go_tests = [p for p in runnable_test_files if p.endswith("_test.go")]
    if go_tests:
        pkgs = sorted(
            {
                f"./{PurePosixPath(p).parent.as_posix()}" if PurePosixPath(p).parent != PurePosixPath(".") else "."
                for p in go_tests
            }
        )
        return ["go", "test", *pkgs]

    rs_tests = [p for p in runnable_test_files if p.endswith(".rs")]
    if rs_tests:
        if len(rs_tests) == 1:
            return ["cargo", "test", "--test", PurePosixPath(rs_tests[0]).stem]
        return ["cargo", "test"]

    _runner, default_cmd = detect_test_runner(repo_path)
    return list(default_cmd)


def _sanitize_failure_snippet(raw_output: str, workspace_dir: Path, repo_path: Path) -> str:
    """Scrub temporary workspace and host home paths from failing test output and clamp length."""
    cleaned = raw_output or ""
    for prefix in (
        str(workspace_dir.resolve()),
        str(workspace_dir),
        str(repo_path.resolve()),
        str(repo_path),
    ):
        if prefix:
            cleaned = cleaned.replace(prefix, "<workspace>")
    # Scrub any remaining host home or temp directory paths for clean, portable prompts.
    cleaned = re.sub(r"/(?:[Uu]sers|home)/[^/\s]+", "<home>", cleaned)
    cleaned = re.sub(r"(?:/private)?/tmp/[^\s:\"']+", "<tmp>", cleaned)
    cleaned = cleaned.strip()
    if len(cleaned) > MAX_FAILURE_SNIPPET_CHARS:
        cleaned = "...(truncated)...\n" + cleaned[-(MAX_FAILURE_SNIPPET_CHARS - 18) :]
    return cleaned


def _build_non_spoiler_prompt(
    *,
    subject: str,
    source_files: list[str],
    verify_cmd: list[str],
    env: dict[str, str] | None,
    failure_snippet: str | None,
    include_file_hints: bool,
) -> str:
    """Build a clean, non-spoiler regression task prompt (never leaking the source diff)."""
    parts = [
        f"Fix the issue described by: {subject}",
        "",
        "Requirements:",
        "- Keep changes minimal, surgical, and consistent with existing repository conventions.",
        "- Do not weaken or delete the regression tests; fix the underlying implementation so verification passes cleanly.",
    ]
    if include_file_hints and source_files:
        hint_list = ", ".join(f"`{p}`" for p in source_files)
        parts.append(f"- Likely relevant source area: {hint_list}")

    cmd_str = " ".join(verify_cmd)
    if env:
        env_prefix = " ".join(f"{k}={v}" for k, v in sorted(env.items()))
        parts.append(f"- Verification command: `{env_prefix} {cmd_str}`")
    else:
        parts.append(f"- Verification command: `{cmd_str}`")

    if failure_snippet:
        parts.extend(
            [
                "",
                "Observed failing test output on base commit:",
                "```text",
                failure_snippet,
                "```",
            ]
        )
    return "\n".join(parts)


def _extract_test_patch(repo_path: Path, parent_ref: str, sha: str, test_patch_files: list[str]) -> bytes:
    """Extract a test-only unified diff between <sha>~1 and <sha>."""
    safe_paths = [validate_relative_path(p, label="test_patch_file").as_posix() for p in test_patch_files]
    proc = subprocess.run(
        ["git", "diff", "--binary", parent_ref, sha, "--", *safe_paths],
        cwd=str(repo_path),
        capture_output=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        return b""
    return proc.stdout


def _assign_splits(n_tasks: int, split_ratio: float) -> list[str]:
    """Assign deterministic balanced 'train' / 'heldout' split labels."""
    if n_tasks <= 0:
        return []
    if n_tasks == 1:
        return ["heldout"] if split_ratio <= 0.0 else ["train"]
    if split_ratio <= 0.0:
        return ["heldout"] * n_tasks
    if split_ratio >= 1.0:
        return ["train"] * n_tasks

    n_train = int(round(n_tasks * split_ratio))
    n_train = max(1, min(n_tasks - 1, n_train))
    n_heldout = n_tasks - n_train

    # Interleave deterministically so prioritized bugfix commits spread evenly across train & heldout.
    splits: list[str] = []
    t_rem, h_rem = n_train, n_heldout
    while t_rem > 0 or h_rem > 0:
        if t_rem >= h_rem and t_rem > 0:
            splits.append("train")
            t_rem -= 1
        elif h_rem > 0:
            splits.append("heldout")
            h_rem -= 1
    return splits


def _choose_manifest_target_file(repo_root: Path) -> str:
    """Choose best existing instruction file in repo_root (falling back to AGENTS.md)."""
    for root_cand in ("AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules", ".github/copilot-instructions.md"):
        if (repo_root / root_cand).is_file():
            return root_cand
    try:
        discovered = discover_instruction_files(repo_root)
    except Exception:
        discovered = []
    if discovered:
        return discovered[0].relative_to(repo_root).as_posix()
    return detect_target_file(repo_root)


def _format_manifest_repo_path(repo_root: Path, out_resolved: Path) -> str:
    """Use portable relative path when out_dir is inside repo_root, else resolved repo_root."""
    try:
        out_resolved.relative_to(repo_root)
        rel = os.path.relpath(repo_root, out_resolved)
        return Path(rel).as_posix()
    except ValueError:
        return str(repo_root)


def mine_repo_tasks(
    repo_path: Path,
    out_dir: Path,
    *,
    limit: int = 6,
    scan_commits: int = 50,
    max_source_files: int = 6,
    max_diff_lines: int = 300,
    bugfix_only: bool = False,
    verify: bool = True,
    verify_cmd_template: str | None = None,
    split_ratio: float = 0.5,
    include_file_hints: bool = True,
    timeout_seconds: int = 60,
) -> dict[str, Any]:
    """Mine verified real-git regression tasks into a ready-to-run Schema 1.0 tasks.json manifest."""
    started = time.perf_counter()

    if limit < 1:
        raise ValueError("limit must be >= 1")
    if scan_commits < 1:
        raise ValueError("scan_commits must be >= 1")
    if max_source_files < 1:
        raise ValueError("max_source_files must be >= 1")
    if max_diff_lines < 1:
        raise ValueError("max_diff_lines must be >= 1")
    if not (0.0 <= split_ratio <= 1.0):
        raise ValueError("split_ratio must be in [0.0, 1.0]")
    if timeout_seconds < 1:
        raise ValueError("timeout_seconds must be >= 1")

    repo_root = repo_path.resolve()
    if not repo_root.is_dir():
        raise FileNotFoundError(f"Repository directory does not exist: {repo_root}")
    if not _is_git_repo(repo_root):
        raise ValueError(f"Not a git repository: {repo_root}")

    out_resolved = out_dir.resolve()
    patches_dir = out_resolved / "patches"
    patches_dir.mkdir(parents=True, exist_ok=True)

    commits = _list_recent_commits(repo_root, scan_commits)
    rejections: Counter[str] = Counter()
    candidate_records: list[dict[str, Any]] = []
    prefiltered: list[tuple[int, int, dict[str, Any]]] = []

    for recency_idx, commit in enumerate(commits):
        sha = commit["sha"]
        short_sha = commit["short_sha"]
        subject = commit["subject"]
        is_bugfix = bool(_BUGFIX_SUBJECT_RE.search(subject))

        if bugfix_only and not is_bugfix:
            rejections["not_bugfix"] += 1
            continue

        info = _inspect_commit_changes(repo_root, sha)
        if not info.get("has_parent"):
            rejections["no_parent"] += 1
            candidate_records.append(
                {"sha": short_sha, "subject": subject, "status": "rejected", "reason": "no_parent"}
            )
            continue

        src_files = info["source_files"]
        runnable_tests = info["runnable_test_files"]
        deleted_tests = info["deleted_test_files"]
        diff_lines = int(info["diff_lines"])

        if not src_files:
            rejections["no_source_changes"] += 1
            continue
        if not runnable_tests:
            if deleted_tests:
                rejections["missing_test_file"] += 1
                candidate_records.append(
                    {"sha": short_sha, "subject": subject, "status": "rejected", "reason": "missing_test_file"}
                )
            else:
                rejections["no_test_changes"] += 1
            continue
        if len(src_files) > max_source_files:
            rejections["too_many_source_files"] += 1
            continue
        if diff_lines > max_diff_lines:
            rejections["diff_too_large"] += 1
            continue

        prefiltered.append(
            (
                0 if is_bugfix else 1,
                recency_idx,
                {
                    "sha": sha,
                    "short_sha": short_sha,
                    "subject": subject,
                    "is_bugfix": is_bugfix,
                    "parent_ref": info["parent_ref"],
                    "source_files": src_files,
                    "test_patch_files": info["test_patch_files"],
                    "runnable_test_files": runnable_tests,
                    "diff_lines": diff_lines,
                },
            )
        )

    # Evaluate bugfix-like candidates first while preserving recency within each tier.
    prefiltered.sort(key=lambda item: (item[0], item[1]))

    target_file = _choose_manifest_target_file(repo_root)
    peer_files = [p for p in DEFAULT_PEER_FILES if p != target_file]

    accepted_entries: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    candidates_evaluated = 0

    for _prio, _ridx, cand in prefiltered:
        if len(accepted_entries) >= limit:
            break
        candidates_evaluated += 1

        sha = cand["sha"]
        short_sha = cand["short_sha"]
        subject = cand["subject"]
        parent_ref = cand["parent_ref"]
        src_files = cand["source_files"]
        test_patch_files = cand["test_patch_files"]
        runnable_tests = cand["runnable_test_files"]

        try:
            patch_bytes = _extract_test_patch(repo_root, parent_ref, sha, test_patch_files)
        except ValueError:
            rejections["empty_test_patch"] += 1
            candidate_records.append(
                {"sha": short_sha, "subject": subject, "status": "rejected", "reason": "empty_test_patch"}
            )
            continue

        if not patch_bytes.strip():
            rejections["empty_test_patch"] += 1
            candidate_records.append(
                {"sha": short_sha, "subject": subject, "status": "rejected", "reason": "empty_test_patch"}
            )
            continue

        verify_cmd = _build_verify_cmd(
            repo_root,
            runnable_tests,
            verify_cmd_template=verify_cmd_template,
        )
        task_env = _detect_task_env(repo_root, src_files, runnable_tests)

        idx_num = len(accepted_entries) + 1
        base_id = _slugify_id(subject, f"m{idx_num:02d}_{short_sha}")
        tid = base_id
        suffix = 2
        while tid in used_ids:
            tid = f"{base_id}_{suffix}"
            suffix += 1

        patch_rel = f"patches/{tid}.test.patch"
        patch_abs = patches_dir / f"{tid}.test.patch"
        patch_abs.write_bytes(patch_bytes)

        failure_snippet: str | None = None
        parent_exit_code: int | None = None
        head_exit_code: int | None = None

        if verify:
            temp_manifest = RepoManifest(
                schema_version=SCHEMA_VERSION,
                manifest_path=out_resolved / "tasks.json",
                repo_path=repo_root,
                base_ref="HEAD",
                target_file=target_file,
                peer_files_to_strip=peer_files,
                setup_cmd=None,
                tasks=[],
                env=None,
            )

            # Invariant 1: <sha>~1 + test.patch MUST FAIL (non-zero, non-timeout)
            with tempfile.TemporaryDirectory(prefix=f"agentmd_mine_parent_{short_sha}_") as tmp_parent:
                ws_parent = Path(tmp_parent) / "repo"
                parent_task = RepoTask(
                    id=tid,
                    title=subject,
                    family=_infer_family(subject),
                    prompt="verification probe",
                    verify_cmd=verify_cmd,
                    timeout_seconds=timeout_seconds,
                    split="train",
                    base_ref=parent_ref,
                    patch_file=patch_rel,
                    setup_cmd=None,
                    env=task_env,
                )
                try:
                    materialize_repo_workspace(
                        manifest=temp_manifest,
                        task=parent_task,
                        dest_dir=ws_parent,
                        candidate_markdown=None,
                        run_setup=False,
                    )
                except Exception:
                    patch_abs.unlink(missing_ok=True)
                    rejections["patch_apply_failed"] += 1
                    candidate_records.append(
                        {"sha": short_sha, "subject": subject, "status": "rejected", "reason": "patch_apply_failed"}
                    )
                    continue

                res_parent = run_verify_cmd(
                    verify_cmd,
                    ws_parent,
                    timeout_sec=timeout_seconds,
                    env=task_env,
                    max_detail_chars=MAX_FAILURE_SNIPPET_CHARS,
                )
                parent_exit_code = int(res_parent["exit_code"])
                if parent_exit_code == 124:
                    patch_abs.unlink(missing_ok=True)
                    rejections["timeout"] += 1
                    candidate_records.append(
                        {"sha": short_sha, "subject": subject, "status": "rejected", "reason": "timeout"}
                    )
                    continue
                if res_parent["passed"]:
                    patch_abs.unlink(missing_ok=True)
                    rejections["parent_passed"] += 1
                    candidate_records.append(
                        {"sha": short_sha, "subject": subject, "status": "rejected", "reason": "parent_passed"}
                    )
                    continue
                failure_snippet = _sanitize_failure_snippet(
                    str(res_parent.get("details") or ""),
                    ws_parent,
                    repo_root,
                )

            # Invariant 2: <sha> MUST PASS (exit 0)
            with tempfile.TemporaryDirectory(prefix=f"agentmd_mine_head_{short_sha}_") as tmp_head:
                ws_head = Path(tmp_head) / "repo"
                head_task = RepoTask(
                    id=tid,
                    title=subject,
                    family=_infer_family(subject),
                    prompt="verification probe",
                    verify_cmd=verify_cmd,
                    timeout_seconds=timeout_seconds,
                    split="train",
                    base_ref=sha,
                    patch_file=None,
                    setup_cmd=None,
                    env=task_env,
                )
                try:
                    materialize_repo_workspace(
                        manifest=temp_manifest,
                        task=head_task,
                        dest_dir=ws_head,
                        candidate_markdown=None,
                        run_setup=False,
                    )
                except Exception:
                    patch_abs.unlink(missing_ok=True)
                    rejections["head_failed"] += 1
                    candidate_records.append(
                        {"sha": short_sha, "subject": subject, "status": "rejected", "reason": "head_failed"}
                    )
                    continue

                res_head = run_verify_cmd(
                    verify_cmd,
                    ws_head,
                    timeout_sec=timeout_seconds,
                    env=task_env,
                    max_detail_chars=400,
                )
                head_exit_code = int(res_head["exit_code"])
                if head_exit_code == 124:
                    patch_abs.unlink(missing_ok=True)
                    rejections["timeout"] += 1
                    candidate_records.append(
                        {"sha": short_sha, "subject": subject, "status": "rejected", "reason": "timeout"}
                    )
                    continue
                if not res_head["passed"]:
                    patch_abs.unlink(missing_ok=True)
                    rejections["head_failed"] += 1
                    candidate_records.append(
                        {"sha": short_sha, "subject": subject, "status": "rejected", "reason": "head_failed"}
                    )
                    continue

        used_ids.add(tid)
        prompt = _build_non_spoiler_prompt(
            subject=subject,
            source_files=src_files,
            verify_cmd=verify_cmd,
            env=task_env,
            failure_snippet=failure_snippet,
            include_file_hints=include_file_hints,
        )
        task_payload: dict[str, Any] = {
            "id": tid,
            "title": subject or f"Commit {short_sha}",
            "family": "bugfix" if cand["is_bugfix"] else _infer_family(subject),
            "split": "train",  # assigned deterministically below
            "base_ref": parent_ref,
            "patch_file": patch_rel,
            "prompt": prompt,
            "verify_cmd": verify_cmd,
            "timeout_seconds": timeout_seconds,
        }
        if task_env:
            task_payload["env"] = dict(task_env)

        accepted_entries.append(
            {
                "task": task_payload,
                "meta": {
                    "task_id": tid,
                    "sha": sha,
                    "short_sha": short_sha,
                    "base_ref": parent_ref,
                    "subject": subject,
                    "is_bugfix": cand["is_bugfix"],
                    "source_files": src_files,
                    "test_files": runnable_tests,
                    "patch_file": patch_rel,
                    "diff_lines": cand["diff_lines"],
                    "verified": verify,
                    "parent_exit_code": parent_exit_code,
                    "head_exit_code": head_exit_code,
                    "verify_cmd": verify_cmd,
                    "env": task_env,
                },
            }
        )
        candidate_records.append(
            {
                "sha": short_sha,
                "subject": subject,
                "status": "accepted",
                "task_id": tid,
                "verified": verify,
            }
        )

    splits = _assign_splits(len(accepted_entries), split_ratio)
    manifest_tasks: list[dict[str, Any]] = []
    accepted_meta: list[dict[str, Any]] = []
    for entry, split_label in zip(accepted_entries, splits):
        entry["task"]["split"] = split_label
        entry["meta"]["split"] = split_label
        manifest_tasks.append(entry["task"])
        accepted_meta.append(entry["meta"])

    manifest_path = out_resolved / "tasks.json"
    manifest_payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "repo_path": _format_manifest_repo_path(repo_root, out_resolved),
        "base_ref": "HEAD",
        "target_file": target_file,
        "peer_files_to_strip": peer_files,
        "tasks": manifest_tasks,
    }
    manifest_path.write_text(json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8")

    elapsed_sec = round(time.perf_counter() - started, 2)
    train_n = sum(1 for t in manifest_tasks if t["split"] == "train")
    heldout_n = sum(1 for t in manifest_tasks if t["split"] == "heldout")

    report: dict[str, Any] = {
        "schema_version": MINE_SCHEMA_VERSION,
        "tool": "agentmd",
        "version": __version__,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "repo_name": repo_root.name,
        "target_file": target_file,
        "out_dir": str(out_resolved),
        "manifest_path": str(manifest_path),
        "verified": verify,
        "elapsed_seconds": elapsed_sec,
        "config": {
            "limit": limit,
            "scan_commits": scan_commits,
            "max_source_files": max_source_files,
            "max_diff_lines": max_diff_lines,
            "bugfix_only": bugfix_only,
            "verify": verify,
            "split_ratio": split_ratio,
            "include_file_hints": include_file_hints,
            "timeout_seconds": timeout_seconds,
        },
        "summary": {
            "commits_scanned": len(commits),
            "prefiltered_candidates": len(prefiltered),
            "candidates_evaluated": candidates_evaluated,
            "tasks_accepted": len(manifest_tasks),
            "train_tasks": train_n,
            "heldout_tasks": heldout_n,
            "rejections": dict(sorted(rejections.items())),
        },
        "tasks": accepted_meta,
        "candidates": candidate_records,
    }

    report_json_path = out_resolved / "mine_report.json"
    report_md_path = out_resolved / "mine_report.md"
    report_json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    report_md_path.write_text(render_mine_markdown(report), encoding="utf-8")
    return report


def render_mine_markdown(report: dict[str, Any]) -> str:
    """Render concise Markdown report for `agentmd mine`."""
    s = report["summary"]
    mode = "dual-invariant verified" if report["verified"] else "unverified (--no-verify)"
    lines = [
        f"# `agentmd mine` Report — {report['repo_name']}",
        "",
        f"> Mined **{s['tasks_accepted']}** task(s) ({s['train_tasks']} train / {s['heldout_tasks']} heldout, {mode}) "
        f"from **{s['commits_scanned']}** scanned commits in **{report['elapsed_seconds']:.2f}s**.",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Commits scanned | {s['commits_scanned']} |",
        f"| Candidates evaluated | {s['candidates_evaluated']} |",
        f"| Tasks accepted | {s['tasks_accepted']} ({s['train_tasks']} train / {s['heldout_tasks']} heldout) |",
        f"| Target instruction file | `{report['target_file']}` |",
        f"| Dual-invariant verified | `{report['verified']}` |",
        "",
    ]

    if report["tasks"]:
        lines.extend(
            [
                "## Mined Tasks",
                "",
                "| Task ID | Split | Commit | Source Files | Verify Command |",
                "| --- | :---: | :---: | --- | --- |",
            ]
        )
        for t in report["tasks"]:
            srcs = ", ".join(f"`{p}`" for p in t["source_files"][:3])
            if len(t["source_files"]) > 3:
                srcs += f" (+{len(t['source_files']) - 3})"
            vcmd = " ".join(t["verify_cmd"])
            lines.append(f"| `{t['task_id']}` | `{t['split']}` | `{t['short_sha']}` | {srcs} | `{vcmd}` |")
        lines.append("")

    if s["rejections"]:
        lines.extend(
            [
                "## Rejection Breakdown",
                "",
                "| Reason | Count |",
                "| --- | ---: |",
            ]
        )
        for reason, count in s["rejections"].items():
            lines.append(f"| `{reason}` | {count} |")
        lines.append("")

    return "\n".join(lines)


def format_mine_terminal(report: dict[str, Any]) -> str:
    """Render crisp executive terminal summary for `agentmd mine`."""
    s = report["summary"]
    mode = "verified" if report["verified"] else "unverified"
    lines = [
        f"agentmd mine | {report['repo_name']} | {mode} | {report['elapsed_seconds']:.2f}s",
        f"Result: {s['tasks_accepted']} task(s) accepted ({s['train_tasks']} train / {s['heldout_tasks']} heldout) "
        f"from {s['commits_scanned']} commits scanned ({s['candidates_evaluated']} evaluated).",
    ]

    if s["rejections"]:
        rej_str = ", ".join(f"{k}={v}" for k, v in s["rejections"].items())
        lines.append(f"  Rejections: {rej_str}")

    if report["tasks"]:
        lines.append("")
        lines.append(f"  {'Task ID':<34} {'Split':<8} {'Commit':<9} {'Subject'}")
        lines.append("  " + "-" * 78)
        for t in report["tasks"]:
            subj = str(t["subject"])
            if len(subj) > 42:
                subj = subj[:39] + "..."
            lines.append(
                f"  {t['task_id'][:34]:<34} {t['split']:<8} {t['short_sha']:<9} {subj}"
            )
    else:
        lines.append("  No qualifying commits passed filters/verification. Try increasing --scan-commits or --max-diff-lines.")

    lines.append("")
    lines.append(f"Manifest: {report['manifest_path']}  |  Report: {Path(report['out_dir']) / 'mine_report.md'}")
    if report["tasks"]:
        lines.append(
            f"Next: agentmd audit --tasks {report['manifest_path']} --driver mock --compare-turn-budget"
        )
    return "\n".join(lines)
