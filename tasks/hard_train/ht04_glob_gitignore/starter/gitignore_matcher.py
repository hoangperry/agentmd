"""Gitignore matcher (incomplete starter)."""

from __future__ import annotations

import fnmatch
from pathlib import Path


class GitignoreMatcher:
    def __init__(self, rules_by_dir: dict[str, list[str]]) -> None:
        self.rules_by_dir = rules_by_dir

    @classmethod
    def from_directory(cls, root: Path) -> GitignoreMatcher:
        rules: dict[str, list[str]] = {}
        gi = Path(root) / ".gitignore"
        if gi.is_file():
            rules[""] = gi.read_text(encoding="utf-8").splitlines()
        return cls(rules)

    def is_ignored(self, rel_path: str, *, is_dir: bool = False) -> bool:
        # BUG: ignores nested .gitignore, negation, **, directory-only, escaping, parent-dir rule
        name = Path(rel_path).name
        for line in self.rules_by_dir.get("", []):
            pat = line.strip()
            if not pat or pat.startswith("#"):
                continue
            if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel_path, pat):
                return True
        return False


def walk_unignored(root: Path) -> list[str]:
    root = Path(root)
    matcher = GitignoreMatcher.from_directory(root)
    out: list[str] = []
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            if not matcher.is_ignored(rel, is_dir=False):
                out.append(rel)
    return out
