# Changelog

All notable changes to `agentmd` (`agy-rsi-lab`) are documented in this file.

## [0.5.1] - 2027-01-01

### Added
- **Static GitHub Pages Showcase (`docs/`):** Self-contained, zero-CDN interactive showcase (`docs/index.html`, `docs/styles.css`, `docs/app.js`, `docs/.nojekyll`, and `docs/figures/fig1..5.svg`) featuring 1-click `uvx` quickstart copy, Light/Dark theme persistence, interactive `lint -> mine -> prune` workflow tabs, all 5 Okabe-Ito vector figures, filterable cross-family / cross-runtime benchmark matrix, and `tech-sentiment-radar` real-repo proof.
- **Release `v0.5.1` Paper v2.0 Asset Links:** Direct download links in `README.md` and `docs/index.html` for the Paper v2.0 Preview PDF (`agentmd-paper-v2.0-preview.pdf`) and Overleaf LaTeX bundle (`agentmd-paper-v2.0-overleaf.zip`), plus the live showcase URL (`https://hoang.tech/agentmd/`).

### Changed
- Bumped package version from `0.5.0` to `0.5.1` across `pyproject.toml`, `src/rsilab/__init__.py`, and CLI version tests.

## [0.5.0] - 2026-12-31

### Added
- **`agentmd lint` (`src/rsilab/linter.py`):** Zero-cost, instant (`< 0.5s`) static linter for `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursorrules`, `.cursor/rules/*.mdc`, and `.github/copilot-instructions.md`.
  - 8 empirical, fenced-code-block-aware rules (`AMD001..AMD008`): `prompt-bloat`, `checklist-tax`, `generic-boilerplate`, `stale-file-path`, `broken-command-ref`, `cross-file-duplication`, `missing-turn-budget`, and `conflicting-directives`.
  - Deterministic per-rule-capped `0–100` health score, letter grade (`A`–`F`), `estimated_tax_risk` (`LOW`/`MEDIUM`/`HIGH`), `--fail-on none|warning|error`, and `text`, `markdown`, `json`, and `sarif` (`2.1.0`) output formats.
  - Strict symlink-containment and cycle validation across all discovered and explicit instruction files.
- **`agentmd mine` (`src/rsilab/task_miner.py`):** Automated read-only real-git regression task miner.
  - Scans recent non-merge commits, extracts test-only patches onto `<sha>~1`, and verifies dual invariants (`<sha>~1 + test.patch` FAILS, `<sha>` PASSES) inside isolated temporary workspaces.
  - Builds non-spoiler task prompts (never leaking source diffs), assigns balanced `train`/`heldout` splits, and writes ready-to-run Schema `1.0` `tasks.json` manifests plus `mine_report.json` and `mine_report.md`.
- **Optional `env` support in `src/rsilab/repo_tasks.py`:** Backward-compatible `env: dict[str, str]` on `RepoTask` and `RepoManifest` (with strict key/value validation and disallowed dynamic-loader overrides) so `src/`-layout Python repos execute `unittest` cleanly with `PYTHONPATH=src`.

### Changed
- `agentmd audit` gracefully handles repositories that have not yet created `target_file` by evaluating the seed baseline (`target_file_exists: false`), enabling immediate `mine -> audit --compare-turn-budget` evaluation.

## [0.4.0] - 2026-12-28

### Added
- Neutral multi-CLI `agentmd` entrypoint (`drivers`, `init`, `verify-tasks`, `audit`, `prune`, `compile`, `pack`) supporting `agy`, `codex`, `claude`, `opencode`, `gemini`, `custom`, and offline `mock` drivers.
- Causal section pruner with `KEEP_EFFICIENCY` protection, confirmation efficiency-parity greedy restore, and Zero-Regression `--in-place` gate.
- Built-in concise turn-budget packs (`turn-budget-core`, `turn-budget-agents`, `turn-budget-claude`), offline quickstart demo (`examples/quickstart/`), visual research brief (`docs/RESEARCH_SUMMARY.md`), and hardened tar/symlink workspace extraction.
