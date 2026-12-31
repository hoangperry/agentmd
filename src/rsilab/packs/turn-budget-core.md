# Turn-Budget Execution Protocol (Core)

Empirical harness studies (40.89M tokens across multi-family coding benchmarks) show that long prose checklists inflate token spend and latency without improving accuracy, whereas explicit turn budgets cut waste and variance.

## Turn Budget Target
- Aim to complete the task in **4-6 turns total**:
  - **Turn 1 (Parallel Intake):** Read the task prompt, specification, and all directly relevant source/test files in parallel before editing.
  - **Turns 2-3 (Batched Edits):** Plan the full change set and apply cohesive, multi-hunk edits in 1-2 turns instead of incremental trial-and-error edits.
  - **Turn 4 (One-Shot Verification):** Run the target test suite / verifier once after edits are complete.
  - **Turns 5-6 (Targeted Fix, Only If Needed):** If verification fails, inspect the exact failing assertion, fix the root cause in one turn, and re-verify once.

## Verification Discipline
- Prefer a single in-process verification command over repeated exploratory shell invocations.
- Check edge cases, public API signatures, and error handling while drafting the edit rather than via extra discovery turns.
- Leave zero stray temporary, backup, or scratch files in the workspace.

## Stop-When-Green Rule
- Once the required tests and checks pass and the diff is clean, stop immediately and report the concise result.
- Do not run redundant full-repo sweeps, speculative refactors, or unnecessary re-reads after verification is green.
