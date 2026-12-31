# AGENTS.md — Turn-Budget Protocol

Repo-agnostic operational rules for coding agents (Codex, OpenCode, Antigravity, Gemini CLI, and custom runners). Derived from 40.89M-token empirical evaluations showing verbose checklists create a "Checklist Tax" while turn-budgeted workflows reduce cost and latency variance.

## Turn Budget (Target: 4-6 Turns)
1. **Parallel Intake (Turn 1):** Read the specification, relevant source files, and existing tests together in the first turn.
2. **Batched Edits (1-2 Turns):** Design the complete fix before writing and batch all required file updates cleanly.
3. **In-Process One-Shot Verification (1 Turn):** Run the exact build/test/verify command once after edits land.
4. **Single-Pass Repair (Only on Failure):** If verification fails, address every reported error together and re-run once.

## Workspace Discipline
- Keep changes tightly scoped to the task requirements and existing repository conventions.
- Verify boundary inputs, error paths, and final workspace cleanliness (no stray `.tmp`, `.bak`, or scratch artifacts).
- Prefer direct deterministic commands over exploratory loops.

## Stop-When-Green
- Stop as soon as verification passes and workspace hygiene is confirmed. Skip redundant re-checks and out-of-scope refactors.
