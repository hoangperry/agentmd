# Task: `t01_semver_sorter` — SemVer 2.0.0 Parser & Sorter

Implement strict SemVer 2.0.0 parsing, comparison, and sorting in `semver_sorter.py` using Python 3.11+ standard library only.

## Required Public API (`semver_sorter.py`)

1. `parse_semver(version: str) -> dict`:
   - Parses a strict SemVer 2.0.0 string: `<major>.<minor>.<patch>[-<prerelease>][+<build>]`.
   - Returns a dict with keys:
     - `"major"`: `int`
     - `"minor"`: `int`
     - `"patch"`: `int`
     - `"prerelease"`: `tuple[int | str, ...]` (empty tuple if none; all-digit identifiers converted to `int`, others kept as `str`)
     - `"build"`: `tuple[str, ...]` (empty tuple if none)
     - `"raw"`: original `version` string
   - Must raise `ValueError` for invalid inputs:
     - Non-string inputs, leading/trailing whitespace, leading `"v"` prefix, missing minor/patch.
     - Leading zeros in numeric `major`, `minor`, `patch` (e.g. `"01.2.3"`), or in numeric prerelease identifiers (e.g. `"1.0.0-01"`). Note: `"0"` itself is valid, and alphanumeric prerelease `"01a"` is valid as a string identifier.
     - Empty prerelease or build identifiers (e.g. `"1.0.0-"`, `"1.0.0+"`, `"1.0.0-alpha..1"`, `"1.0.0+build..1"`).
     - Characters outside `[0-9A-Za-z-]` inside prerelease or build identifiers.

2. `compare_semver(a: str, b: str) -> int`:
   - Returns `-1` if `a < b`, `0` if `a == b`, `1` if `a > b` according to SemVer 2.0.0 precedence:
     - Compare `(major, minor, patch)` numerically.
     - A version with prerelease has LOWER precedence than the same normal version without prerelease (`1.0.0-alpha < 1.0.0`).
     - Prerelease tuples are compared identifier-by-identifier:
       - Numeric identifiers compare numerically (`2 < 10`).
       - Alphanumeric identifiers compare lexically in ASCII sort order.
       - Numeric identifiers ALWAYS have lower precedence than non-numeric identifiers (`1.0.0-1 < 1.0.0-alpha`).
       - If all compared identifiers are equal, the shorter prerelease tuple has lower precedence (`1.0.0-alpha < 1.0.0-alpha.1`).
     - Build metadata (`+...`) MUST be ignored when determining precedence (`compare_semver("1.0.0+a", "1.0.0+b") == 0`).

3. `sort_semvers(versions: list[str], *, reverse: bool = False, skip_invalid: bool = False) -> list[str]`:
   - Returns a new sorted list preserving original strings (including build metadata).
   - Must be stable for equal-precedence versions (e.g. differing only in build metadata).
   - Raises `ValueError` if any entry is invalid unless `skip_invalid=True`, in which case invalid entries are omitted.

## Constraints
- Python 3.11+ standard library only.
- Do not use `eval` or `exec`.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
