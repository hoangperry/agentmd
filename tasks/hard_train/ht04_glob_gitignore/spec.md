# Task: `ht04_glob_gitignore` — Spec-Strict `.gitignore` Tree Matcher

Implement a spec-strict `.gitignore` tree matcher in `gitignore_matcher.py` using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Public API (`gitignore_matcher.py`)

- `class GitignoreMatcher`:
  - `GitignoreMatcher(rules_by_dir: dict[str, list[str]])`:
    `rules_by_dir` maps POSIX relative directory paths (`""` for repository root, `"sub"`, `"a/b"`, etc.) to lists of raw `.gitignore` lines from that directory's `.gitignore` file.
  - `@classmethod def from_directory(cls, root: Path) -> GitignoreMatcher`:
    Recursively discover all `.gitignore` files under `root` and build a `GitignoreMatcher`.
  - `def is_ignored(self, rel_path: str, *, is_dir: bool = False) -> bool`:
    Return `True` if `rel_path` (POSIX relative path, with optional leading `./` or trailing `/` normalized) is ignored according to gitignore rules, else `False`.
- `def walk_unignored(root: Path) -> list[str]`:
  Load `.gitignore` rules from `root` via `GitignoreMatcher.from_directory(root)` and return sorted POSIX relative paths of all regular files under `root` that are NOT ignored (excluding `.git/` if present, while keeping `.gitignore` files unless ignored by a rule).

## Exact `.gitignore` Semantics Required
1. **Blank lines & Comments**:
   - Empty lines and lines starting with unescaped `#` are ignored.
   - Leading `\#` matches a literal `#`; leading `\!` matches a literal `!`.
2. **Trailing Spaces**:
   - Unescaped trailing spaces (`' '`) are stripped from the pattern.
   - Escaped trailing spaces (`'\ '`) are preserved as literal spaces! (e.g., `foo\ ` matches `foo `).
3. **Negation (`!`)**:
   - Leading unescaped `!` negates the pattern (re-includes a previously ignored path).
   - **Parent Directory Re-inclusion Rule**: It is NOT possible to re-include a file if a parent directory of that file is excluded! Specifically, evaluate ancestor directories top-down: if any parent directory `P` of `rel_path` is ignored (`is_ignored(P, is_dir=True) == True`), then `rel_path` MUST remain ignored even if a later `!` rule matches `rel_path`. Conversely, if a parent directory is un-ignored (e.g., `build/*` + `!build/keep.txt`), re-inclusion works!
4. **Directory-Only Patterns (Trailing `/`)**:
   - A pattern ending with `/` matches ONLY directories (`is_dir=True`) and anything inside them (via parent-directory exclusion), and MUST NOT match a regular file of the same name (`is_dir=False`).
5. **Anchoring**:
   - After removing any trailing `/`, if the remaining pattern contains `/` (at start or middle), it is **anchored** to the directory containing that `.gitignore` file (strip any leading `/` before matching against the path relative to that `.gitignore` directory).
   - If the pattern contains NO `/` (other than a trailing `/`), it is **unanchored** and matches any file/directory basename at any depth under that `.gitignore`'s directory.
6. **Wildcards & `**`**:
   - `*`: matches zero or more characters except `/`.
   - `?`: matches any single character except `/`.
   - `[abc]`, `[a-z]`, `[!abc]`: character classes (never matching `/`).
   - Leading `**/`: matches in the `.gitignore` directory or any subdirectory beneath it (e.g., `**/foo` matches `foo`, `a/foo`, `a/b/foo`; `**/foo/bar` matches `foo/bar` and `a/foo/bar`).
   - Trailing `/**`: matches everything inside the directory (e.g., `abc/**` matches `abc/x` and `abc/x/y`, NOT `abc` itself).
   - Middle `/**/`: matches zero or more intermediate directories (e.g., `a/**/b` matches `a/b`, `a/x/b`, `a/x/y/b`).
7. **Nested `.gitignore` Precedence**:
   - Rules from ancestor directories apply in order from root (`""`) down to the deepest ancestor directory containing `rel_path`.
   - Later rules override earlier rules (both within the same `.gitignore` and in deeper nested `.gitignore` files), subject to the parent-directory re-inclusion rule.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
