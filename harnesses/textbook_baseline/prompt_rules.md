# Agent Anchor Invariant Rules
- Follow `spec.md` strictly: never alter required module names, function signatures, CLI subcommands, or error semantics.
- Use Python 3.11+ standard library only; never import third-party packages and never use `eval()` or `exec()`.
- Never stop after only starter smoke tests pass: explicitly verify edge cases, boundary inputs, escaping, and failure rollback paths.
- Perform file updates atomically using temp-file + `os.replace`, and clean up temporary files in `try/finally` blocks on every error path.
- Never leave stray `.tmp`, `.bak`, `.journal`, or `.orig` artifacts in the workspace.
