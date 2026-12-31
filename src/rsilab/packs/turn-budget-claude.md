# CLAUDE.md — Turn-Budget Protocol

Keep tool turns tight and high-signal. Grounded in 40.89M-token ablation findings: concise turn-budget rules outperform verbose multi-section checklists on token cost, wall-clock latency, and run-to-run variance.

## Execution Budget (4-6 Turns)
- **Single-Turn Parallel Intake:** Batch initial `Read`, `Grep`, and `Glob` calls in Turn 1 to load all relevant specs, modules, and tests at once.
- **Batched Implementation (1-2 Turns):** Apply complete, cohesive `Edit`/`Write` changes together rather than editing one line per turn.
- **One-Shot Verification:** Execute the project's test command once in a single `Bash` call after completing edits. Avoid chaining redundant read-only checks.
- **Targeted Recovery:** If a test fails, fix all reported failures in one pass before re-running the verifier.

## Hygiene & Guardrails
- Preserve existing public APIs, CLI flags, and backward compatibility unless explicitly asked to change them.
- Never leave temporary, backup, or debug files behind in the working tree.
- Avoid unnecessary prose narration between tool calls.

## Stop When Green
- As soon as the target test suite passes with a clean diff, finish immediately. Do not perform extra exploratory reads or speculative refactors.
