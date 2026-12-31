# Contributing to `agentmd` (`agy-rsi-lab`)

Thank you for your interest in contributing to `agentmd` and `rsilab`.

## Core Engineering Invariants

1. **Python 3.11+ Standard Library Only:**
   - `dependencies = []` in `pyproject.toml` is a strict invariant.
   - All modules under `src/rsilab/` must import only Python 3.11+ standard-library modules and internal `rsilab.*` modules.
2. **Zero `shell=True` Execution:**
   - Every `subprocess.run` / `subprocess.Popen` call in `src/` and `tests/` must pass explicit argument lists (`list[str]`) with `shell=False` (default).
   - Never pass raw user/manifest shell strings to a shell interpreter.
3. **Read-Only Source Repository Guarantee:**
   - `agentmd audit`, `agentmd prune` (without `--in-place`), and `agentmd compile` must never mutate the user's source repository.
   - Workspace materialization (`git archive` / safe copytree fallback) must reject path traversal (`..`), absolute paths, escaping symlinks, chained symlinks, cyclic symlinks, and hardlink-to-symlink attacks.
4. **Frozen Benchmark Integrity:**
   - Do not modify existing frozen tasks under `tasks/` or published manuscript artifacts under `paper/` unless explicitly opening a versioned benchmark RFC.

## Local Development & Verification

Run all verification checks locally before opening a pull request:

```sh
# 1. Verify all 44 frozen rsilab tasks (starters fail, references pass)
PYTHONPATH=src python3 -m rsilab.cli verify-tasks --suite all

# 2. Run the full unit & offline E2E test suite
PYTHONPATH=src python3 -m unittest discover -s tests -v

# 3. Verify the 3-second offline quickstart demo
PYTHONPATH=src python3 -m rsilab.agentmd_cli audit \
  --tasks examples/quickstart/tasks.json \
  --driver mock --compare-turn-budget \
  --out /tmp/agentmd-quickstart-check/audit

PYTHONPATH=src python3 -m rsilab.agentmd_cli prune \
  --tasks examples/quickstart/tasks.json \
  --driver mock \
  --out /tmp/agentmd-quickstart-check/prune
```

## Pull Request & Security Hygiene Checklist

- [ ] No third-party runtime dependencies added (`dependencies = []` preserved).
- [ ] Zero `shell=True` calls in `src/` and `tests/`.
- [ ] Zero personal machine home paths (local absolute user directories) or real API keys/tokens in tracked files or tests.
- [ ] No run artifacts (`runs/`, `*.db`, `*.pdf`, `*.zip`) committed to git.
- [ ] New CLI/driver/security behavior includes targeted unit tests in `tests/`.
- [ ] All `verify-tasks` and `unittest` checks pass cleanly.
