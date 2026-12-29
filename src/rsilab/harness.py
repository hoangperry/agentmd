"""Harness management, strict mutation boundaries, AST validation, and diffs."""

from __future__ import annotations

import ast
import difflib
import hashlib
import json
import py_compile
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from rsilab.models import HarnessSnapshot

MUTABLE_FILES: tuple[str, ...] = (
    "coding_session.md",
    "prompt_rules.md",
    "tool_wrapper.py",
)
MUTABLE_FILE_SET: frozenset[str] = frozenset(MUTABLE_FILES)
PROVENANCE_FILE = "meta.json"
MAX_PROMPT_CHARS = 6000

FORBIDDEN_WRAPPER_IMPORTS: frozenset[str] = frozenset(
    {
        "urllib",
        "http",
        "socket",
        "socketserver",
        "ftplib",
        "smtplib",
        "imaplib",
        "poplib",
        "telnetlib",
        "xmlrpc",
        "ssl",
        "webbrowser",
        "ctypes",
        "cffi",
        "builtins",
        "importlib",
    }
)

FORBIDDEN_WRAPPER_CALLS: frozenset[str] = frozenset(
    {
        "eval",
        "exec",
        "__import__",
    }
)


def compute_harness_hash(files: dict[str, str]) -> str:
    """Compute deterministic SHA-256 over the 3 mutable harness files."""
    hasher = hashlib.sha256()
    for fname in MUTABLE_FILES:
        hasher.update(fname.encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(files.get(fname, "").encode("utf-8"))
        hasher.update(b"\x00")
    return hasher.hexdigest()


def _is_safe_mutable_name(name: str) -> bool:
    if not isinstance(name, str) or not name:
        return False
    if "/" in name or "\\" in name or ".." in name:
        return False
    return name in MUTABLE_FILE_SET


def validate_tool_wrapper(source: str) -> list[str]:
    """Validate tool_wrapper.py syntax, stdlib-only imports, and safe AST patterns."""
    errors: list[str] = []
    if not isinstance(source, str):
        return ["tool_wrapper.py content must be a string"]

    try:
        tree = ast.parse(source, filename="tool_wrapper.py")
    except SyntaxError as exc:
        return [f"tool_wrapper.py syntax error at line {exc.lineno}: {exc.msg}"]

    stdlib_names = getattr(sys, "stdlib_module_names", frozenset())

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top_mod = alias.name.split(".", 1)[0]
                if top_mod in FORBIDDEN_WRAPPER_IMPORTS:
                    errors.append(f"tool_wrapper.py imports forbidden module '{top_mod}'")
                elif top_mod not in stdlib_names:
                    errors.append(f"tool_wrapper.py imports non-stdlib module '{top_mod}'")
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                errors.append("tool_wrapper.py uses disallowed relative import")
                continue
            if not node.module:
                continue
            top_mod = node.module.split(".", 1)[0]
            if top_mod in FORBIDDEN_WRAPPER_IMPORTS:
                errors.append(f"tool_wrapper.py imports forbidden module '{top_mod}'")
            elif top_mod not in stdlib_names:
                errors.append(f"tool_wrapper.py imports non-stdlib module '{top_mod}'")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_WRAPPER_CALLS:
                errors.append(f"tool_wrapper.py calls forbidden builtin '{node.func.id}'")
            elif isinstance(node.func, ast.Attribute):
                if node.func.attr == "import_module":
                    errors.append("tool_wrapper.py calls disallowed dynamic import_module")
            for kw in node.keywords:
                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                    errors.append("tool_wrapper.py uses disallowed shell=True")

    if not errors:
        with tempfile.TemporaryDirectory(prefix="rsilab_pycompile_") as tmp_dir:
            tmp_file = Path(tmp_dir) / "tool_wrapper.py"
            tmp_file.write_text(source, encoding="utf-8")
            try:
                py_compile.compile(str(tmp_file), doraise=True)
            except py_compile.PyCompileError as exc:
                errors.append(f"tool_wrapper.py py_compile failed: {exc.msg}")

    return errors


def validate_harness_files(
    files: dict[str, str],
    extra_paths: Iterable[str] | None = None,
) -> list[str]:
    """Validate mutable boundary, prompt bloat cap, and tool_wrapper.py integrity."""
    errors: list[str] = []

    if not isinstance(files, dict):
        return ["Harness files payload must be a mapping"]

    for key, val in files.items():
        if not _is_safe_mutable_name(key):
            errors.append(f"Disallowed harness file path: '{key}'")
        elif not isinstance(val, str):
            errors.append(f"Harness file '{key}' content must be a string")

    for required in MUTABLE_FILES:
        if required not in files:
            errors.append(f"Missing required mutable harness file: '{required}'")

    if extra_paths is not None:
        allowed_all = MUTABLE_FILE_SET | {PROVENANCE_FILE}
        for raw_path in extra_paths:
            if "/" in raw_path or "\\" in raw_path or ".." in raw_path or raw_path not in allowed_all:
                errors.append(f"Disallowed file outside mutable boundary: '{raw_path}'")

    if "coding_session.md" in files and "prompt_rules.md" in files:
        if isinstance(files["coding_session.md"], str) and isinstance(files["prompt_rules.md"], str):
            total_chars = len(files["coding_session.md"]) + len(files["prompt_rules.md"])
            if total_chars > MAX_PROMPT_CHARS:
                errors.append(
                    f"Prompt bloat cap exceeded: {total_chars} > {MAX_PROMPT_CHARS} chars"
                )

    if "tool_wrapper.py" in files and isinstance(files["tool_wrapper.py"], str):
        errors.extend(validate_tool_wrapper(files["tool_wrapper.py"]))

    return errors


def validate_patch_payload(
    payload: dict[str, Any],
    current_files: dict[str, str],
) -> tuple[dict[str, str], list[str]]:
    """Validate a Meta-AGY JSON patch payload and merge it onto current mutable files."""
    errors: list[str] = []
    if not isinstance(payload, dict):
        return dict(current_files), ["Patch payload must be a JSON object"]

    patch_files = payload.get("files")
    if not isinstance(patch_files, dict) or not patch_files:
        return dict(current_files), ["Patch payload must contain a non-empty 'files' object"]

    target_files = payload.get("target_files")
    if target_files is not None:
        if not isinstance(target_files, list) or not all(isinstance(x, str) for x in target_files):
            errors.append("'target_files' must be a list of strings")
        else:
            for tf in target_files:
                if not _is_safe_mutable_name(tf):
                    errors.append(f"Disallowed target_files entry: '{tf}'")

    candidate_files = dict(current_files)
    for fname, content in patch_files.items():
        if not _is_safe_mutable_name(fname):
            errors.append(f"Disallowed patch file path: '{fname}'")
            continue
        if not isinstance(content, str):
            errors.append(f"Patch content for '{fname}' must be a string")
            continue
        candidate_files[fname] = content

    errors.extend(validate_harness_files(candidate_files))
    return candidate_files, errors


def load_harness(harness_dir: Path, name: str | None = None) -> HarnessSnapshot:
    """Load and validate a harness directory from disk."""
    resolved = harness_dir.resolve()
    if not resolved.is_dir():
        raise FileNotFoundError(f"Harness directory does not exist: {resolved}")

    extra_paths: list[str] = []
    for entry in resolved.rglob("*"):
        rel = entry.relative_to(resolved).as_posix()
        if entry.is_dir():
            if entry.name == "__pycache__":
                continue
            extra_paths.append(rel)
        else:
            if "__pycache__" in entry.parts:
                continue
            extra_paths.append(rel)

    files: dict[str, str] = {}
    for fname in MUTABLE_FILES:
        fpath = resolved / fname
        if fpath.is_file():
            files[fname] = fpath.read_text(encoding="utf-8")

    errors = validate_harness_files(files, extra_paths=extra_paths)
    if errors:
        raise ValueError(f"Invalid harness at {resolved}: " + "; ".join(errors))

    meta: dict[str, Any] = {}
    meta_path = resolved / PROVENANCE_FILE
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))

    harness_name = name or str(meta.get("name") or resolved.name)
    prompt_chars = len(files["coding_session.md"]) + len(files["prompt_rules.md"])
    return HarnessSnapshot(
        name=harness_name,
        harness_dir=str(resolved),
        files=files,
        content_hash=compute_harness_hash(files),
        meta=meta,
        prompt_chars=prompt_chars,
    )


def save_harness(
    target_dir: Path,
    files: dict[str, str],
    meta: dict[str, Any],
    name: str | None = None,
) -> HarnessSnapshot:
    """Validate and persist a harness snapshot to disk."""
    errors = validate_harness_files(files)
    if errors:
        raise ValueError("Cannot save invalid harness: " + "; ".join(errors))

    target_dir.mkdir(parents=True, exist_ok=True)
    for fname in MUTABLE_FILES:
        (target_dir / fname).write_text(files[fname], encoding="utf-8")

    meta_out = dict(meta)
    harness_name = name or str(meta_out.get("name") or target_dir.name)
    meta_out["name"] = harness_name
    meta_out["content_hash"] = compute_harness_hash(files)
    meta_out["prompt_chars"] = len(files["coding_session.md"]) + len(files["prompt_rules.md"])
    (target_dir / PROVENANCE_FILE).write_text(
        json.dumps(meta_out, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    return load_harness(target_dir, name=harness_name)


def unified_diff_harnesses(
    old_files: dict[str, str],
    new_files: dict[str, str],
    old_label: str = "current",
    new_label: str = "candidate",
) -> str:
    """Produce a deterministic unified diff across the 3 mutable harness files."""
    chunks: list[str] = []
    for fname in MUTABLE_FILES:
        old_lines = old_files.get(fname, "").splitlines(keepends=True)
        new_lines = new_files.get(fname, "").splitlines(keepends=True)
        diff = list(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=f"{old_label}/{fname}",
                tofile=f"{new_label}/{fname}",
                lineterm="\n",
            )
        )
        if diff:
            chunks.append("".join(diff))
    return "\n".join(chunks)


def build_executor_prompt(harness: HarnessSnapshot, spec_text: str) -> str:
    """Build an Agent Anchor prompt with static harness prefix before dynamic task spec."""
    sections = [
        "# System Rules (Invariant Prefix)",
        harness.files["prompt_rules.md"].strip(),
        "",
        "# Coding Session Protocol",
        harness.files["coding_session.md"].strip(),
        "",
        "# Workspace Tooling",
        "A verification helper script `tool_wrapper.py` is available in the current workspace.",
        "Follow the session protocol above, implement the solution in the current workspace,",
        "and ensure no stray `.tmp`, `.bak`, `.journal`, or `.orig` files remain when you finish.",
        "",
        "# Task Specification (`spec.md`)",
        spec_text.strip(),
    ]
    return "\n".join(sections).strip() + "\n"
