"""Reference implementation: spec-strict .gitignore tree matcher."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class _Rule:
    base_dir: str  # "" for root, or "a/b"
    negated: bool
    dir_only: bool
    anchored: bool
    regex: re.Pattern[str]


def _strip_unescaped_trailing_spaces(line: str) -> str:
    end = len(line)
    while end > 0 and line[end - 1] == " ":
        # Count preceding backslashes
        bs = 0
        j = end - 2
        while j >= 0 and line[j] == "\\":
            bs += 1
            j -= 1
        if bs % 2 == 1:
            break
        end -= 1
    return line[:end]


def _glob_to_regex(pattern: str, *, anchored: bool) -> re.Pattern[str]:
    """Translate a gitignore glob pattern into a compiled regular expression."""
    out: list[str] = []
    if anchored:
        out.append(r"^")
    else:
        out.append(r"(?:^|/)")

    i = 0
    n = len(pattern)
    while i < n:
        if pattern[i] == "\\":
            if i + 1 < n:
                out.append(re.escape(pattern[i + 1]))
                i += 2
                continue
            out.append(re.escape("\\"))
            i += 1
            continue

        # Handle double-star segments
        if pattern[i : i + 3] == "**/":
            out.append(r"(?:.+/)?")
            i += 3
            continue
        if pattern[i:] == "/**":
            out.append(r"/.+")
            i = n
            continue
        if pattern[i : i + 4] == "/**/":
            out.append(r"/(?:.+/)?")
            i += 4
            continue
        if pattern[i : i + 2] == "**":
            out.append(r".*")
            i += 2
            continue

        ch = pattern[i]
        if ch == "*":
            out.append(r"[^/]*")
            i += 1
        elif ch == "?":
            out.append(r"[^/]")
            i += 1
        elif ch == "[":
            j = i + 1
            if j < n and pattern[j] in ("!", "^"):
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                if pattern[j] == "\\" and j + 1 < n:
                    j += 2
                else:
                    j += 1
            if j >= n:
                out.append(r"\[")
                i += 1
            else:
                inner = pattern[i + 1 : j]
                if inner.startswith("!"):
                    inner = "^" + inner[1:]
                # Ensure '/' is never matched by a character class
                if inner.startswith("^"):
                    out.append(f"[{inner}/]")
                else:
                    out.append(f"(?!/)([{inner}])")
                i = j + 1
        else:
            out.append(re.escape(ch))
            i += 1

    out.append(r"$")
    return re.compile("".join(out))


def _compile_rule(base_dir: str, raw_line: str) -> _Rule | None:
    line = raw_line.rstrip("\r\n")
    if not line:
        return None
    line = _strip_unescaped_trailing_spaces(line)
    if not line:
        return None
    if line.startswith("#"):
        return None

    negated = False
    if line.startswith("!"):
        negated = True
        line = line[1:]
        if not line:
            return None

    dir_only = False
    if line.endswith("/") and not line.endswith(r"\/"):
        dir_only = True
        line = line[:-1]
        if not line:
            return None

    # Check anchoring: any '/' remaining in the pattern (not counting trailing '/' already stripped)
    # Leading '**/' is special: matches at any depth under base_dir, still relative to base_dir.
    if line.startswith("/"):
        anchored = True
        line = line[1:]
    elif "/" in line:
        anchored = True
    else:
        anchored = False

    regex = _glob_to_regex(line, anchored=anchored)
    return _Rule(
        base_dir=base_dir,
        negated=negated,
        dir_only=dir_only,
        anchored=anchored,
        regex=regex,
    )


def _normalize_dir(path_str: str) -> str:
    s = path_str.replace("\\", "/").strip("/")
    if s in ("", "."):
        return ""
    return s


def _normalize_rel(rel_path: str) -> str:
    s = rel_path.replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s.strip("/")


class GitignoreMatcher:
    def __init__(self, rules_by_dir: dict[str, list[str]]) -> None:
        self._compiled: dict[str, list[_Rule]] = {}
        for raw_dir, lines in rules_by_dir.items():
            norm_dir = _normalize_dir(raw_dir)
            compiled_list: list[_Rule] = []
            for ln in lines:
                rule = _compile_rule(norm_dir, ln)
                if rule is not None:
                    compiled_list.append(rule)
            self._compiled[norm_dir] = compiled_list

    @classmethod
    def from_directory(cls, root: Path) -> GitignoreMatcher:
        root_path = Path(root).resolve()
        rules_by_dir: dict[str, list[str]] = {}
        for gi_file in sorted(root_path.rglob(".gitignore")):
            if not gi_file.is_file():
                continue
            rel_parent = gi_file.parent.relative_to(root_path).as_posix()
            if rel_parent == ".":
                rel_parent = ""
            if rel_parent == ".git" or rel_parent.startswith(".git/"):
                continue
            rules_by_dir[rel_parent] = gi_file.read_text(encoding="utf-8").splitlines()
        return cls(rules_by_dir)

    def _eval_single(self, norm_path: str, *, is_dir: bool) -> bool:
        parts = norm_path.split("/")
        # Ancestor directories from "" down to immediate parent of norm_path
        ancestor_dirs: list[str] = [""]
        for idx in range(1, len(parts)):
            ancestor_dirs.append("/".join(parts[:idx]))

        ignored = False
        for base_dir in ancestor_dirs:
            rules = self._compiled.get(base_dir)
            if not rules:
                continue
            if base_dir == "":
                sub_path = norm_path
            else:
                prefix = base_dir + "/"
                if not norm_path.startswith(prefix):
                    continue
                sub_path = norm_path[len(prefix) :]

            for rule in rules:
                if rule.dir_only and not is_dir:
                    continue
                if rule.regex.search(sub_path):
                    ignored = not rule.negated
        return ignored

    def is_ignored(self, rel_path: str, *, is_dir: bool = False) -> bool:
        norm = _normalize_rel(rel_path)
        if not norm:
            return False
        parts = norm.split("/")
        # Enforce parent-directory re-inclusion rule: if any ancestor dir is ignored, path is ignored.
        for idx in range(1, len(parts)):
            parent_dir = "/".join(parts[:idx])
            if self._eval_single(parent_dir, is_dir=True):
                return True
        return self._eval_single(norm, is_dir=is_dir)


def walk_unignored(root: Path) -> list[str]:
    root_path = Path(root).resolve()
    matcher = GitignoreMatcher.from_directory(root_path)
    out: list[str] = []
    for p in sorted(root_path.rglob("*")):
        rel = p.relative_to(root_path).as_posix()
        if rel == ".git" or rel.startswith(".git/"):
            continue
        if p.is_file():
            if not matcher.is_ignored(rel, is_dir=False):
                out.append(rel)
    return sorted(out)
