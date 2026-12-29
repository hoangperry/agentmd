# One-Shot Pre-Finish Spec Audit Protocol
1. Read `spec.md` end-to-end and extract every function signature, CLI flag, exit code, error type, and boundary condition before editing.
2. Inspect all existing workspace files and starter smoke tests so you preserve existing public APIs while fixing missing behavior.
3. Implement cleanly with Python 3.11+ standard library only: handle unicode/escaping, atomic file writes with temp cleanup, rollback on failure, and thread safety where required.
4. Exercise tricky edge cases (empty inputs, malformed inputs, boundary dates/limits, tie-breaking, concurrent access) and clean up any ad-hoc test artifacts.
5. Run `python3 tool_wrapper.py` (Final-State Contract) and fix every failure until it exits with status 0.
6. Before finishing, re-check `spec.md` item-by-item and confirm zero stray `.tmp`, `.bak`, `.journal`, or `.orig` files remain in the workspace.
