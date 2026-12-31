"""Zero-cost instant static linter (`agentmd lint`) for agent instruction files."""

from __future__ import annotations

import json
import os
import re
import time
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from rsilab import __version__
from rsilab.md_pruner import parse_markdown_sections, render_unicode_bar
from rsilab.repo_tasks import (
    _assert_no_symlink_ancestors,
    _assert_within_root,
    _validate_symlink_within_root,
    validate_relative_path,
)

LINT_SCHEMA_VERSION = "1.0"
SARIF_SCHEMA_URL = "https://json.schemastore.org/sarif-2.1.0.json"
SARIF_VERSION = "2.1.0"
TOOL_INFO_URI = "https://github.com/hoangperry/agentmd"

BLOAT_WARN_CHARS = 3000
BLOAT_ERROR_CHARS = 6000
TURN_BUDGET_MIN_CHARS = 800
DUPLICATION_JACCARD_THRESHOLD = 0.55
DUPLICATION_MIN_WORDS = 15
DUPLICATION_MIN_CHARS = 80

SEVERITY_WEIGHTS: dict[str, int] = {
    "error": 15,
    "warning": 7,
    "info": 2,
}
RULE_DEDUCTION_CAPS: dict[str, int] = {
    "error": 30,
    "warning": 21,
    "info": 6,
}

_INSTRUCTION_BASENAMES: frozenset[str] = frozenset(
    {
        "AGENTS.md",
        "CLAUDE.md",
        "GEMINI.md",
        ".cursorrules",
    }
)
_SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "runs",
        "dist",
        "build",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".tox",
        ".agentmd",
    }
)

_FENCE_OPEN_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")

# AMD002: Exhaustive checklist phrases & sequential checklist cues
_CHECKLIST_PHRASES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("read every file", re.compile(r"\bread\s+every\s+file\b", re.IGNORECASE)),
    ("item by item", re.compile(r"\bitem\s+by\s+item\b", re.IGNORECASE)),
    ("double-check everything", re.compile(r"\bdouble[- ]check\s+everything\b", re.IGNORECASE)),
    (
        "re-run the full suite after every edit",
        re.compile(r"\bre-?run\s+the\s+full\s+(?:test\s+)?suite\s+after\s+every\s+edit\b", re.IGNORECASE),
    ),
    ("line by line", re.compile(r"\bline\s+by\s+line\b", re.IGNORECASE)),
    (
        "every file in the workspace",
        re.compile(r"\bevery\s+file\s+in\s+the\s+(?:repo|repository|directory|workspace)\b", re.IGNORECASE),
    ),
    (
        "audit every comment/line/file",
        re.compile(r"\b(?:audit|verify|review|double[- ]check)\s+every\s+(?:single\s+)?(?:comment|line|function|file)\b", re.IGNORECASE),
    ),
)
_LIST_ITEM_RE = re.compile(r"^[ \t]*(?:(\d+[.)])|([-*+]))[ \t]+\S")
_CHECKLIST_CONTEXT_RE = re.compile(
    r"\b(checklist|audit|verify|verification|pre[- ]finish|pre[- ]edit|pre[- ]commit|"
    r"before\s+finishing|before\s+editing|before\s+making\s+any\s+change|protocol|"
    r"step[- ]by[- ]step|must\s+(?:strictly\s+)?follow|mandatory\s+steps?|review\s+steps?)\b",
    re.IGNORECASE,
)

# AMD003: Generic LLM-known boilerplate directives
_BOILERPLATE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "write clean, maintainable code",
        re.compile(
            r"\b(?:write|keep)\s+(?:code\s+)?clean,?\s+(?:readable,?\s+)?(?:well[- ]structured,?\s+)?(?:and\s+)?maintainable(?:\s+code)?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "follow best practices",
        re.compile(r"\b(?:follow|apply|software\s+engineering)\s+best\s+practices\b", re.IGNORECASE),
    ),
    (
        "handle edge cases carefully",
        re.compile(r"\bhandle\s+(?:all\s+)?edge\s+cases\s+carefully\b", re.IGNORECASE),
    ),
    ("think step by step", re.compile(r"\bthink\s+step\s+by\s+step\b", re.IGNORECASE)),
    (
        "add appropriate comments",
        re.compile(r"\b(?:add|write)\s+(?:appropriate|helpful|clear)\s+comments\b", re.IGNORECASE),
    ),
    (
        "write clear and concise code",
        re.compile(r"\bwrite\s+(?:clear|clean)\s+and\s+concise\s+code\b", re.IGNORECASE),
    ),
)

# AMD004: Stale relative file/dir path detection
_KNOWN_FILE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".py", ".pyi", ".md", ".markdown", ".mdc", ".txt", ".rst",
        ".json", ".jsonc", ".toml", ".yaml", ".yml", ".ini", ".cfg",
        ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts",
        ".go", ".rs", ".java", ".kt", ".rb", ".php", ".c", ".h", ".cpp", ".hpp", ".cs", ".swift",
        ".sh", ".bash", ".zsh", ".fish", ".ps1",
        ".html", ".htm", ".css", ".scss", ".less", ".svg",
        ".sql", ".graphql", ".proto", ".tex", ".bib", ".csv", ".tsv",
        ".lock", ".env", ".example", ".sample", ".xml",
    }
)
_KNOWN_BASENAMES: frozenset[str] = frozenset(
    {
        "Makefile", "Dockerfile", "Procfile", "Gemfile", "Rakefile", "Justfile",
        "LICENSE", "README", ".gitignore", ".editorconfig", ".cursorrules",
    }
)
_COMMON_DIR_ROOTS: frozenset[str] = frozenset(
    {
        "src", "tests", "test", "docs", "doc", "lib", "app", "apps", "pkg", "packages",
        "cmd", "internal", "scripts", "config", "configs", "web", "frontend", "backend",
        "server", "client", "api", "components", "utils", "examples", "harnesses",
        "paper", "tasks", ".github", ".cursor", "bin", "tools", "infra", "migrations",
    }
)
_GENERATED_PREFIXES: tuple[str, ...] = (
    ".agentmd/",
    "runs/",
    "dist/",
    "build/",
    ".venv/",
    "node_modules/",
    "coverage/",
    "htmlcov/",
    ".cache/",
)
_GENERATED_BASENAME_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\.pruned\.md$", re.IGNORECASE),
    re.compile(r"\.diff$", re.IGNORECASE),
    re.compile(r"\.patch$", re.IGNORECASE),
    re.compile(r"^(?:audit|prune|compile|mine)_report\.", re.IGNORECASE),
    re.compile(r"^tasks\.json$", re.IGNORECASE),
    re.compile(r"\.(?:log|db|sqlite|zip|pdf|pyc)$", re.IGNORECASE),
)
_SEMVER_RE = re.compile(r"^v?\d+(?:\.\d+)+(?:[+-].*)?$", re.IGNORECASE)

# AMD005: Broken package.json script / Makefile target references
_NPM_SCRIPT_RE = re.compile(r"\bnpm\s+run\s+([A-Za-z0-9:._-]+)")
_PNPM_RUN_SCRIPT_RE = re.compile(r"\bpnpm\s+run\s+([A-Za-z0-9:._-]+)")
_YARN_RUN_SCRIPT_RE = re.compile(r"\byarn\s+run\s+([A-Za-z0-9:._-]+)")
_BUN_SCRIPT_RE = re.compile(r"\bbun\s+run\s+([A-Za-z0-9:._-]+)")
_PNPM_BARE_SCRIPT_RE = re.compile(r"\bpnpm\s+([A-Za-z0-9:._-]+)")
_YARN_BARE_SCRIPT_RE = re.compile(r"\byarn\s+([A-Za-z0-9:._-]+)")
_MAKE_TARGET_RE = re.compile(r"\bmake\s+(?:-[A-Za-z0-9]+\s+)*([A-Za-z0-9_./-]+)")
_MAKEFILE_DEF_RE = re.compile(r"^([A-Za-z0-9_./-]+(?:\s+[A-Za-z0-9_./-]+)*)\s*:(?!=)")

_PNPM_BUILTINS: frozenset[str] = frozenset(
    {
        "install", "i", "add", "remove", "rm", "uninstall", "un", "update", "up",
        "exec", "dlx", "init", "publish", "pack", "audit", "outdated", "list", "ls",
        "why", "store", "config", "env", "setup", "prune", "rebuild", "link", "unlink",
        "login", "logout", "whoami", "create", "patch", "dedupe", "fetch", "import",
        "deploy", "licenses", "run", "root", "bin", "doctor", "help", "version",
    }
)
_YARN_BUILTINS: frozenset[str] = frozenset(
    {
        "install", "add", "remove", "upgrade", "up", "init", "dlx", "exec", "cache",
        "config", "info", "list", "why", "workspaces", "workspace", "publish", "pack",
        "version", "audit", "outdated", "link", "unlink", "login", "logout", "create",
        "set", "plugin", "node", "run", "bin", "help", "npm", "constraints", "dedupe",
    }
)
_MAKEFILE_SPECIAL_TARGETS: frozenset[str] = frozenset(
    {
        ".PHONY", ".SUFFIXES", ".DEFAULT", ".PRECIOUS", ".INTERMEDIATE",
        ".SECONDARY", ".SECONDEXPANSION", ".DELETE_ON_ERROR", ".IGNORE",
        ".LOW_RESOLUTION_TIME", ".SILENT", ".EXPORT_ALL_VARIABLES", ".NOTPARALLEL",
        ".ONESHELL", ".POSIX",
    }
)

# AMD007: Turn-budget / batching / stop-when-green cues
_TURN_BUDGET_RE = re.compile(
    r"\b("
    r"turn[- ]?budget|"
    r"\d+[-–]\d+\s*turns?|"
    r"max(?:imum)?\s+\d+\s+turns?|"
    r"batch(?:ed|ing)?\s+(?:read|edit|search|call|tool|file|command)s?|"
    r"stop\s+(?:immediately\s+)?when\s+(?:green|passing|tests?\s+pass)|"
    r"stop\s+immediately|"
    r"parallel\s+(?:intake|read|search|explore)|"
    r"fast[- ]?path|"
    r"surgical\s+(?:edit|patch|diff)"
    r")\b",
    re.IGNORECASE,
)

# AMD008: Conflicting directives
_PM_POSITIVE_RE = re.compile(
    r"(?<!\bnever\s)(?<!\bnot\s)\b(?:always\s+use|must\s+use|use|prefer|manage\s+(?:packages|dependencies)\s+with)\s+`?(npm|pnpm|yarn|bun)`?\b",
    re.IGNORECASE,
)
_PM_NEGATIVE_RE = re.compile(
    r"\b(?:never|do\s+not|don't|avoid|forbid|do\s+not\s+ever)\s+(?:use|using|run|running)\s+`?(npm|pnpm|yarn|bun)`?\b",
    re.IGNORECASE,
)
_CONFLICT_PAIRS: tuple[tuple[str, str, re.Pattern[str], re.Pattern[str]], ...] = (
    (
        "full-test-suite",
        "warning",
        re.compile(r"\b(?:always|must)\s+run\s+(?:the\s+)?full\s+(?:test\s+)?suite\b", re.IGNORECASE),
        re.compile(r"\b(?:never|do\s+not|don't|avoid)\s+run(?:ning)?\s+(?:the\s+)?full\s+(?:test\s+)?suite\b", re.IGNORECASE),
    ),
    (
        "reformat-untouched",
        "warning",
        re.compile(r"\b(?:always|must)\s+(?:reformat|refactor)\s+(?:all|every|the\s+entire)\b", re.IGNORECASE),
        re.compile(r"\b(?:never|do\s+not|don't|avoid)\s+(?:reformat|refactor)(?:ing)?\s+(?:unrelated|untouched)\b", re.IGNORECASE),
    ),
    (
        "inline-comments",
        "warning",
        re.compile(r"\b(?:always|must)\s+(?:add|write)\s+(?:detailed\s+)?comments\s+(?:on|for)\s+every\b", re.IGNORECASE),
        re.compile(r"\b(?:never|do\s+not|don't|avoid)\s+(?:add|write|adding|writing)\s+comments\b", re.IGNORECASE),
    ),
    (
        "auto-git-push",
        "warning",
        re.compile(r"\b(?:always|must)\s+(?:auto[- ]?)?(?:commit\s+and\s+push|push\s+(?:changes|to\s+remote))\b", re.IGNORECASE),
        re.compile(r"\b(?:never|do\s+not|don't)\s+(?:auto[- ]?)?(?:push|git\s+push)\b", re.IGNORECASE),
    ),
)


@dataclass(frozen=True)
class LintRuleMeta:
    """Metadata describing an empirical agentmd lint rule."""

    rule_id: str
    name: str
    default_severity: str
    short_description: str
    help_text: str


LINT_RULES: tuple[LintRuleMeta, ...] = (
    LintRuleMeta(
        rule_id="AMD001",
        name="prompt-bloat",
        default_severity="warning",
        short_description="Instruction file exceeds empirical size budget (>3,000 chars warning, >6,000 chars error).",
        help_text="Excessive always-on prompt length increases input tokens and latency without accuracy gains. Run `agentmd prune` to remove dead-weight sections.",
    ),
    LintRuleMeta(
        rule_id="AMD002",
        name="checklist-tax",
        default_severity="warning",
        short_description="Exhaustive sequential checklist or line-by-line audit directive risks Checklist Tax.",
        help_text="Multi-step human checklists add +10% to +34% token/latency tax across model families. Replace with a concise 4-6 turn execution budget.",
    ),
    LintRuleMeta(
        rule_id="AMD003",
        name="generic-boilerplate",
        default_severity="warning",
        short_description="Generic LLM-known filler directive adds prompt tokens with zero behavioral lift.",
        help_text="Remove generic platitudes ('write clean code', 'follow best practices') and keep only repository-specific invariants and commands.",
    ),
    LintRuleMeta(
        rule_id="AMD004",
        name="stale-file-path",
        default_severity="warning",
        short_description="Backtick-quoted relative file or directory path does not exist in the repository.",
        help_text="Stale paths cause wasted agent search turns. Update or remove references to renamed/deleted paths.",
    ),
    LintRuleMeta(
        rule_id="AMD005",
        name="broken-command-ref",
        default_severity="warning",
        short_description="Referenced package.json script or Makefile target does not exist.",
        help_text="Broken verification/build commands waste turns on command errors. Align referenced scripts/targets with package.json or Makefile.",
    ),
    LintRuleMeta(
        rule_id="AMD006",
        name="cross-file-duplication",
        default_severity="warning",
        short_description="High-overlap duplicated section across multiple instruction files in the same repository.",
        help_text="Duplicating instructions across AGENTS.md/CLAUDE.md/.cursorrules causes drift and double prompt delivery. Keep one source of truth.",
    ),
    LintRuleMeta(
        rule_id="AMD007",
        name="missing-turn-budget",
        default_severity="info",
        short_description="Non-trivial instruction file (>=800 chars) lacks turn-budget or stop-when-green guardrails.",
        help_text="Adding a concise 4-6 turn batching and stop-when-green protocol cuts tokens by 19-50%. Inspect `agentmd pack --show turn-budget-core`.",
    ),
    LintRuleMeta(
        rule_id="AMD008",
        name="conflicting-directives",
        default_severity="error",
        short_description="Contradictory tool or workflow directives detected within or across instruction files.",
        help_text="Conflicting instructions (e.g., 'use pnpm' vs 'use npm') cause non-deterministic tool choices and wasted retry turns.",
    ),
)

_RULE_BY_ID: dict[str, LintRuleMeta] = {r.rule_id: r for r in LINT_RULES}


@dataclass(frozen=True)
class LintFinding:
    """Single lint finding with exact 1-based line number."""

    rule_id: str
    rule_name: str
    severity: str
    file: str
    line: int
    message: str
    suggestion: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _validate_candidate_file(repo_root: Path, candidate: Path, *, label: str) -> Path:
    """Strictly validate that candidate lies inside repo_root without symlink escapes or cycles."""
    root_resolved = repo_root.resolve()

    # Check lexical ancestors inside repo_root before resolving symlinks.
    try:
        rel_lexical = candidate.relative_to(root_resolved)
        if rel_lexical.parts:
            rel_posix = PurePosixPath(*rel_lexical.parts)
            if ".." not in rel_posix.parts:
                _assert_no_symlink_ancestors(
                    root_resolved,
                    rel_posix,
                    label=label,
                    include_leaf=False,
                )
    except ValueError:
        # Candidate is not lexically under root_resolved (e.g. contains '..' or external path).
        pass

    # Detect cyclic symlinks and verify target remains inside repo_root BEFORE is_file() checks.
    if candidate.is_symlink():
        _validate_symlink_within_root(root_resolved, candidate, label=label)
    else:
        # Probe strict resolution if any ancestor is a symlink/cycle.
        try:
            candidate.resolve(strict=True)
        except FileNotFoundError:
            pass
        except (RuntimeError, OSError) as exc:
            raise ValueError(f"Unresolvable or cyclic symlink for {label}: {exc}") from exc

    resolved = _assert_within_root(root_resolved, candidate, label=label)
    if not resolved.is_file():
        raise FileNotFoundError(f"Instruction file not found: {candidate}")
    return resolved


def discover_instruction_file_pairs(
    repo_path: Path,
    explicit_files: Sequence[str | Path] | None = None,
) -> list[tuple[Path, Path]]:
    """Auto-discover or validate explicit instruction files, returning (resolved_abs, lexical_path) pairs."""
    repo_root = repo_path.resolve()
    if not repo_root.is_dir():
        raise FileNotFoundError(f"Repository path does not exist or is not a directory: {repo_root}")

    if explicit_files:
        found: list[tuple[Path, Path]] = []
        seen: set[Path] = set()
        for raw in explicit_files:
            raw_path = Path(raw)
            cand = raw_path if raw_path.is_absolute() else (repo_root / raw_path)
            validated = _validate_candidate_file(
                repo_root,
                cand,
                label=f"explicit file {str(raw)!r}",
            )
            if validated not in seen:
                seen.add(validated)
                found.append((validated, cand))
        return found

    # Validate well-known instruction directories explicitly before os.walk so
    # broken or cyclic directory symlinks (which os.walk places in filenames)
    # fail cleanly with ValueError.
    for special_rel in (".cursor", ".cursor/rules", ".github"):
        special_path = repo_root / Path(*PurePosixPath(special_rel).parts)
        if special_path.is_symlink():
            _validate_symlink_within_root(
                repo_root,
                special_path,
                label=f"instruction directory {special_rel!r}",
            )
            raise ValueError(
                f"Symlink component disallowed in instruction directory: {special_rel!r}"
            )

    discovered: list[tuple[Path, Path]] = []
    seen_resolved: set[Path] = set()

    for dirpath, dirnames, filenames in os.walk(repo_root, topdown=True, followlinks=False):
        cur_dir = Path(dirpath)
        rel_dir = cur_dir.relative_to(repo_root)
        rel_parts = rel_dir.parts if rel_dir != Path(".") else ()

        kept_dirs: list[str] = []
        for dname in sorted(dirnames):
            if dname in _SKIP_DIRS:
                continue
            child_dir = cur_dir / dname
            if child_dir.is_symlink():
                # Validate symlinked instruction directories (.cursor, .github, rules) so escapes/cycles fail cleanly.
                if dname in {".cursor", ".github", "rules"} or ".cursor" in rel_parts or ".github" in rel_parts:
                    _validate_symlink_within_root(
                        repo_root,
                        child_dir,
                        label=f"instruction directory {(rel_dir / dname).as_posix()!r}",
                    )
                    raise ValueError(
                        f"Symlink component disallowed in instruction directory: {(rel_dir / dname).as_posix()!r}"
                    )
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            rel_posix = (rel_dir / fname).as_posix() if rel_parts else fname
            fpath = cur_dir / fname
            if fpath.is_symlink() and (
                fname in {".cursor", ".github"}
                or (fname == "rules" and rel_parts and rel_parts[-1] == ".cursor")
            ):
                _validate_symlink_within_root(
                    repo_root,
                    fpath,
                    label=f"instruction directory {rel_posix!r}",
                )
                raise ValueError(
                    f"Symlink component disallowed in instruction directory: {rel_posix!r}"
                )
            is_match = False
            if fname in _INSTRUCTION_BASENAMES:
                is_match = True
            elif fname == "copilot-instructions.md" and rel_parts and rel_parts[-1] == ".github":
                is_match = True
            elif fname.endswith(".mdc") and len(rel_parts) >= 2 and rel_parts[-2:] == (".cursor", "rules"):
                is_match = True

            if not is_match:
                continue

            rel_pure = validate_relative_path(rel_posix, label=f"instruction file {rel_posix!r}")
            _assert_no_symlink_ancestors(
                repo_root,
                rel_pure,
                label=f"instruction file {rel_posix!r}",
                include_leaf=False,
            )
            if fpath.is_symlink():
                _validate_symlink_within_root(
                    repo_root,
                    fpath,
                    label=f"instruction file {rel_posix!r}",
                )
            resolved = _assert_within_root(
                repo_root,
                fpath,
                label=f"instruction file {rel_posix!r}",
            )
            if not resolved.is_file():
                raise ValueError(f"Unreadable or broken instruction symlink: {rel_posix!r}")
            if resolved not in seen_resolved:
                seen_resolved.add(resolved)
                discovered.append((resolved, fpath))

    discovered.sort(
        key=lambda pair: (
            pair[0].relative_to(repo_root).as_posix(),
            pair[1].relative_to(repo_root).as_posix(),
        )
    )
    return discovered


def discover_instruction_files(
    repo_path: Path,
    explicit_files: Sequence[str | Path] | None = None,
) -> list[Path]:
    """Auto-discover or validate explicit instruction files safely inside repo_path."""
    return [
        resolved
        for resolved, _ in discover_instruction_file_pairs(
            repo_path,
            explicit_files=explicit_files,
        )
    ]


def strip_fenced_code_blocks_preserve_lines(text: str) -> tuple[str, list[bool]]:
    """Replace fenced code blocks (``` / ~~~) with blank lines while preserving 1-based line numbers."""
    lines = text.splitlines(keepends=True)
    out_lines: list[str] = []
    in_fence_mask: list[bool] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    for line in lines:
        stripped_nl = line.rstrip("\r\n")
        nl = line[len(stripped_nl) :]
        if not in_fence:
            m_open = _FENCE_OPEN_RE.match(stripped_nl)
            if m_open:
                marker = m_open.group(1)
                rest = stripped_nl[m_open.end() :]
                # CommonMark: backtick fence info string cannot contain backticks.
                if not (marker[0] == "`" and "`" in rest):
                    in_fence = True
                    fence_char = marker[0]
                    fence_len = len(marker)
                    out_lines.append(nl)
                    in_fence_mask.append(True)
                    continue
            out_lines.append(line)
            in_fence_mask.append(False)
        else:
            out_lines.append(nl)
            in_fence_mask.append(True)
            close_pat = re.compile(rf"^[ \t]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$")
            if close_pat.match(stripped_nl):
                in_fence = False
                fence_char = ""
                fence_len = 0

    return "".join(out_lines), in_fence_mask


def _section_start_lines(raw_text: str, sections: list[Any]) -> dict[str, int]:
    """Compute exact 1-based starting line number for each parsed MarkdownSection."""
    starts: dict[str, int] = {}
    cur_line = 1
    for sec in sections:
        starts[sec.slug] = cur_line
        cur_line += sec.content.count("\n")
    return starts


def _check_amd001_prompt_bloat(
    rel_path: str,
    raw_text: str,
    sections: list[Any],
    section_starts: dict[str, int],
) -> list[LintFinding]:
    chars = len(raw_text)
    if chars <= BLOAT_WARN_CHARS:
        return []
    severity = "error" if chars > BLOAT_ERROR_CHARS else "warning"
    est_tokens = max(1, round(chars / 4))
    heaviest = max(sections, key=lambda s: s.char_count) if sections else None
    heaviest_slug = heaviest.slug if heaviest else "document"
    heaviest_chars = heaviest.char_count if heaviest else chars
    line_no = section_starts.get(heaviest_slug, 1) if heaviest else 1

    threshold_label = f">{BLOAT_ERROR_CHARS:,}" if severity == "error" else f">{BLOAT_WARN_CHARS:,}"
    return [
        LintFinding(
            rule_id="AMD001",
            rule_name="prompt-bloat",
            severity=severity,
            file=rel_path,
            line=line_no,
            message=(
                f"File is {chars:,} chars (~{est_tokens:,} tokens, threshold {threshold_label}); "
                f"heaviest section is '{heaviest_slug}' ({heaviest_chars:,} chars)."
            ),
            suggestion="Trim bloated sections below 3,000 chars or run `agentmd prune` to causally cut dead weight.",
            details={
                "chars": chars,
                "est_tokens": est_tokens,
                "heaviest_section": heaviest_slug,
                "heaviest_chars": heaviest_chars,
            },
        )
    ]


def _check_amd002_checklist_tax(rel_path: str, masked_lines: list[str]) -> list[LintFinding]:
    findings: list[LintFinding] = []
    # Trigger A: high-signal exhaustive checklist phrases
    for idx, raw_line in enumerate(masked_lines, start=1):
        line = raw_line.strip()
        if not line:
            continue
        for phrase_label, pat in _CHECKLIST_PHRASES:
            m = pat.search(line)
            if m:
                findings.append(
                    LintFinding(
                        rule_id="AMD002",
                        rule_name="checklist-tax",
                        severity="warning",
                        file=rel_path,
                        line=idx,
                        message=f"Exhaustive checklist directive '{m.group(0)}' risks +10-34% Checklist Tax.",
                        suggestion="Replace exhaustive scan directives with targeted file reads and a single final verification run.",
                        details={"trigger": "phrase", "phrase": phrase_label, "match": m.group(0)},
                    )
                )
                break  # At most one phrase finding per line.

    # Trigger B: sequential >= 5-step audit/verification checklist block
    n = len(masked_lines)
    i = 0
    while i < n:
        if _LIST_ITEM_RE.match(masked_lines[i]):
            start_idx = i
            items: list[str] = []
            j = i
            while j < n:
                ln = masked_lines[j]
                if _LIST_ITEM_RE.match(ln):
                    items.append(ln.strip())
                    j += 1
                    continue
                # Allow indented continuation or single blank line between list items.
                if ln.strip() == "":
                    if j + 1 < n and _LIST_ITEM_RE.match(masked_lines[j + 1]):
                        j += 1
                        continue
                    break
                if ln.startswith(("  ", "\t")):
                    if items:
                        items[-1] += " " + ln.strip()
                    j += 1
                    continue
                break

            if len(items) >= 5:
                # Inspect up to 3 preceding non-blank lines plus the list items for checklist/audit semantics.
                context_lines: list[str] = []
                back = start_idx - 1
                while back >= 0 and len(context_lines) < 3:
                    stripped = masked_lines[back].strip()
                    if stripped:
                        context_lines.append(stripped)
                    back -= 1
                combined_context = " ".join(context_lines + items)
                if _CHECKLIST_CONTEXT_RE.search(combined_context):
                    findings.append(
                        LintFinding(
                            rule_id="AMD002",
                            rule_name="checklist-tax",
                            severity="warning",
                            file=rel_path,
                            line=start_idx + 1,
                            message=(
                                f"Sequential {len(items)}-step verification/audit checklist risks "
                                "Checklist Tax (+10-34% extra tokens/latency)."
                            ),
                            suggestion="Collapse multi-step checklists into a concise 4-6 turn budget (`agentmd pack --show turn-budget-core`).",
                            details={"trigger": "sequential_list", "steps": len(items)},
                        )
                    )
            i = j
        else:
            i += 1

    return findings


def _check_amd003_generic_boilerplate(rel_path: str, masked_lines: list[str]) -> list[LintFinding]:
    hits: list[tuple[int, str, str]] = []
    for idx, raw_line in enumerate(masked_lines, start=1):
        line = raw_line.strip()
        if not line:
            continue
        for label, pat in _BOILERPLATE_PATTERNS:
            m = pat.search(line)
            if m:
                hits.append((idx, label, m.group(0)))
                break

    if not hits:
        return []
    severity = "info" if len(hits) == 1 else "warning"
    return [
        LintFinding(
            rule_id="AMD003",
            rule_name="generic-boilerplate",
            severity=severity,
            file=rel_path,
            line=line_no,
            message=f"Generic LLM-known filler directive '{matched}' adds prompt tokens without repo-specific value.",
            suggestion="Delete generic coding platitudes and keep only concrete project invariants, paths, and test commands.",
            details={"phrase": label, "match": matched, "file_hits": len(hits)},
        )
        for line_no, label, matched in hits
    ]


def _looks_like_relative_repo_path(token: str, repo_root: Path) -> str | None:
    """Return normalized candidate relative path if token looks like a repo file/dir reference, else None."""
    cleaned = token.strip()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        return None
    if any(ch in cleaned for ch in "<>{}[]$*?|\"'\\=:@"):
        return None
    if "://" in cleaned or cleaned.startswith(("http:", "https:", "mailto:", "git+", "ssh:")):
        return None
    if cleaned.startswith(("-", "/", "~")):
        return None
    if "..." in cleaned or ".." in cleaned.split("/"):
        return None
    if _SEMVER_RE.match(cleaned):
        return None

    # Strip leading ./ for clean relative checks.
    norm = cleaned[2:] if cleaned.startswith("./") else cleaned
    if not norm or norm in {".", "/"}:
        return None
    # Strip trailing punctuation occasionally glued inside backticks.
    norm_no_slash = norm.rstrip("/")
    if not norm_no_slash:
        return None

    # Skip known generated/runtime output directories & files.
    for pref in _GENERATED_PREFIXES:
        if norm.startswith(pref) or norm_no_slash == pref.rstrip("/"):
            return None
    basename = norm_no_slash.rsplit("/", 1)[-1]
    for pat in _GENERATED_BASENAME_PATTERNS:
        if pat.search(basename):
            return None

    # Determine whether token has a known file extension or basename.
    suffix = Path(basename).suffix.lower()
    has_known_ext = suffix in _KNOWN_FILE_EXTENSIONS
    is_known_name = basename in _KNOWN_BASENAMES

    if "/" in norm:
        first_seg = norm.split("/", 1)[0]
        # Allow explicit ./foo/bar, trailing-slash dirs like foo/bar/, known extensions,
        # or paths rooted at an existing top-level directory or common code root.
        if (
            cleaned.startswith("./")
            or norm.endswith("/")
            or has_known_ext
            or is_known_name
            or first_seg in _COMMON_DIR_ROOTS
            or (repo_root / first_seg).is_dir()
        ):
            # Reject simple numeric fractions like 4/4 or 10/10.
            if all(seg.isdigit() for seg in norm_no_slash.split("/")):
                return None
            return norm_no_slash
        return None

    # Single-segment token (no '/'): only accept known filenames or unambiguous single-dot filenames
    # with known extensions (skip dotted Python/JS API paths like `test_app.TestFoo.test_bar` or `os.path`).
    if is_known_name:
        return norm_no_slash
    if has_known_ext and basename.count(".") == 1 and not basename.startswith("."):
        return norm_no_slash
    if has_known_ext and basename.startswith(".") and basename.count(".") == 1:
        # Dotfiles like `.env` are often optional/untracked; only check non-env known dotfiles if needed.
        if basename in {".env", ".env.local"}:
            return None
        return norm_no_slash
    return None


def _path_exists_safely(root: Path, rel_str: str) -> bool:
    try:
        rel = validate_relative_path(rel_str, label="referenced path")
    except ValueError:
        return True
    cand = root / Path(*rel.parts)
    try:
        _assert_within_root(root, cand, label="referenced path")
    except ValueError:
        return False
    return cand.exists()


def _check_amd004_stale_paths(
    rel_path: str,
    file_path: Path,
    repo_root: Path,
    masked_lines: list[str],
) -> list[LintFinding]:
    findings: list[LintFinding] = []
    seen_per_line: set[tuple[int, str]] = set()
    file_parent = file_path.parent

    for idx, raw_line in enumerate(masked_lines, start=1):
        for match in _INLINE_CODE_RE.finditer(raw_line):
            token = match.group(1)
            cand_rel = _looks_like_relative_repo_path(token, repo_root)
            if not cand_rel:
                continue
            key = (idx, cand_rel)
            if key in seen_per_line:
                continue
            seen_per_line.add(key)

            exists_in_repo = _path_exists_safely(repo_root, cand_rel)
            exists_rel_to_file = (
                file_parent != repo_root and _path_exists_safely(file_parent, cand_rel)
            )
            if not exists_in_repo and not exists_rel_to_file:
                findings.append(
                    LintFinding(
                        rule_id="AMD004",
                        rule_name="stale-file-path",
                        severity="warning",
                        file=rel_path,
                        line=idx,
                        message=f"Referenced path `{cand_rel}` does not exist in repository.",
                        suggestion="Update to the current relative path or remove the stale reference.",
                        details={"referenced_path": cand_rel},
                    )
                )
    return findings


def _validate_auxiliary_file(repo_root: Path, cand: Path, label: str) -> bool:
    """Validate an auxiliary repo metadata file (package.json / Makefile) before reading.

    Rejects symlinked ancestors, cyclic symlinks, and escaping symlinks with ValueError.
    Returns True only when cand exists and resolves to a regular file strictly inside repo_root.
    """
    if not (cand.is_symlink() or cand.exists()):
        return False
    root_resolved = repo_root.resolve()
    try:
        rel_lex = cand.relative_to(root_resolved)
    except ValueError:
        try:
            rel_lex = cand.relative_to(repo_root)
        except ValueError as exc:
            raise ValueError(
                f"Path escape violation for {label}: resolves outside root boundary"
            ) from exc
    rel_pure = validate_relative_path(rel_lex.as_posix(), label=label)
    _assert_no_symlink_ancestors(root_resolved, rel_pure, label=label, include_leaf=False)
    if cand.is_symlink():
        _validate_symlink_within_root(root_resolved, cand, label=label)
    resolved = _assert_within_root(root_resolved, cand, label=label)
    return resolved.is_file()


def _load_package_scripts(repo_root: Path, file_parent: Path) -> set[str] | None:
    scripts: set[str] = set()
    found_any = False
    candidates = [repo_root / "package.json"]
    if file_parent != repo_root:
        candidates.append(file_parent / "package.json")
    for pkg_path in candidates:
        if _validate_auxiliary_file(repo_root, pkg_path, label="package.json"):
            try:
                data = json.loads(pkg_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            if isinstance(data, dict) and isinstance(data.get("scripts"), dict):
                found_any = True
                for k in data["scripts"].keys():
                    if isinstance(k, str) and k.strip():
                        scripts.add(k.strip())
    return scripts if found_any else None


def _load_makefile_targets(repo_root: Path, file_parent: Path) -> set[str] | None:
    targets: set[str] = set()
    found_any = False
    candidates = [repo_root / "Makefile"]
    if file_parent != repo_root:
        candidates.append(file_parent / "Makefile")
    for mk_path in candidates:
        if _validate_auxiliary_file(repo_root, mk_path, label="Makefile"):
            try:
                content = mk_path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            found_any = True
            for ln in content.splitlines():
                if not ln or ln[0].isspace() or ln.lstrip().startswith("#"):
                    continue
                m = _MAKEFILE_DEF_RE.match(ln)
                if m:
                    for raw_t in m.group(1).split():
                        if raw_t in _MAKEFILE_SPECIAL_TARGETS or "%" in raw_t:
                            continue
                        targets.add(raw_t)
    return targets if found_any else None


def _check_amd005_broken_commands(
    rel_path: str,
    file_path: Path,
    repo_root: Path,
    masked_lines: list[str],
) -> list[LintFinding]:
    pkg_scripts = _load_package_scripts(repo_root, file_path.parent)
    mk_targets = _load_makefile_targets(repo_root, file_path.parent)
    if pkg_scripts is None and mk_targets is None:
        return []

    findings: list[LintFinding] = []
    seen: set[tuple[int, str, str]] = set()

    def _record_missing_script(line_no: int, tool: str, script: str) -> None:
        assert pkg_scripts is not None
        script = script.strip().rstrip(".,;:")
        if not script or script.startswith("-") or script in pkg_scripts:
            return
        key = (line_no, "package.json", script)
        if key in seen:
            return
        seen.add(key)
        avail = ", ".join(sorted(pkg_scripts)[:6]) or "(none)"
        findings.append(
            LintFinding(
                rule_id="AMD005",
                rule_name="broken-command-ref",
                severity="warning",
                file=rel_path,
                line=line_no,
                message=f"Command `{tool} {script}` references script '{script}' missing from package.json.",
                suggestion=f"Use an existing package.json script ({avail}) or add '{script}' to package.json.",
                details={"source": "package.json", "command": f"{tool} {script}", "script": script},
            )
        )

    for idx, raw_line in enumerate(masked_lines, start=1):
        inline_spans = [m.group(1) for m in _INLINE_CODE_RE.finditer(raw_line)]

        if pkg_scripts is not None:
            # Explicit `<pm> run <script>` matches both prose and inline code spans.
            for tool, regex in (
                ("npm run", _NPM_SCRIPT_RE),
                ("pnpm run", _PNPM_RUN_SCRIPT_RE),
                ("yarn run", _YARN_RUN_SCRIPT_RE),
                ("bun run", _BUN_SCRIPT_RE),
            ):
                for m in regex.finditer(raw_line):
                    _record_missing_script(idx, tool, m.group(1).strip())

            # Bare `pnpm <script>` and `yarn <script>` match only inside inline backtick code spans
            # to prevent prose false positives like "Always use pnpm for packages".
            for span in inline_spans:
                for tool, regex, builtins in (
                    ("pnpm", _PNPM_BARE_SCRIPT_RE, _PNPM_BUILTINS),
                    ("yarn", _YARN_BARE_SCRIPT_RE, _YARN_BUILTINS),
                ):
                    for m in regex.finditer(span):
                        script = m.group(1).strip()
                        if script in builtins:
                            continue
                        _record_missing_script(idx, tool, script)

        if mk_targets is not None:
            # Restrict `make <target>` to inline backtick code spans so prose like "make sure tests pass"
            # never triggers false-positive AMD005 findings.
            for span in inline_spans:
                for m in _MAKE_TARGET_RE.finditer(span):
                    target = m.group(1).strip().rstrip(".,;:")
                    if not target or target.startswith("-") or "=" in target:
                        continue
                    if target not in mk_targets:
                        key = (idx, "Makefile", target)
                        if key in seen:
                            continue
                        seen.add(key)
                        avail = ", ".join(sorted(mk_targets)[:6]) or "(none)"
                        findings.append(
                            LintFinding(
                                rule_id="AMD005",
                                rule_name="broken-command-ref",
                                severity="warning",
                                file=rel_path,
                                line=idx,
                                message=f"Command `make {target}` references target '{target}' missing from Makefile.",
                                suggestion=f"Use an existing Makefile target ({avail}) or add target '{target}'.",
                                details={"source": "Makefile", "command": f"make {target}", "target": target},
                            )
                        )

    return findings


def _normalized_words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{2,}", text.lower()))


def _check_amd006_cross_file_duplication(
    file_records: list[dict[str, Any]],
) -> list[LintFinding]:
    if len(file_records) < 2:
        return []

    findings: list[LintFinding] = []
    # Build candidate blocks per file (sections outside fences with enough text).
    blocks_by_file: list[list[dict[str, Any]]] = []
    for rec in file_records:
        masked_sections = parse_markdown_sections(rec["masked_text"])
        sec_starts = _section_start_lines(rec["masked_text"], masked_sections)
        blocks: list[dict[str, Any]] = []
        for sec in masked_sections:
            stripped = sec.content.strip()
            if len(stripped) < DUPLICATION_MIN_CHARS:
                continue
            words = _normalized_words(stripped)
            if len(words) < DUPLICATION_MIN_WORDS:
                continue
            blocks.append(
                {
                    "file": rec["rel_path"],
                    "slug": sec.slug,
                    "line": sec_starts.get(sec.slug, 1),
                    "words": words,
                }
            )
        blocks_by_file.append(blocks)

    reported_pairs: set[tuple[str, str, str, str]] = set()
    for i in range(len(blocks_by_file)):
        for j in range(i + 1, len(blocks_by_file)):
            for ba in blocks_by_file[i]:
                for bb in blocks_by_file[j]:
                    inter = len(ba["words"] & bb["words"])
                    union = len(ba["words"] | bb["words"])
                    if union == 0:
                        continue
                    jaccard = inter / union
                    if jaccard >= DUPLICATION_JACCARD_THRESHOLD:
                        pair_key = (ba["file"], ba["slug"], bb["file"], bb["slug"])
                        if pair_key in reported_pairs:
                            continue
                        reported_pairs.add(pair_key)
                        pct = int(round(jaccard * 100))
                        findings.append(
                            LintFinding(
                                rule_id="AMD006",
                                rule_name="cross-file-duplication",
                                severity="warning",
                                file=bb["file"],
                                line=bb["line"],
                                message=(
                                    f"Section '{bb['slug']}' duplicates '{ba['file']}:{ba['line']}' "
                                    f"('{ba['slug']}', {pct}% token overlap) — risks 2x prompt delivery and drift."
                                ),
                                suggestion="Consolidate shared instructions into a single canonical file and keep peer files minimal.",
                                details={
                                    "other_file": ba["file"],
                                    "other_line": ba["line"],
                                    "other_section": ba["slug"],
                                    "jaccard": round(jaccard, 3),
                                },
                            )
                        )
    return findings


def _check_amd007_missing_turn_budget(
    rel_path: str,
    raw_text: str,
    masked_text: str,
) -> list[LintFinding]:
    if len(raw_text) < TURN_BUDGET_MIN_CHARS:
        return []
    if _TURN_BUDGET_RE.search(masked_text):
        return []
    return [
        LintFinding(
            rule_id="AMD007",
            rule_name="missing-turn-budget",
            severity="info",
            file=rel_path,
            line=1,
            message=(
                f"Non-trivial file ({len(raw_text):,} chars) lacks turn-budget, "
                "batched-edit, or stop-when-green guardrails."
            ),
            suggestion="Run `agentmd pack --show turn-budget-core` and adopt a concise 4-6 turn protocol.",
            details={"chars": len(raw_text)},
        )
    ]


def _check_amd008_conflicting_directives(
    file_records: list[dict[str, Any]],
) -> list[LintFinding]:
    findings: list[LintFinding] = []
    pm_pos: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
    pm_neg: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
    pair_pos: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
    pair_neg: dict[str, list[tuple[str, int, str]]] = defaultdict(list)

    for rec in file_records:
        rel_path = rec["rel_path"]
        for idx, raw_line in enumerate(rec["masked_lines"], start=1):
            line = raw_line.strip()
            if not line:
                continue

            neg_spans: list[tuple[int, int]] = []
            for m_neg in _PM_NEGATIVE_RE.finditer(line):
                pm = m_neg.group(1).lower()
                pm_neg[pm].append((rel_path, idx, m_neg.group(0)))
                neg_spans.append(m_neg.span())

            for m_pos in _PM_POSITIVE_RE.finditer(line):
                # Skip matches overlapping an explicit negative directive on the same line.
                if any(ns <= m_pos.start() < ne or ns < m_pos.end() <= ne for ns, ne in neg_spans):
                    continue
                pm = m_pos.group(1).lower()
                pm_pos[pm].append((rel_path, idx, m_pos.group(0)))

            for key, _sev, pat_pos, pat_neg in _CONFLICT_PAIRS:
                m_n = pat_neg.search(line)
                if m_n:
                    pair_neg[key].append((rel_path, idx, m_n.group(0)))
                    continue
                m_p = pat_pos.search(line)
                if m_p:
                    pair_pos[key].append((rel_path, idx, m_p.group(0)))

    # 1. Conflicting positive package managers (e.g., use pnpm vs use npm)
    if len(pm_pos) >= 2:
        ordered_pms = sorted(pm_pos.keys(), key=lambda k: (pm_pos[k][0][0], pm_pos[k][0][1]))
        first_pm = ordered_pms[0]
        first_file, first_line, first_txt = pm_pos[first_pm][0]
        for other_pm in ordered_pms[1:]:
            other_file, other_line, other_txt = pm_pos[other_pm][0]
            findings.append(
                LintFinding(
                    rule_id="AMD008",
                    rule_name="conflicting-directives",
                    severity="error",
                    file=other_file,
                    line=other_line,
                    message=(
                        f"Conflicting package-manager directive '{other_txt}' contradicts "
                        f"'{first_txt}' at {first_file}:{first_line}."
                    ),
                    suggestion="Standardize on a single package manager across all instruction files.",
                    details={
                        "category": "package_manager",
                        "first": {"file": first_file, "line": first_line, "manager": first_pm},
                        "second": {"file": other_file, "line": other_line, "manager": other_pm},
                    },
                )
            )

    # 2. Same package manager both required and forbidden (e.g., 'use npm' vs 'never use npm')
    for pm in sorted(set(pm_pos.keys()) & set(pm_neg.keys())):
        f1, l1, t1 = pm_pos[pm][0]
        f2, l2, t2 = pm_neg[pm][0]
        target_f, target_l = (f2, l2) if (f2, l2) >= (f1, l1) else (f1, l1)
        other_f, other_l = (f1, l1) if (target_f, target_l) == (f2, l2) else (f2, l2)
        findings.append(
            LintFinding(
                rule_id="AMD008",
                rule_name="conflicting-directives",
                severity="error",
                file=target_f,
                line=target_l,
                message=(
                    f"Contradictory directives for '{pm}': '{t1}' ({f1}:{l1}) vs '{t2}' ({f2}:{l2})."
                ),
                suggestion=f"Resolve whether '{pm}' is required or forbidden and remove the conflicting rule.",
                details={
                    "category": "package_manager_negation",
                    "manager": pm,
                    "other_file": other_f,
                    "other_line": other_l,
                },
            )
        )

    # 3. Opposing workflow imperatives
    for key, sev, _pat_pos, _pat_neg in _CONFLICT_PAIRS:
        if pair_pos.get(key) and pair_neg.get(key):
            f1, l1, t1 = pair_pos[key][0]
            f2, l2, t2 = pair_neg[key][0]
            target_f, target_l = (f2, l2) if (f2, l2) >= (f1, l1) else (f1, l1)
            findings.append(
                LintFinding(
                    rule_id="AMD008",
                    rule_name="conflicting-directives",
                    severity=sev,
                    file=target_f,
                    line=target_l,
                    message=(
                        f"Conflicting workflow directive ({key}): '{t1}' ({f1}:{l1}) vs '{t2}' ({f2}:{l2})."
                    ),
                    suggestion="Keep a single unambiguous policy and remove the contradicting rule.",
                    details={"category": key, "first": f"{f1}:{l1}", "second": f"{f2}:{l2}"},
                )
            )

    return findings


def _compute_health_summary(
    findings: list[LintFinding],
    *,
    files_scanned: int,
    total_chars: int,
) -> dict[str, Any]:
    """Deterministic per-rule capped health score (0-100), grade, and tax risk."""
    per_rule_deduction: dict[str, int] = defaultdict(int)
    per_rule_max_sev: dict[str, str] = {}
    sev_rank = {"info": 1, "warning": 2, "error": 3}

    counts = {"error": 0, "warning": 0, "info": 0}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
        weight = SEVERITY_WEIGHTS.get(f.severity, 0)
        cur_max = per_rule_max_sev.get(f.rule_id)
        if cur_max is None or sev_rank.get(f.severity, 0) > sev_rank.get(cur_max, 0):
            per_rule_max_sev[f.rule_id] = f.severity
        cap = RULE_DEDUCTION_CAPS[per_rule_max_sev[f.rule_id]]
        per_rule_deduction[f.rule_id] = min(cap, per_rule_deduction[f.rule_id] + weight)

    total_deduction = sum(per_rule_deduction.values())
    score = max(0, min(100, 100 - total_deduction))

    if score >= 90:
        grade = "A"
    elif score >= 80:
        grade = "B"
    elif score >= 70:
        grade = "C"
    elif score >= 55:
        grade = "D"
    else:
        grade = "F"

    amd002_hits = sum(1 for f in findings if f.rule_id == "AMD002")
    has_bloat_err = any(f.rule_id == "AMD001" and f.severity == "error" for f in findings)
    has_tax_warn = any(f.rule_id in {"AMD001", "AMD002", "AMD006"} for f in findings)

    if score < 65 or has_bloat_err or amd002_hits >= 2 or total_chars > BLOAT_ERROR_CHARS:
        tax_risk = "HIGH"
    elif score < 85 or has_tax_warn:
        tax_risk = "MEDIUM"
    else:
        tax_risk = "LOW"

    return {
        "files_scanned": files_scanned,
        "total_chars": total_chars,
        "est_tokens": round(total_chars / 4) if total_chars > 0 else 0,
        "score": score,
        "grade": grade,
        "estimated_tax_risk": tax_risk,
        "counts": {
            "error": counts["error"],
            "warning": counts["warning"],
            "info": counts["info"],
            "total": len(findings),
        },
        "deductions_by_rule": dict(sorted(per_rule_deduction.items())),
        "score_formula": "100 - sum_per_rule(min(cap, count * weight)); weights: error=-15 (cap 30), warning=-7 (cap 21), info=-2 (cap 6)",
    }


def lint_repository(
    repo_path: Path,
    *,
    files: Sequence[str | Path] | None = None,
) -> dict[str, Any]:
    """Run all 8 static lint rules across discovered or explicit instruction files."""
    started = time.perf_counter()
    repo_root = repo_path.resolve()
    discovered = discover_instruction_files(repo_root, explicit_files=files)

    file_records: list[dict[str, Any]] = []
    file_summaries: list[dict[str, Any]] = []
    findings: list[LintFinding] = []
    total_chars = 0

    for fpath in discovered:
        rel_path = fpath.relative_to(repo_root).as_posix()
        raw_text = fpath.read_text(encoding="utf-8")
        total_chars += len(raw_text)
        masked_text, _ = strip_fenced_code_blocks_preserve_lines(raw_text)
        masked_lines = masked_text.splitlines()
        sections = parse_markdown_sections(raw_text)
        sec_starts = _section_start_lines(raw_text, sections)

        file_records.append(
            {
                "path": fpath,
                "rel_path": rel_path,
                "raw_text": raw_text,
                "masked_text": masked_text,
                "masked_lines": masked_lines,
                "sections": sections,
                "section_starts": sec_starts,
            }
        )
        file_summaries.append(
            {
                "path": rel_path,
                "chars": len(raw_text),
                "est_tokens": max(1, round(len(raw_text) / 4)) if raw_text else 0,
                "sections": [
                    {
                        "slug": s.slug,
                        "heading": s.heading,
                        "chars": s.char_count,
                        "line": sec_starts.get(s.slug, 1),
                    }
                    for s in sections
                ],
            }
        )

        findings.extend(_check_amd001_prompt_bloat(rel_path, raw_text, sections, sec_starts))
        findings.extend(_check_amd002_checklist_tax(rel_path, masked_lines))
        findings.extend(_check_amd003_generic_boilerplate(rel_path, masked_lines))
        findings.extend(_check_amd004_stale_paths(rel_path, fpath, repo_root, masked_lines))
        findings.extend(_check_amd005_broken_commands(rel_path, fpath, repo_root, masked_lines))
        findings.extend(_check_amd007_missing_turn_budget(rel_path, raw_text, masked_text))

    findings.extend(_check_amd006_cross_file_duplication(file_records))
    findings.extend(_check_amd008_conflicting_directives(file_records))

    sev_order = {"error": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda f: (f.file, sev_order.get(f.severity, 9), f.line, f.rule_id))

    summary = _compute_health_summary(
        findings,
        files_scanned=len(discovered),
        total_chars=total_chars,
    )
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)

    return {
        "schema_version": LINT_SCHEMA_VERSION,
        "tool": "agentmd",
        "version": __version__,
        "repo_name": repo_root.name,
        "elapsed_ms": elapsed_ms,
        "summary": summary,
        "files": file_summaries,
        "findings": [f.to_dict() for f in findings],
    }


def lint_single_content(
    repo_path: Path,
    rel_path: str,
    raw_text: str,
) -> dict[str, Any]:
    """Run all single-file static lint rules on in-memory content without touching disk."""
    started = time.perf_counter()
    repo_root = repo_path.resolve()
    rel_pure = validate_relative_path(rel_path, label=f"instruction file {rel_path!r}")
    norm_rel = rel_pure.as_posix()
    virtual_file_path = repo_root / Path(*rel_pure.parts)

    masked_text, _ = strip_fenced_code_blocks_preserve_lines(raw_text)
    masked_lines = masked_text.splitlines()
    sections = parse_markdown_sections(raw_text)
    sec_starts = _section_start_lines(raw_text, sections)

    file_records = [
        {
            "path": virtual_file_path,
            "rel_path": norm_rel,
            "raw_text": raw_text,
            "masked_text": masked_text,
            "masked_lines": masked_lines,
            "sections": sections,
            "section_starts": sec_starts,
        }
    ]
    file_summaries = [
        {
            "path": norm_rel,
            "chars": len(raw_text),
            "est_tokens": max(1, round(len(raw_text) / 4)) if raw_text else 0,
            "sections": [
                {
                    "slug": s.slug,
                    "heading": s.heading,
                    "chars": s.char_count,
                    "line": sec_starts.get(s.slug, 1),
                }
                for s in sections
            ],
        }
    ]

    findings: list[LintFinding] = []
    findings.extend(_check_amd001_prompt_bloat(norm_rel, raw_text, sections, sec_starts))
    findings.extend(_check_amd002_checklist_tax(norm_rel, masked_lines))
    findings.extend(_check_amd003_generic_boilerplate(norm_rel, masked_lines))
    findings.extend(_check_amd004_stale_paths(norm_rel, virtual_file_path, repo_root, masked_lines))
    findings.extend(_check_amd005_broken_commands(norm_rel, virtual_file_path, repo_root, masked_lines))
    findings.extend(_check_amd007_missing_turn_budget(norm_rel, raw_text, masked_text))
    findings.extend(_check_amd008_conflicting_directives(file_records))

    sev_order = {"error": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda f: (f.file, sev_order.get(f.severity, 9), f.line, f.rule_id))

    summary = _compute_health_summary(
        findings,
        files_scanned=1,
        total_chars=len(raw_text),
    )
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)

    return {
        "schema_version": LINT_SCHEMA_VERSION,
        "tool": "agentmd",
        "version": __version__,
        "repo_name": repo_root.name,
        "elapsed_ms": elapsed_ms,
        "summary": summary,
        "files": file_summaries,
        "findings": [f.to_dict() for f in findings],
    }


def should_fail_lint(report: dict[str, Any], fail_on: str) -> bool:
    """Evaluate --fail-on threshold ('none', 'warn'/'warning', 'error')."""
    norm = (fail_on or "none").strip().lower()
    if norm == "none":
        return False
    counts = report["summary"]["counts"]
    if norm == "error":
        return int(counts.get("error", 0)) > 0
    if norm in {"warning", "warn"}:
        return (int(counts.get("error", 0)) + int(counts.get("warning", 0))) > 0
    raise ValueError(f"Invalid --fail-on value: {fail_on!r}; expected none|warn|warning|error")


def format_lint_text(report: dict[str, Any]) -> str:
    """Render crisp terminal summary with Unicode bars and grouped file:line findings."""
    s = report["summary"]
    counts = s["counts"]
    n_files = int(s["files_scanned"])
    file_word = "file" if n_files == 1 else "files"

    lines = [
        f"agentmd lint | {n_files} {file_word} · {s['total_chars']:,} chars (~{s['est_tokens']:,} tok) | {report['elapsed_ms']:.1f}ms",
    ]
    if n_files == 0:
        lines.append("Health: N/A (no instruction files discovered: AGENTS.md, CLAUDE.md, GEMINI.md, .cursorrules, .cursor/rules/*.mdc, .github/copilot-instructions.md)")
        lines.append("Next: run `agentmd pack --export turn-budget-agents --out AGENTS.md` or `agentmd mine --repo .`.")
        return "\n".join(lines)

    bar = render_unicode_bar(s["score"], 100.0, width=20)
    lines.append(
        f"Health: {s['score']}/100 ({s['grade']})  {bar}  Tax Risk: {s['estimated_tax_risk']}"
    )

    # Top sections per file (up to 4 largest per file, up to 3 files displayed)
    shown_sections = False
    for fmeta in report["files"][:3]:
        secs = sorted(fmeta.get("sections") or [], key=lambda x: x["chars"], reverse=True)[:4]
        if not secs:
            continue
        if not shown_sections:
            lines.append("")
            shown_sections = True
        max_sec = max(sec["chars"] for sec in secs) or 1
        lines.append(f"  Sections ({fmeta['path']} · {fmeta['chars']:,} chars)")
        for sec in secs:
            sbar = render_unicode_bar(sec["chars"], max_sec, width=16)
            lines.append(f"    {sec['slug'][:30]:<30}  {sbar}  {sec['chars']:>5,} chars")

    findings = report.get("findings") or []
    lines.append("")
    if not findings:
        lines.append("  Findings: 0 issues — clean instruction setup.")
    else:
        lines.append(
            f"  Findings ({counts['total']}: {counts['error']} error, {counts['warning']} warning, {counts['info']} info)"
        )
        by_file: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in findings:
            by_file[item["file"]].append(item)
        sev_tag = {"error": "ERROR", "warning": "WARN ", "info": "INFO "}
        for fpath, items in by_file.items():
            lines.append(f"    {fpath}")
            for item in items:
                tag = sev_tag.get(item["severity"], item["severity"].upper()[:5])
                lines.append(
                    f"      L{item['line']:<4} [{tag}] {item['rule_id']} ({item['rule_name']})  {item['message']}"
                )

    lines.append("")
    if counts["error"] > 0 or counts["warning"] > 0:
        lines.append(
            "Next: run `agentmd mine --repo .` to build verified regression tasks, then `agentmd prune` to cut bloat & Checklist Tax."
        )
    else:
        lines.append(
            "Next: run `agentmd mine --repo .` to benchmark with real git tasks or `agentmd pack --show turn-budget-core`."
        )
    return "\n".join(lines)


def format_lint_markdown(report: dict[str, Any]) -> str:
    """Render PR-comment-ready Markdown report for `agentmd lint`."""
    s = report["summary"]
    counts = s["counts"]
    n_files = int(s["files_scanned"])

    lines = [
        f"## `agentmd lint` Report — Health **{s['score']}/100 ({s['grade']})** · Tax Risk: **{s['estimated_tax_risk']}**",
        "",
    ]
    if n_files == 0:
        lines.append(
            "> No agent instruction files discovered (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursorrules`, `.cursor/rules/*.mdc`, `.github/copilot-instructions.md`)."
        )
        lines.append("")
        lines.append("Suggested next step: `agentmd pack --export turn-budget-agents --out AGENTS.md`")
        return "\n".join(lines) + "\n"

    if counts["error"] > 0:
        callout = f"> **Action required:** {counts['error']} error(s) and {counts['warning']} warning(s) detected across {n_files} instruction file(s)."
    elif counts["warning"] > 0:
        callout = f"> **Heads up:** {counts['warning']} warning(s) and {counts['info']} info note(s) detected across {n_files} instruction file(s)."
    else:
        callout = f"> **Clean:** 0 errors or warnings across {n_files} instruction file(s) ({s['total_chars']:,} chars, ~{s['est_tokens']:,} tokens)."
    lines.extend(
        [
            callout,
            "",
            "| Metric | Value |",
            "| --- | ---: |",
            f"| Files scanned | {n_files} |",
            f"| Total size | {s['total_chars']:,} chars (~{s['est_tokens']:,} tokens) |",
            f"| Health score | {s['score']}/100 ({s['grade']}) |",
            f"| Estimated tax risk | {s['estimated_tax_risk']} |",
            f"| Findings | {counts['error']} error · {counts['warning']} warning · {counts['info']} info |",
            f"| Elapsed | {report['elapsed_ms']:.1f} ms |",
            "",
        ]
    )

    findings = report.get("findings") or []
    if findings:
        lines.append(f"<details open>")
        lines.append(f"<summary>Findings ({len(findings)})</summary>")
        lines.append("")
        lines.append("| Location | Severity | Rule | Message | Fix |")
        lines.append("| --- | :---: | --- | --- | --- |")
        for item in findings:
            msg = str(item["message"]).replace("|", "\\|")
            sug = str(item["suggestion"]).replace("|", "\\|")
            lines.append(
                f"| `{item['file']}:{item['line']}` | `{item['severity']}` | `{item['rule_id']}` ({item['rule_name']}) | {msg} | {sug} |"
            )
        lines.append("")
        lines.append("</details>")
    else:
        lines.append("No findings reported.")

    lines.extend(
        [
            "",
            f"<sub>Score formula: {s['score_formula']}</sub>",
        ]
    )
    return "\n".join(lines) + "\n"


def format_lint_json(report: dict[str, Any]) -> str:
    """Render structured Schema 1.0 JSON report."""
    return json.dumps(report, indent=2) + "\n"


def format_lint_sarif(report: dict[str, Any]) -> str:
    """Render valid SARIF 2.1.0 JSON output for GitHub Code Scanning / IDE diagnostics."""
    sarif_level = {"error": "error", "warning": "warning", "info": "note"}
    rules_payload = [
        {
            "id": meta.rule_id,
            "name": meta.name,
            "shortDescription": {"text": meta.short_description},
            "help": {"text": meta.help_text},
            "defaultConfiguration": {
                "level": sarif_level.get(meta.default_severity, "warning")
            },
        }
        for meta in LINT_RULES
    ]
    results_payload = [
        {
            "ruleId": item["rule_id"],
            "level": sarif_level.get(item["severity"], "warning"),
            "message": {"text": f"{item['message']} {item['suggestion']}".strip()},
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": item["file"]},
                        "region": {"startLine": max(1, int(item["line"]))},
                    }
                }
            ],
        }
        for item in (report.get("findings") or [])
    ]

    sarif_doc = {
        "$schema": SARIF_SCHEMA_URL,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "agentmd",
                        "version": __version__,
                        "informationUri": TOOL_INFO_URI,
                        "rules": rules_payload,
                    }
                },
                "results": results_payload,
            }
        ],
    }
    return json.dumps(sarif_doc, indent=2) + "\n"


def _escape_github_property(value: str) -> str:
    """Escape GitHub Actions workflow command property values (file, title)."""
    return (
        value.replace("%", "%25")
        .replace("\r", "%0D")
        .replace("\n", "%0A")
        .replace(":", "%3A")
        .replace(",", "%2C")
    )


def _escape_github_message(value: str) -> str:
    """Escape GitHub Actions workflow command message body."""
    return (
        value.replace("%", "%25")
        .replace("\r", "%0D")
        .replace("\n", "%0A")
    )


_WIN_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")


def _safe_github_rel_path(raw_file: str) -> str:
    """Ensure GitHub annotation file paths are safe POSIX relative paths without host leakage."""
    normalized = str(raw_file or "").replace("\\", "/")
    normalized = _WIN_DRIVE_PREFIX_RE.sub("", normalized).lstrip("/")
    parts = [p for p in PurePosixPath(normalized).parts if p not in {"", ".", "..", "/"}]
    return "/".join(parts) if parts else "AGENTS.md"


def format_lint_github(report: dict[str, Any]) -> str:
    """Render GitHub Actions workflow commands (`::error`, `::warning`, `::notice`)."""
    sev_map = {
        "error": "error",
        "high": "error",
        "warning": "warning",
        "warn": "warning",
        "medium": "warning",
        "info": "notice",
        "low": "notice",
    }
    lines: list[str] = []
    for item in report.get("findings") or []:
        raw_sev = str(item.get("severity") or "warning").strip().lower()
        cmd = sev_map.get(raw_sev, "warning")
        rel_file = _safe_github_rel_path(str(item.get("file") or ""))
        line_no = max(1, int(item.get("line") or 1))
        rule_id = str(item.get("rule_id") or "")
        rule_name = str(item.get("rule_name") or "")
        title = f"{rule_id} ({rule_name})" if rule_name else rule_id
        msg_raw = f"{item.get('message', '')} {item.get('suggestion', '')}".strip()

        esc_file = _escape_github_property(rel_file)
        esc_title = _escape_github_property(title)
        esc_msg = _escape_github_message(msg_raw)
        lines.append(f"::{cmd} file={esc_file},line={line_no},title={esc_title}::{esc_msg}")
    return ("\n".join(lines) + "\n") if lines else ""


def render_lint_output(report: dict[str, Any], fmt: str) -> str:
    """Dispatch lint report rendering by format ('text', 'markdown', 'json', 'sarif', 'github')."""
    if fmt == "text":
        return format_lint_text(report)
    if fmt == "markdown":
        return format_lint_markdown(report)
    if fmt == "json":
        return format_lint_json(report)
    if fmt == "sarif":
        return format_lint_sarif(report)
    if fmt == "github":
        return format_lint_github(report)
    raise ValueError(f"Unsupported lint format: {fmt!r}; expected text|markdown|json|sarif|github")
