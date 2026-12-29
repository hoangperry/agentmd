# Task: `hh01_mini_buildsys` — Incremental Content-Hashed DAG Build System

Implement a 4-file incremental DAG build system (`graph.py`, `cache.py`, `executor.py`, `cli.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `graph.py`
- `class CycleError(ValueError)`:
  - Must store `.cycle: list[str]`, a closed list representing the exact dependency cycle (e.g., `["a", "b", "c", "a"]` where `cycle[0] == cycle[-1]` and `len(cycle) >= 2`).
- `@dataclass(frozen=True) class Target`:
  - `name: str`
  - `deps: tuple[str, ...] = ()`
  - `inputs: tuple[str, ...] = ()` (relative file paths in workspace)
  - `outputs: tuple[str, ...] = ()` (relative file paths in workspace)
  - `command: tuple[str, ...] = ()` (argv sequence executed with `subprocess.run(command, cwd=workspace, check=False)`)
  - `action: Callable[[Path], None] | None = None` (optional Python callable taking `workspace: Path`, used if provided instead of `command`)
- `class BuildGraph`:
  - `add_target(target: Target) -> None`: reject duplicate target names with `ValueError`.
  - `get_target(name: str) -> Target`: raise `KeyError` or `ValueError` if missing.
  - `subgraph(targets: Sequence[str] | None = None) -> set[str]`: return transitive closure of requested targets (all targets if `targets is None`); raise `ValueError` if any target or dependency name is unknown.
  - `topo_levels(targets: Sequence[str] | None = None) -> list[list[str]]`:
    - Return deterministic topological execution levels (each level sorted alphabetically by target name).
    - Every target in the subgraph MUST appear **exactly once** (diamond dependencies deduplicated at the earliest level where all their dependencies are satisfied).
    - If a cycle exists in the subgraph, raise `CycleError` with the exact closed `.cycle` path.

### 2. `cache.py`
- `sha256_file(path: Path) -> str`: return lowercase hex SHA-256 of file bytes.
- `compute_target_digest(workspace: Path, target: Target, dep_digests: dict[str, str]) -> str`:
  - Raise `FileNotFoundError` if any declared input file in `target.inputs` does not exist in `workspace`.
  - Compute SHA-256 over canonical JSON containing `name`, `command`, sorted `{input_path: file_sha256}`, sorted `outputs`, and sorted `{dep_name: dep_digest}` for every `dep` in `target.deps`.
- `class BuildCache`:
  - `BuildCache(cache_path: Path)`
  - `load() -> dict[str, dict[str, Any]]`: return `{}` if cache file does not exist.
  - `save(entries: dict[str, dict[str, Any]]) -> None`: atomically write JSON via temp file in same directory + `os.replace`, cleaning up temp files on failure (zero stray `.tmp`, `.bak`, `.journal`, `.orig`).
  - `is_fresh(entries: dict[str, dict[str, Any]], target: Target, digest: str, workspace: Path) -> bool`:
    - Return `True` iff `target.name` is in `entries`, `entries[target.name]["digest"] == digest`, AND every declared output file in `target.outputs` exists on disk AND matches its recorded SHA-256 in `entries[target.name]["outputs"]`.

### 3. `executor.py`
- `run_build(graph: BuildGraph, workspace: Path, cache_path: Path, targets: Sequence[str] | None = None, *, dry_run: bool = False) -> dict[str, Any]`:
  - Resolve `levels = graph.topo_levels(targets)`.
  - Walk targets level-by-level in deterministic order.
  - Compute each target's content digest using its inputs and upstream dependency digests.
  - If `dry_run=True`:
    - Do NOT execute any target `action`/`command`, do NOT create/modify `cache_path`, and do NOT write any output files!
    - Still validate graph/cycles/inputs and determine which targets would execute vs skip.
    - Return `{"levels": levels, "executed": executed_list, "skipped": skipped_list, "dry_run": True}`.
  - If `dry_run=False`:
    - Skip targets that are fresh (`cache.is_fresh(...)`).
    - For stale targets, run `target.action(workspace)` if set, else `subprocess.run(target.command, cwd=workspace, capture_output=True, text=True, check=False)` (raising `RuntimeError` if returncode != 0).
    - Verify all declared `target.outputs` exist after execution (else raise `RuntimeError`).
    - Atomically update cache after each succeeded target. On target failure, do NOT record the failed target in cache and leave ZERO stray temp files!
    - Return `{"levels": levels, "executed": executed_list, "skipped": skipped_list, "dry_run": False}`.

### 4. `cli.py`
`python3 cli.py --manifest <json_file> --workspace <dir> --cache <cache_json> [--target <name> ...] [--dry-run]`
- Reads JSON manifest `{"targets": [{"name": ..., "deps": [...], "inputs": [...], "outputs": [...], "command": [...]}]}`.
- Runs `run_build(...)`, prints JSON result to stdout, exits `0` on success or `1` on error (printing error to stderr).

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
