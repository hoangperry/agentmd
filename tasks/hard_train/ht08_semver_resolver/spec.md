# Task: `ht08_semver_resolver` — Backtracking SemVer Dependency Resolver

Implement a 3-file backtracking SemVer dependency version resolver (`constraints.py`, `resolver.py`, `lockfile.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `constraints.py`
- `@dataclass(frozen=True, order=True) class Version`:
  - `major: int`, `minor: int`, `patch: int` (non-negative ints, no leading zeros like `01` when parsed)
  - `parse_version(raw: str) -> Version`: parse `"MAJOR.MINOR.PATCH"` strictly; raise `ValueError` on invalid format.
  - `str(v)` -> `f"{v.major}.{v.minor}.{v.patch}"`.
- `class Constraint`:
  - `parse_constraint(spec: str) -> Constraint`:
    - Supports comma-separated compound clauses (AND semantics), e.g. `">=1.2.0, <2.0.0"`, `"*"`, exact `"1.2.3"` / `"==1.2.3"`, `"!=1.3.0"`, `">"`, `">="`, `"<"`, `"<="`.
    - **Caret (`^`) semantics** (standard Cargo/npm SemVer):
      - `^1.2.3` -> `>=1.2.3, <2.0.0`
      - `^0.2.3` -> `>=0.2.3, <0.3.0`
      - `^0.0.3` -> `>=0.0.3, <0.0.4`
    - **Tilde (`~`) semantics**:
      - `~1.2.3` -> `>=1.2.3, <1.3.0`
      - `~0.2.3` -> `>=0.2.3, <0.3.0`
    - Raise `ValueError` on empty or malformed constraint clauses.
  - `matches(v: Version) -> bool`

### 2. `resolver.py`
- `class ResolutionError(ValueError)`:
  - Must expose structured conflict diagnostics:
    - `.package: str` (the package whose constraints conflicted or had no satisfying versions)
    - `.constraints: list[tuple[str, str]]` (list of `(requester_label, constraint_str)` explaining who required what!)
- `resolve(root_deps: dict[str, str], registry: dict[str, dict[str, dict[str, str]]]) -> dict[str, str]`:
  - `root_deps`: `{pkg_name: constraint_str}`.
  - `registry`: `{pkg_name: {version_str: {dep_name: constraint_str}}}`.
  - Finds a complete, consistent assignment `{pkg_name: version_str}` satisfying all root and transitive dependencies (single version per package in the resolved graph).
  - **Highest-compatible deterministic tie-breaking**:
    - Select packages deterministically (sorted package names) and try candidate versions in **descending `Version` order** (highest version first), backtracking whenever a downstream diamond conflict occurs!
    - Thus if `app -> A ^1.0.0, B ^1.0.0`, `A 1.1.0 -> C ^2.0.0`, `A 1.0.0 -> C ^1.0.0`, and `B 1.0.0 -> C ^1.0.0`, the resolver MUST backtrack from `A 1.1.0` to `A 1.0.0` and return `{"A": "1.0.0", "B": "1.0.0", "C": "1.x.y"}` (highest `C` matching `^1.0.0`).
  - Handles dependency cycles gracefully (if two packages mutually depend on each other with compatible versions, resolves cleanly without infinite recursion!).
  - If unsatisfiable (or missing package in registry), raises `ResolutionError` with accurate `.package` and `.constraints` (list of `(requester, constraint_str)` tuples).

### 3. `lockfile.py`
- `generate_lockfile(resolved: dict[str, str], registry: dict[str, dict[str, dict[str, str]]]) -> dict[str, Any]`:
  - Build deterministic lockfile dict:
    ```json
    {
      "lock_version": 1,
      "packages": {
        "<pkg>": {
          "version": "<ver>",
          "dependencies": {"<dep>": "<constraint>"},
          "sha256": "<sha256 of canonical pkg@ver + sorted deps>"
        }
      },
      "digest": "<sha256 of canonical packages JSON>"
    }
    ```
  - Packages and dependencies MUST be deterministically sorted by name.
- `verify_lockfile(lockdata: dict[str, Any], root_deps: dict[str, str], registry: dict[str, dict[str, dict[str, str]]]) -> bool`:
  - Verify `digest` and every package's `sha256`, verify every root & transitive dependency is present and satisfies its `Constraint`, and verify all versions exist in `registry`. Return `True` if completely valid, `False` otherwise.
- `write_lockfile(path: Path, lockdata: dict[str, Any]) -> None`:
  - Write canonical formatted JSON atomically (temp file + `os.replace`, zero stray `.tmp`/`.bak`/`.journal`/`.orig` files).

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
