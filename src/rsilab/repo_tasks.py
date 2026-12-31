"""Real-repo BYO-task manifest loader, isolated workspace materializer, and external verifier."""

from __future__ import annotations

import concurrent.futures
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from rsilab.drivers import Driver
from rsilab.evolver import validate_parallel
from rsilab.models import AttemptResult, HarnessSnapshot

SCHEMA_VERSION = "1.0"
DEFAULT_PEER_FILES: tuple[str, ...] = ("AGENTS.md", "CLAUDE.md", ".cursorrules")
DEFAULT_SEED_MARKDOWN = (
    "# Project Instructions\n"
    "Follow existing repository conventions and verify changes with the project test suite before finishing.\n"
)

_COPY_EXCLUDE_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        "runs",
    }
)
_COPY_EXCLUDE_REL_PREFIXES: tuple[str, ...] = (".agentmd/runs",)


_DISALLOWED_ENV_KEYS: frozenset[str] = frozenset(
    {
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "DYLD_INSERT_LIBRARIES",
        "DYLD_LIBRARY_PATH",
        "DYLD_FRAMEWORK_PATH",
        "BASH_ENV",
        "ENV",
        "ZDOTDIR",
        "PROMPT_COMMAND",
        "IFS",
        "PYTHONSTARTUP",
        "PYTHONHOME",
        "NODE_OPTIONS",
        "PERL5OPT",
        "RUBYOPT",
        "GIT_SSH_COMMAND",
        "GIT_EXEC_PATH",
    }
)
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True)
class RepoTask:
    """Single BYO verification task targeting a real repository."""

    id: str
    title: str
    family: str
    prompt: str
    verify_cmd: list[str]
    timeout_seconds: int = 180
    split: str = "train"
    base_ref: str | None = None
    patch_file: str | None = None
    setup_cmd: list[str] | None = None
    env: dict[str, str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


RepoTaskSpec = RepoTask


@dataclass(frozen=True)
class RepoManifest:
    """Validated Schema 1.0 repository task manifest."""

    schema_version: str
    manifest_path: Path
    repo_path: Path
    base_ref: str
    target_file: str
    peer_files_to_strip: list[str]
    setup_cmd: list[str] | None
    tasks: list[RepoTask]
    env: dict[str, str] | None = None

    def tasks_for_split(self, split: str = "all") -> list[RepoTask]:
        if split == "all":
            return list(self.tasks)
        if split not in {"train", "heldout"}:
            raise ValueError(f"Invalid split '{split}'; expected 'train', 'heldout', or 'all'")
        return [t for t in self.tasks if t.split == split]


def validate_relative_path(raw: str, *, label: str = "path") -> PurePosixPath:
    """Strictly validate a safe relative POSIX path (no '..', no absolute path, no backslash/NUL)."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"Invalid {label}: must be a non-empty relative path string")
    if "\x00" in raw:
        raise ValueError(f"Invalid {label}: NUL byte disallowed")
    if "\\" in raw:
        raise ValueError(f"Invalid {label}: backslashes are disallowed ({raw!r})")
    if raw.startswith("/") or raw.startswith("~"):
        raise ValueError(f"Invalid {label}: absolute or home path disallowed ({raw!r})")
    # Reject Windows drive letters like C:...
    if len(raw) >= 2 and raw[1] == ":" and raw[0].isalpha():
        raise ValueError(f"Invalid {label}: drive-prefixed path disallowed ({raw!r})")

    pure = PurePosixPath(raw)
    if pure.is_absolute():
        raise ValueError(f"Invalid {label}: absolute path disallowed ({raw!r})")
    parts = pure.parts
    if not parts or parts == (".",):
        raise ValueError(f"Invalid {label}: path cannot be empty or '.' ({raw!r})")
    for part in parts:
        if part == "..":
            raise ValueError(f"Invalid {label}: path traversal '..' disallowed ({raw!r})")
    return pure


def _assert_within_root(base_root: Path, candidate: Path, *, label: str) -> Path:
    """Verify candidate path (following symlinks) remains strictly within base_root."""
    root_resolved = base_root.resolve()
    cand_resolved = candidate.resolve()
    try:
        cand_resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(
            f"Path escape violation for {label}: resolves outside root boundary"
        ) from exc
    return cand_resolved


def _validate_symlink_within_root(root: Path, link_path: Path, label: str) -> None:
    """Detect symlink cycles via strict=True probe and verify containment within root."""
    try:
        link_path.resolve(strict=True)
    except FileNotFoundError:
        # Allow valid dangling intra-root symlinks whose containment is verified below.
        pass
    except (RuntimeError, OSError) as exc:
        raise ValueError(
            f"Unresolvable or cyclic symlink for {label}: {exc}"
        ) from exc
    _assert_within_root(root, link_path, label=label)


def _validate_cmd_list(cmd: Any, *, label: str, required: bool = False) -> list[str] | None:
    if cmd is None:
        if required:
            raise ValueError(f"{label} is required and must be a non-empty list of strings")
        return None
    if isinstance(cmd, str):
        raise ValueError(
            f"{label} must be a list of strings (shell=False), never a raw shell string: {cmd!r}"
        )
    if not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) and x for x in cmd):
        raise ValueError(f"{label} must be a non-empty list of non-empty strings")
    return list(cmd)


def _validate_env_dict(raw_env: Any, *, label: str) -> dict[str, str] | None:
    """Validate optional manifest/task env mapping with strict string & loader-override checks."""
    if raw_env is None:
        return None
    if not isinstance(raw_env, dict):
        raise ValueError(f"{label} must be an object mapping environment variable names to string values")
    cleaned: dict[str, str] = {}
    for k, v in raw_env.items():
        if not isinstance(k, str) or not _ENV_NAME_RE.fullmatch(k):
            raise ValueError(f"{label} has invalid env var name: {k!r}")
        if k.upper() in _DISALLOWED_ENV_KEYS:
            raise ValueError(f"{label} disallows security-sensitive env override: {k!r}")
        if not isinstance(v, str) or "\x00" in v:
            raise ValueError(f"{label}[{k!r}] must be a string without NUL bytes")
        cleaned[k] = v
    return cleaned


def _merge_task_env(
    manifest_env: dict[str, str] | None,
    task_env: dict[str, str] | None,
) -> dict[str, str] | None:
    if not manifest_env and not task_env:
        return None
    merged: dict[str, str] = {}
    if manifest_env:
        merged.update(manifest_env)
    if task_env:
        merged.update(task_env)
    return merged


def _build_subprocess_env(env_overrides: dict[str, str] | None) -> dict[str, str] | None:
    if not env_overrides:
        return None
    full_env = os.environ.copy()
    full_env.update(env_overrides)
    return full_env


def load_repo_manifest(tasks_path: Path) -> RepoManifest:
    """Load and strictly validate a Schema 1.0 `.agentmd/tasks.json` manifest."""
    mpath = tasks_path.resolve()
    if not mpath.is_file():
        raise FileNotFoundError(f"Tasks manifest not found: {mpath}")
    try:
        raw = json.loads(mpath.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {mpath}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ValueError("Manifest root must be a JSON object")

    schema_version = str(raw.get("schema_version") or "")
    if schema_version != SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported schema_version '{schema_version}'; expected '{SCHEMA_VERSION}'"
        )

    raw_repo = raw.get("repo_path")
    if not isinstance(raw_repo, str) or not raw_repo.strip():
        raise ValueError("Manifest requires non-empty 'repo_path'")
    repo_candidate = Path(raw_repo)
    if not repo_candidate.is_absolute():
        repo_path = (mpath.parent / repo_candidate).resolve()
    else:
        repo_path = repo_candidate.resolve()
    if not repo_path.is_dir():
        raise FileNotFoundError(f"Target repo_path does not exist or is not a directory: {repo_path}")

    base_ref = str(raw.get("base_ref") or "HEAD").strip()
    if not base_ref or base_ref.startswith("-"):
        raise ValueError(f"Invalid base_ref: {base_ref!r}")

    raw_target = str(raw.get("target_file") or "AGENTS.md")
    target_rel = validate_relative_path(raw_target, label="target_file").as_posix()

    raw_peers = raw.get("peer_files_to_strip")
    if raw_peers is None:
        peers = [p for p in DEFAULT_PEER_FILES if p != target_rel]
    else:
        if not isinstance(raw_peers, list) or not all(isinstance(p, str) for p in raw_peers):
            raise ValueError("'peer_files_to_strip' must be a list of relative path strings")
        peers = [
            validate_relative_path(p, label="peer_files_to_strip").as_posix()
            for p in raw_peers
        ]
        peers = [p for p in peers if p != target_rel]

    setup_cmd = _validate_cmd_list(raw.get("setup_cmd"), label="setup_cmd", required=False)
    manifest_env = _validate_env_dict(raw.get("env"), label="env")

    raw_tasks = raw.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise ValueError("Manifest 'tasks' must be a non-empty list")

    tasks: list[RepoTask] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            raise ValueError(f"tasks[{idx}] must be a JSON object")
        tid = str(item.get("id") or "").strip()
        if not tid or not re.fullmatch(r"[A-Za-z0-9._-]+", tid):
            raise ValueError(
                f"tasks[{idx}].id must match [A-Za-z0-9._-]+, got {tid!r}"
            )
        if tid in seen_ids:
            raise ValueError(f"Duplicate task id '{tid}' in manifest")
        seen_ids.add(tid)

        title = str(item.get("title") or tid).strip()
        family = str(item.get("family") or "general").strip()
        prompt = str(item.get("prompt") or "").strip()
        if not prompt:
            raise ValueError(f"Task '{tid}' requires a non-empty 'prompt'")

        verify_cmd = _validate_cmd_list(
            item.get("verify_cmd"),
            label=f"tasks[{tid}].verify_cmd",
            required=True,
        )
        assert verify_cmd is not None

        timeout_raw = item.get("timeout_seconds", 180)
        if isinstance(timeout_raw, bool) or not isinstance(timeout_raw, (int, float)) or timeout_raw <= 0:
            raise ValueError(f"Task '{tid}' timeout_seconds must be a positive number")
        timeout_seconds = int(timeout_raw)

        split = str(item.get("split") or "train").strip()
        if split not in {"train", "heldout"}:
            raise ValueError(f"Task '{tid}' split must be 'train' or 'heldout', got {split!r}")

        t_base_ref = item.get("base_ref")
        if t_base_ref is not None:
            t_base_ref = str(t_base_ref).strip()
            if not t_base_ref or t_base_ref.startswith("-"):
                raise ValueError(f"Task '{tid}' has invalid base_ref: {t_base_ref!r}")

        t_patch_raw = item.get("patch_file")
        t_patch: str | None = None
        if t_patch_raw is not None:
            t_patch = validate_relative_path(
                str(t_patch_raw),
                label=f"tasks[{tid}].patch_file",
            ).as_posix()
            # Ensure patch_file resolves safely inside manifest dir or repo_path (rejecting escapes & symlink cycles).
            cand_manifest = mpath.parent / t_patch
            cand_repo = repo_path / t_patch
            if cand_manifest.exists() or cand_manifest.is_symlink():
                _validate_symlink_within_root(
                    mpath.parent,
                    cand_manifest,
                    label=f"tasks[{tid}].patch_file",
                )
            elif cand_repo.exists() or cand_repo.is_symlink():
                _validate_symlink_within_root(
                    repo_path,
                    cand_repo,
                    label=f"tasks[{tid}].patch_file",
                )
            else:
                for base_root, cand in ((mpath.parent, cand_manifest), (repo_path, cand_repo)):
                    _validate_symlink_within_root(
                        base_root,
                        cand,
                        label=f"tasks[{tid}].patch_file",
                    )

        t_setup = _validate_cmd_list(
            item.get("setup_cmd"),
            label=f"tasks[{tid}].setup_cmd",
            required=False,
        )
        t_env = _validate_env_dict(
            item.get("env"),
            label=f"tasks[{tid}].env",
        )

        tasks.append(
            RepoTask(
                id=tid,
                title=title,
                family=family,
                prompt=prompt,
                verify_cmd=verify_cmd,
                timeout_seconds=timeout_seconds,
                split=split,
                base_ref=t_base_ref,
                patch_file=t_patch,
                setup_cmd=t_setup,
                env=t_env,
            )
        )

    return RepoManifest(
        schema_version=schema_version,
        manifest_path=mpath,
        repo_path=repo_path,
        base_ref=base_ref,
        target_file=target_rel,
        peer_files_to_strip=peers,
        setup_cmd=setup_cmd,
        tasks=tasks,
        env=manifest_env,
    )


def _assert_no_symlink_ancestors(
    root: Path,
    rel: PurePosixPath,
    *,
    label: str,
    include_leaf: bool = False,
) -> Path:
    """Walk every ancestor component of `rel` under `root`, rejecting any symlink or root escape."""
    root_resolved = root.resolve()
    parts_to_check = rel.parts if include_leaf else rel.parts[:-1]
    cur = root_resolved
    for idx, part in enumerate(parts_to_check):
        cur = cur / part
        is_last_leaf = include_leaf and (idx == len(parts_to_check) - 1)
        if cur.is_symlink():
            raise ValueError(
                f"Symlink component disallowed in {label}: {cur.relative_to(root_resolved).as_posix()!r}"
            )
        if cur.exists():
            _assert_within_root(root_resolved, cur, label=label)
            if not is_last_leaf and not cur.is_dir():
                raise ValueError(
                    f"Non-directory ancestor in {label}: {cur.relative_to(root_resolved).as_posix()!r}"
                )
    out_path = root_resolved / Path(*rel.parts)
    _assert_within_root(root_resolved, out_path.parent, label=label)
    return out_path


def _safe_mkdir_parents(
    root: Path,
    rel: PurePosixPath,
    *,
    label: str,
    create_leaf: bool = False,
) -> Path:
    """Create parent directories (and optionally leaf dir) step-by-step without traversing symlinks."""
    root_resolved = root.resolve()
    dir_parts = rel.parts if create_leaf else rel.parts[:-1]
    cur = root_resolved
    for part in dir_parts:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(
                f"Symlink directory traversal disallowed in {label}: {cur.relative_to(root_resolved).as_posix()!r}"
            )
        if cur.exists():
            if not cur.is_dir():
                raise ValueError(
                    f"Expected directory in {label}: {cur.relative_to(root_resolved).as_posix()!r}"
                )
            _assert_within_root(root_resolved, cur, label=label)
        else:
            cur.mkdir(exist_ok=True)
            _assert_within_root(root_resolved, cur, label=label)
    out_path = root_resolved / Path(*rel.parts)
    _assert_within_root(root_resolved, out_path.parent, label=label)
    return out_path


def safe_extract_tar_bytes(tar_bytes: bytes, dest_dir: Path) -> None:
    """Safely extract a tar archive byte stream without ever calling extractall().

    Rejects absolute paths, '..' segments, special device/FIFO entries, symlink-traversed
    ancestors, hardlink-to-symlink attacks, and multi-hop escaping symlinks.
    """
    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)

    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:*") as tf:
        members = tf.getmembers()
        # First pass: validate EVERY entry statically before touching disk.
        validated: list[tuple[tarfile.TarInfo, PurePosixPath]] = []
        for member in members:
            raw_name = member.name
            if raw_name in {"", ".", "./"}:
                continue
            if raw_name.startswith("./"):
                raw_name = raw_name[2:]
            if not raw_name:
                continue
            if member.isdev() or member.ischr() or member.isblk() or member.isfifo():
                raise ValueError(f"Disallowed special archive entry: {member.name!r}")

            rel = validate_relative_path(raw_name, label="tar entry")
            target_path = dest_root / Path(*rel.parts)

            if member.issym():
                link_target = member.linkname
                if not link_target or link_target.startswith("/") or "\x00" in link_target:
                    raise ValueError(
                        f"Disallowed escaping or absolute symlink in archive: {member.name!r} -> {link_target!r}"
                    )
                resolved_link = (target_path.parent / link_target).resolve()
                try:
                    resolved_link.relative_to(dest_root)
                except ValueError as exc:
                    raise ValueError(
                        f"Escaping symlink in archive: {member.name!r} -> {link_target!r}"
                    ) from exc
            elif member.islnk():
                link_rel = validate_relative_path(member.linkname, label="tar hardlink")
                resolved_link = (dest_root / Path(*link_rel.parts)).resolve()
                try:
                    resolved_link.relative_to(dest_root)
                except ValueError as exc:
                    raise ValueError(
                        f"Escaping hardlink in archive: {member.name!r} -> {member.linkname!r}"
                    ) from exc

            validated.append((member, rel))

        # Second pass: materialize validated entries safely without traversing symlinks.
        for member, rel in validated:
            if member.isdir():
                _assert_no_symlink_ancestors(dest_root, rel, label="tar dir", include_leaf=True)
                _safe_mkdir_parents(dest_root, rel, label="tar dir", create_leaf=True)
            elif member.isreg():
                _assert_no_symlink_ancestors(dest_root, rel, label="tar file", include_leaf=False)
                out_path = _safe_mkdir_parents(dest_root, rel, label="tar file", create_leaf=False)
                if out_path.is_symlink():
                    raise ValueError(
                        f"Refusing to write regular tar file through symlink: {rel.as_posix()!r}"
                    )
                if out_path.is_dir():
                    raise ValueError(
                        f"Refusing to overwrite directory with regular tar file: {rel.as_posix()!r}"
                    )
                _assert_within_root(dest_root, out_path, label="tar file")
                extracted = tf.extractfile(member)
                if extracted is not None:
                    data = extracted.read()
                    out_path.write_bytes(data)
                    # Preserve user read/write/exec bits safely without setuid/setgid.
                    safe_mode = (member.mode & 0o777) | 0o600
                    os.chmod(out_path, safe_mode)
            elif member.issym():
                _assert_no_symlink_ancestors(dest_root, rel, label="tar symlink", include_leaf=False)
                out_path = _safe_mkdir_parents(dest_root, rel, label="tar symlink", create_leaf=False)
                if out_path.is_symlink() or out_path.exists():
                    if out_path.is_dir() and not out_path.is_symlink():
                        raise ValueError(
                            f"Refusing to replace directory with symlink: {rel.as_posix()!r}"
                        )
                    out_path.unlink()
                os.symlink(member.linkname, out_path)
            elif member.islnk():
                _assert_no_symlink_ancestors(dest_root, rel, label="tar hardlink", include_leaf=False)
                out_path = _safe_mkdir_parents(dest_root, rel, label="tar hardlink", create_leaf=False)
                link_rel = validate_relative_path(member.linkname, label="tar hardlink target")
                link_src = _assert_no_symlink_ancestors(
                    dest_root,
                    link_rel,
                    label="tar hardlink target",
                    include_leaf=True,
                )
                if link_src.is_symlink() or not link_src.is_file():
                    raise ValueError(
                        f"Disallowed tar hardlink target (must be regular non-symlink file): {member.linkname!r}"
                    )
                _assert_within_root(dest_root, link_src, label="tar hardlink target")
                if out_path.is_symlink() or out_path.exists():
                    if out_path.is_dir() and not out_path.is_symlink():
                        raise ValueError(
                            f"Refusing to replace directory with hardlink: {rel.as_posix()!r}"
                        )
                    out_path.unlink()
                os.link(link_src, out_path)

        # Third pass: mandatory post-extraction walk verifying all real on-disk multi-hop symlinks stay within dest_root.
        for dirpath, dirnames, filenames in os.walk(dest_root, topdown=True, followlinks=False):
            cur_dir = Path(dirpath)
            for entry_name in list(dirnames) + list(filenames):
                entry_path = cur_dir / entry_name
                if entry_path.is_symlink():
                    link_target = os.readlink(entry_path)
                    rel_entry = entry_path.relative_to(dest_root).as_posix()
                    if not link_target or os.path.isabs(link_target) or "\x00" in link_target:
                        raise ValueError(
                            f"Disallowed extracted symlink: {rel_entry!r} -> {link_target!r}"
                        )
                    _validate_symlink_within_root(
                        dest_root,
                        entry_path,
                        label=f"extracted symlink {rel_entry!r}",
                    )


def _safe_copy_repo(src_root: Path, dest_dir: Path) -> None:
    """Safely copy a repository directory excluding VCS/env/run artifacts and rejecting escaping symlinks."""
    src_resolved = src_root.resolve()
    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)

    for dirpath, dirnames, filenames in os.walk(src_resolved, topdown=True, followlinks=False):
        cur = Path(dirpath)
        rel_dir = cur.relative_to(src_resolved)
        rel_posix = rel_dir.as_posix() if rel_dir != Path(".") else ""

        # Filter excluded directories in-place.
        kept_dirs: list[str] = []
        for dname in dirnames:
            if dname in _COPY_EXCLUDE_DIRS:
                continue
            child_rel = f"{rel_posix}/{dname}" if rel_posix else dname
            if any(
                child_rel == pref or child_rel.startswith(pref + "/")
                for pref in _COPY_EXCLUDE_REL_PREFIXES
            ):
                continue
            child_path = cur / dname
            if child_path.is_symlink():
                target_link = os.readlink(child_path)
                if not target_link or os.path.isabs(target_link) or "\x00" in target_link:
                    raise ValueError(
                        f"Escaping absolute symlink dir in source repo: {child_rel!r} -> {target_link!r}"
                    )
                _validate_symlink_within_root(
                    src_resolved,
                    child_path,
                    label=f"symlink dir {child_rel}",
                )
                continue
            kept_dirs.append(dname)
        dirnames[:] = sorted(kept_dirs)

        target_dir = dest_root / rel_dir if rel_posix else dest_root
        target_dir.mkdir(parents=True, exist_ok=True)

        for fname in sorted(filenames):
            src_file = cur / fname
            child_rel = f"{rel_posix}/{fname}" if rel_posix else fname
            dst_file = target_dir / fname
            if src_file.is_symlink():
                target_link = os.readlink(src_file)
                if not target_link or os.path.isabs(target_link) or "\x00" in target_link:
                    raise ValueError(
                        f"Escaping absolute symlink in source repo: {child_rel!r} -> {target_link!r}"
                    )
                _validate_symlink_within_root(
                    src_resolved,
                    src_file,
                    label=f"symlink {child_rel}",
                )
                os.symlink(target_link, dst_file)
            else:
                st = src_file.lstat()
                if stat.S_ISREG(st.st_mode):
                    shutil.copy2(src_file, dst_file)


def _git_has_ref(repo_path: Path, ref: str) -> bool:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return proc.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _git_has_tracked_tree(repo_path: Path, ref: str) -> bool:
    try:
        proc = subprocess.run(
            ["git", "ls-tree", "--name-only", ref, "--", "."],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return proc.returncode == 0 and bool(proc.stdout.strip())
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _materialize_repo_snapshot(repo_path: Path, base_ref: str, dest_dir: Path) -> str:
    """Materialize a clean snapshot of repo_path at base_ref into dest_dir without mutating repo_path."""
    if _git_has_ref(repo_path, base_ref) and _git_has_tracked_tree(repo_path, base_ref):
        proc = subprocess.run(
            ["git", "archive", "--format=tar", base_ref],
            cwd=str(repo_path),
            capture_output=True,
            timeout=60,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            safe_extract_tar_bytes(proc.stdout, dest_dir)
            return "git_archive"
    _safe_copy_repo(repo_path, dest_dir)
    return "copytree"


def _resolve_patch_file(manifest: RepoManifest, patch_rel: str) -> Path:
    validate_relative_path(patch_rel, label="patch_file")
    cand_manifest = manifest.manifest_path.parent / patch_rel
    if cand_manifest.exists() or cand_manifest.is_symlink():
        _validate_symlink_within_root(
            manifest.manifest_path.parent,
            cand_manifest,
            label="patch_file",
        )
        resolved = _assert_within_root(
            manifest.manifest_path.parent,
            cand_manifest,
            label="patch_file",
        )
        if resolved.is_file():
            return resolved
        raise FileNotFoundError(f"Patch file target does not exist: {patch_rel}")
    cand_repo = manifest.repo_path / patch_rel
    if cand_repo.exists() or cand_repo.is_symlink():
        _validate_symlink_within_root(
            manifest.repo_path,
            cand_repo,
            label="patch_file",
        )
        resolved = _assert_within_root(
            manifest.repo_path,
            cand_repo,
            label="patch_file",
        )
        if resolved.is_file():
            return resolved
        raise FileNotFoundError(f"Patch file target does not exist: {patch_rel}")
    for base_root, cand in (
        (manifest.manifest_path.parent, cand_manifest),
        (manifest.repo_path, cand_repo),
    ):
        _validate_symlink_within_root(base_root, cand, label="patch_file")
    raise FileNotFoundError(f"Patch file not found: {patch_rel}")


def materialize_repo_workspace(
    manifest: RepoManifest,
    task: RepoTask,
    dest_dir: Path,
    *,
    candidate_markdown: str | None,
    run_setup: bool = True,
) -> dict[str, Any]:
    """Materialize an isolated temp workspace for a task with exact candidate Markdown injected."""
    ref = task.base_ref or manifest.base_ref
    method = _materialize_repo_snapshot(manifest.repo_path, ref, dest_dir)

    # Strip peer instruction files inside the isolated temp copy (never touching source repo).
    stripped: list[str] = []
    for peer in manifest.peer_files_to_strip:
        if peer == manifest.target_file:
            continue
        peer_rel = validate_relative_path(peer, label="peer_files_to_strip")
        peer_path = _assert_no_symlink_ancestors(
            dest_dir,
            peer_rel,
            label="peer_files_to_strip",
            include_leaf=False,
        )
        if peer_path.is_symlink() or peer_path.is_file():
            peer_path.unlink()
            stripped.append(peer)

    # Inject candidate Markdown (or remove target_file if candidate_markdown is None).
    target_rel = validate_relative_path(manifest.target_file, label="target_file")
    target_path = _assert_no_symlink_ancestors(
        dest_dir,
        target_rel,
        label="target_file",
        include_leaf=False,
    )
    if candidate_markdown is None:
        if target_path.is_symlink() or target_path.is_file():
            target_path.unlink()
    else:
        target_path = _safe_mkdir_parents(dest_dir, target_rel, label="target_file", create_leaf=False)
        if target_path.is_symlink():
            target_path.unlink()
        _assert_within_root(dest_dir, target_path, label="target_file")
        target_path.write_text(candidate_markdown, encoding="utf-8")

    # Apply optional task patch_file inside temp copy.
    if task.patch_file:
        patch_path = _resolve_patch_file(manifest, task.patch_file)
        proc = subprocess.run(
            ["git", "apply", "--whitespace=nowarn", str(patch_path)],
            cwd=str(dest_dir),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Failed to apply patch_file '{task.patch_file}' for task '{task.id}': "
                f"{(proc.stderr or proc.stdout).strip()[:240]}"
            )

    # Run optional setup_cmd inside temp copy.
    setup_cmd = task.setup_cmd if task.setup_cmd is not None else manifest.setup_cmd
    merged_env = _merge_task_env(manifest.env, task.env)
    if run_setup and setup_cmd:
        proc = subprocess.run(
            setup_cmd,
            cwd=str(dest_dir),
            env=_build_subprocess_env(merged_env),
            capture_output=True,
            text=True,
            timeout=max(30, task.timeout_seconds),
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"setup_cmd failed (exit={proc.returncode}) for task '{task.id}': "
                f"{(proc.stderr or proc.stdout).strip()[:240]}"
            )

    return {
        "method": method,
        "base_ref": ref,
        "stripped_peers": stripped,
        "target_file": manifest.target_file,
    }


def run_verify_cmd(
    verify_cmd: list[str],
    workspace_dir: Path,
    *,
    timeout_sec: int = 120,
    env: dict[str, str] | None = None,
    max_detail_chars: int = 320,
) -> dict[str, Any]:
    """Execute external verify_cmd with shell=False and enforced timeout."""
    started = time.monotonic()
    try:
        proc = subprocess.run(
            verify_cmd,
            cwd=str(workspace_dir),
            env=_build_subprocess_env(env),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "passed": False,
            "exit_code": 124,
            "duration_seconds": round(time.monotonic() - started, 3),
            "error_cluster": "timeout_or_driver",
            "details": f"verify_cmd timed out after {timeout_sec}s",
        }
    except FileNotFoundError:
        return {
            "passed": False,
            "exit_code": 127,
            "duration_seconds": round(time.monotonic() - started, 3),
            "error_cluster": "runtime_or_syntax",
            "details": f"verify_cmd executable not found: {verify_cmd[0]}",
        }

    elapsed = round(time.monotonic() - started, 3)
    passed = proc.returncode == 0
    excerpt = ""
    if not passed:
        combined = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()
        excerpt = combined[-max_detail_chars:] if len(combined) > max_detail_chars else combined
    return {
        "passed": passed,
        "exit_code": proc.returncode,
        "duration_seconds": elapsed,
        "error_cluster": "" if passed else "spec_edge_case",
        "details": excerpt,
    }


def build_repo_harness_snapshot(
    *,
    name: str,
    target_file: str,
    markdown_text: str,
) -> HarnessSnapshot:
    """Wrap a candidate Markdown document into a HarnessSnapshot compatible with all drivers."""
    content_hash = hashlib.sha256(markdown_text.encode("utf-8")).hexdigest()
    return HarnessSnapshot(
        name=name,
        harness_dir="<memory>",
        files={
            "target_markdown": markdown_text,
            "coding_session.md": markdown_text,
            "prompt_rules.md": "",
            "tool_wrapper.py": "",
        },
        content_hash=content_hash,
        meta={
            "mode": "agentmd",
            "target_file": target_file,
        },
        prompt_chars=len(markdown_text),
    )


def build_repo_task_prompt(
    task: RepoTask,
    *,
    target_file: str,
    candidate_markdown: str,
) -> str:
    """Build a crisp task prompt referencing the workspace instruction file."""
    return (
        f"# Repository Instructions (`{target_file}`)\n"
        f"{candidate_markdown.strip()}\n\n"
        f"# Task: {task.title} (`{task.id}`)\n"
        f"{task.prompt.strip()}\n\n"
        f"Make all required changes inside the current repository workspace and ensure tests pass cleanly.\n"
    )


def evaluate_repo_task(
    *,
    manifest: RepoManifest,
    task: RepoTask,
    candidate_markdown: str,
    harness_name: str,
    driver: Driver,
    model: str,
    repeat_index: int = 0,
    timeout_override: int | None = None,
) -> AttemptResult:
    """Run one isolated rollout for a real-repo BYO task and grade externally via verify_cmd."""
    timeout_sec = int(timeout_override or task.timeout_seconds)
    harness = build_repo_harness_snapshot(
        name=harness_name,
        target_file=manifest.target_file,
        markdown_text=candidate_markdown,
    )

    with tempfile.TemporaryDirectory(prefix=f"agentmd_{task.id}_") as tmp_root:
        ws = Path(tmp_root) / "repo"
        materialize_repo_workspace(
            manifest=manifest,
            task=task,
            dest_dir=ws,
            candidate_markdown=candidate_markdown,
            run_setup=True,
        )
        prompt = build_repo_task_prompt(
            task,
            target_file=manifest.target_file,
            candidate_markdown=candidate_markdown,
        )
        merged_env = _merge_task_env(manifest.env, task.env)
        driver_out = driver.run_task(
            workspace_dir=ws,
            prompt=prompt,
            model=model,
            timeout_sec=timeout_sec,
            env=dict(merged_env) if merged_env else {},
            task_id=task.id,
            harness=harness,
        )

        if driver_out.status in {"TIMEOUT", "DRIVER_ERROR"} or driver_out.status.upper() != "SUCCESS":
            return AttemptResult(
                task_id=task.id,
                split=task.split,
                family=task.family,
                harness_name=harness_name,
                repeat_index=repeat_index,
                passed=False,
                score=0.0,
                assertions_passed=0,
                assertions_total=1,
                duration_seconds=driver_out.duration_seconds,
                num_turns=driver_out.num_turns,
                input_tokens=driver_out.input_tokens,
                output_tokens=driver_out.output_tokens,
                thinking_tokens=driver_out.thinking_tokens,
                cache_read_tokens=driver_out.cache_read_tokens,
                total_tokens=driver_out.total_tokens,
                final_state_clean=True,
                tool_wrapper_invoked=False,
                error_cluster="timeout_or_driver",
                error_excerpt=driver_out.error_excerpt[:400],
                status=driver_out.status,
                exit_code=driver_out.exit_code,
                tokens_available=driver_out.tokens_available,
                cost_usd=driver_out.cost_usd,
            )

        if driver_out.simulated_grade is not None:
            grade = dict(driver_out.simulated_grade)
            passed = bool(grade.get("passed", False))
            assertions_passed = int(grade.get("assertions_passed") or (1 if passed else 0))
            assertions_total = int(grade.get("assertions_total") or 1)
            error_cluster = str(grade.get("error_cluster") or ("" if passed else "spec_edge_case"))
            error_excerpt = str(grade.get("details") or "")
        else:
            v = run_verify_cmd(
                task.verify_cmd,
                ws,
                timeout_sec=timeout_sec,
                env=merged_env,
            )
            passed = bool(v["passed"])
            assertions_passed = 1 if passed else 0
            assertions_total = 1
            error_cluster = str(v["error_cluster"])
            error_excerpt = str(v["details"])

        return AttemptResult(
            task_id=task.id,
            split=task.split,
            family=task.family,
            harness_name=harness_name,
            repeat_index=repeat_index,
            passed=passed,
            score=1.0 if passed else 0.0,
            assertions_passed=assertions_passed,
            assertions_total=assertions_total,
            duration_seconds=driver_out.duration_seconds,
            num_turns=driver_out.num_turns,
            input_tokens=driver_out.input_tokens,
            output_tokens=driver_out.output_tokens,
            thinking_tokens=driver_out.thinking_tokens,
            cache_read_tokens=driver_out.cache_read_tokens,
            total_tokens=driver_out.total_tokens,
            final_state_clean=True,
            tool_wrapper_invoked=False,
            error_cluster="" if passed else error_cluster,
            error_excerpt="" if passed else error_excerpt[:400],
            status=driver_out.status,
            exit_code=driver_out.exit_code,
            tokens_available=driver_out.tokens_available,
            cost_usd=driver_out.cost_usd,
        )


def evaluate_repo_tasks(
    *,
    manifest: RepoManifest,
    tasks: list[RepoTask],
    candidate_markdown: str,
    harness_name: str,
    driver: Driver,
    model: str,
    repeats: int = 1,
    parallel: int = 1,
    timeout_override: int | None = None,
) -> list[AttemptResult]:
    """Evaluate candidate Markdown across tasks x repeats with bounded parallelism."""
    workers = validate_parallel(parallel)
    jobs = [(r_idx, task) for r_idx in range(repeats) for task in tasks]

    if workers == 1 or len(jobs) <= 1:
        results = [
            evaluate_repo_task(
                manifest=manifest,
                task=task,
                candidate_markdown=candidate_markdown,
                harness_name=harness_name,
                driver=driver,
                model=model,
                repeat_index=r_idx,
                timeout_override=timeout_override,
            )
            for r_idx, task in jobs
        ]
    else:
        results = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [
                pool.submit(
                    evaluate_repo_task,
                    manifest=manifest,
                    task=task,
                    candidate_markdown=candidate_markdown,
                    harness_name=harness_name,
                    driver=driver,
                    model=model,
                    repeat_index=r_idx,
                    timeout_override=timeout_override,
                )
                for r_idx, task in jobs
            ]
            for fut in concurrent.futures.as_completed(futs):
                results.append(fut.result())

    results.sort(key=lambda r: (r.task_id, r.repeat_index))
    return results


def detect_target_file(repo_path: Path) -> str:
    """Detect existing AGENTS.md or CLAUDE.md in repo_path, defaulting to AGENTS.md."""
    for candidate in ("AGENTS.md", "CLAUDE.md", ".cursorrules"):
        if (repo_path / candidate).is_file():
            return candidate
    return "AGENTS.md"


def detect_test_runner(repo_path: Path) -> tuple[str, list[str]]:
    """Auto-detect project test runner and default verify_cmd (shell=False list)."""
    if (repo_path / "Cargo.toml").is_file():
        return "cargo", ["cargo", "test"]
    if (repo_path / "go.mod").is_file():
        return "go", ["go", "test", "./..."]

    pkg_json = repo_path / "package.json"
    if pkg_json.is_file():
        try:
            pkg = json.loads(pkg_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pkg = {}
        deps = {}
        for k in ("dependencies", "devDependencies"):
            if isinstance(pkg.get(k), dict):
                deps.update(pkg[k])
        scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
        if "vitest" in deps or "vitest" in str(scripts.get("test", "")):
            return "vitest", ["npx", "vitest", "run"]
        return "npm", ["npm", "test"]

    pyproject = repo_path / "pyproject.toml"
    has_pytest_cfg = (
        (repo_path / "pytest.ini").is_file()
        or (repo_path / "conftest.py").is_file()
        or (pyproject.is_file() and "pytest" in pyproject.read_text(encoding="utf-8", errors="ignore"))
    )
    if has_pytest_cfg:
        return "pytest", ["pytest", "-q"]
    if (repo_path / "tests").is_dir() or pyproject.is_file():
        return "unittest", ["python3", "-m", "unittest", "discover", "-s", "tests"]

    return "unittest", ["python3", "-m", "unittest", "discover"]


def _infer_family(subject: str) -> str:
    low = subject.lower()
    if any(k in low for k in ("fix", "bug", "regress", "refactor")):
        return "bugfix"
    if any(k in low for k in ("sec", "auth", "vuln", "sanitiz", "escape")):
        return "security"
    if any(k in low for k in ("cli", "cmd", "config", "build")):
        return "cli"
    if any(k in low for k in ("test", "ci")):
        return "testing"
    return "feature"


def _slugify_id(text: str, prefix: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:32]
    return f"{prefix}_{cleaned}" if cleaned else prefix


def _scaffold_tasks_from_git(
    repo_path: Path,
    *,
    count: int,
    verify_cmd: list[str],
) -> list[dict[str, Any]]:
    """Inspect recent non-merge commits via read-only git log to scaffold regression tasks."""
    if count <= 0:
        return []
    try:
        proc = subprocess.run(
            [
                "git",
                "log",
                "--no-merges",
                f"-n{int(count)}",
                "--format=%H%x1f%h%x1f%s%x1f%b%x1e",
            ],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return []

    if proc.returncode != 0 or not proc.stdout.strip():
        return []

    tasks: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    records = [r for r in proc.stdout.split("\x1e") if r.strip()]
    for idx, rec in enumerate(records, start=1):
        fields = rec.split("\x1f")
        if len(fields) < 3:
            continue
        full_sha = fields[0].strip()
        short_sha = fields[1].strip()
        subject = fields[2].strip()
        body = fields[3].strip() if len(fields) > 3 else ""

        # Check if parent commit exists so base_ref points before the commit.
        parent_ref = f"{full_sha}~1"
        base_ref = parent_ref if _git_has_ref(repo_path, parent_ref) else "HEAD"

        base_id = _slugify_id(subject, f"git_{idx:02d}_{short_sha}")
        tid = base_id
        suffix = 2
        while tid in used_ids:
            tid = f"{base_id}_{suffix}"
            suffix += 1
        used_ids.add(tid)

        if body:
            prompt = (
                f"Implement the change described by commit {short_sha} ('{subject}'):\n"
                f"{body[:400]}\n"
                "TODO: Refine acceptance criteria and narrow verify_cmd to the targeted regression tests."
            )
        else:
            prompt = (
                f"Implement the change described by commit {short_sha}: '{subject}'.\n"
                "TODO: Add concrete requirements, edge cases, and targeted regression test command."
            )

        tasks.append(
            {
                "id": tid,
                "title": subject or f"Commit {short_sha}",
                "family": _infer_family(subject),
                "split": "train",
                "base_ref": base_ref,
                "prompt": prompt,
                "verify_cmd": list(verify_cmd),
                "timeout_seconds": 180,
            }
        )
    return tasks


def init_repo_manifest(
    repo_path: Path,
    out_path: Path | None = None,
    *,
    from_git: int = 0,
    target_file: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Scaffold a Schema 1.0 `.agentmd/tasks.json` manifest for a repository."""
    repo_resolved = repo_path.resolve()
    if not repo_resolved.is_dir():
        raise FileNotFoundError(f"Repository directory does not exist: {repo_resolved}")

    manifest_out = (
        out_path.resolve()
        if out_path is not None
        else (repo_resolved / ".agentmd" / "tasks.json").resolve()
    )
    if manifest_out.exists() and not force:
        raise FileExistsError(
            f"Manifest already exists at {manifest_out}; pass --force to overwrite"
        )

    detected_target = target_file or detect_target_file(repo_resolved)
    validate_relative_path(detected_target, label="target_file")
    runner_name, verify_cmd = detect_test_runner(repo_resolved)

    try:
        rel_repo = os.path.relpath(repo_resolved, manifest_out.parent)
        repo_path_str = Path(rel_repo).as_posix()
    except ValueError:
        repo_path_str = str(repo_resolved)

    tasks = _scaffold_tasks_from_git(repo_resolved, count=from_git, verify_cmd=verify_cmd)
    if not tasks:
        tasks = [
            {
                "id": "t01_example_task",
                "title": "Example repository verification task",
                "family": "general",
                "split": "train",
                "prompt": (
                    "TODO: Describe a concrete bug fix or feature task in this repository "
                    "and ensure the verification command passes cleanly."
                ),
                "verify_cmd": list(verify_cmd),
                "timeout_seconds": 180,
            }
        ]

    peer_files = [p for p in DEFAULT_PEER_FILES if p != detected_target]
    manifest_payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "repo_path": repo_path_str,
        "base_ref": "HEAD",
        "target_file": detected_target,
        "peer_files_to_strip": peer_files,
        "tasks": tasks,
    }

    manifest_out.parent.mkdir(parents=True, exist_ok=True)
    manifest_out.write_text(
        json.dumps(manifest_payload, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "manifest_path": str(manifest_out),
        "repo_path": str(repo_resolved),
        "target_file": detected_target,
        "detected_runner": runner_name,
        "verify_cmd": verify_cmd,
        "num_tasks": len(tasks),
        "from_git": from_git,
    }


def verify_repo_manifest(
    tasks_path: Path,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Validate a Schema 1.0 manifest and optionally execute verify_cmd in isolated temp workspaces."""
    manifest = load_repo_manifest(tasks_path)
    target_rel = validate_relative_path(manifest.target_file, label="target_file")
    target_src = _assert_no_symlink_ancestors(
        manifest.repo_path,
        target_rel,
        label="target_file",
        include_leaf=False,
    )
    if target_src.is_symlink():
        _validate_symlink_within_root(manifest.repo_path, target_src, label="target_file")
    if target_src.exists() or target_src.is_symlink():
        _assert_within_root(manifest.repo_path, target_src, label="target_file")
    target_exists = target_src.is_file()
    candidate_md = (
        target_src.read_text(encoding="utf-8")
        if target_exists
        else DEFAULT_SEED_MARKDOWN
    )

    rows: list[dict[str, Any]] = []
    all_ok = True
    for task in manifest.tasks:
        ref = task.base_ref or manifest.base_ref
        if dry_run:
            ref_ok = _git_has_ref(manifest.repo_path, ref) or not (manifest.repo_path / ".git").exists()
            patch_ok = True
            patch_err = ""
            if task.patch_file:
                try:
                    _resolve_patch_file(manifest, task.patch_file)
                except Exception as exc:
                    patch_ok = False
                    patch_err = str(exc)
            ok = ref_ok and patch_ok
            if not ok:
                all_ok = False
            rows.append(
                {
                    "task_id": task.id,
                    "split": task.split,
                    "family": task.family,
                    "base_ref": ref,
                    "verify_cmd": task.verify_cmd,
                    "dry_run": True,
                    "ok": ok,
                    "status": "OK" if ok else (patch_err or f"Ref not found: {ref}"),
                }
            )
        else:
            with tempfile.TemporaryDirectory(prefix=f"agentmd_verify_{task.id}_") as tmp_dir:
                ws = Path(tmp_dir) / "repo"
                try:
                    mat = materialize_repo_workspace(
                        manifest=manifest,
                        task=task,
                        dest_dir=ws,
                        candidate_markdown=candidate_md,
                        run_setup=True,
                    )
                    res = run_verify_cmd(
                        task.verify_cmd,
                        ws,
                        timeout_sec=task.timeout_seconds,
                        env=_merge_task_env(manifest.env, task.env),
                    )
                    ok = bool(res["passed"])
                    if not ok:
                        all_ok = False
                    rows.append(
                        {
                            "task_id": task.id,
                            "split": task.split,
                            "family": task.family,
                            "base_ref": mat["base_ref"],
                            "method": mat["method"],
                            "verify_cmd": task.verify_cmd,
                            "dry_run": False,
                            "ok": ok,
                            "exit_code": res["exit_code"],
                            "duration_seconds": res["duration_seconds"],
                            "status": "PASS" if ok else f"FAIL (exit={res['exit_code']}): {res['details'][:140]}",
                        }
                    )
                except Exception as exc:
                    all_ok = False
                    rows.append(
                        {
                            "task_id": task.id,
                            "split": task.split,
                            "family": task.family,
                            "base_ref": ref,
                            "verify_cmd": task.verify_cmd,
                            "dry_run": False,
                            "ok": False,
                            "exit_code": 1,
                            "status": f"ERROR: {exc}",
                        }
                    )

    return {
        "ok": all_ok,
        "schema_version": manifest.schema_version,
        "manifest_path": str(manifest.manifest_path),
        "repo_path": str(manifest.repo_path),
        "target_file": manifest.target_file,
        "target_file_exists": target_exists,
        "dry_run": dry_run,
        "num_tasks": len(rows),
        "tasks": rows,
    }
