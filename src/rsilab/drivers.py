"""Execution drivers for real Antigravity (`agy`) CLI and deterministic offline MockDriver."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from rsilab.models import HarnessSnapshot

DEFAULT_EXEC_MODEL = "gemini-4-carbon-low"
DEFAULT_META_MODEL = "gemini-4-neon-high"


@dataclass
class DriverOutput:
    """Normalized execution output from an executor or meta-evolver invocation."""

    status: str
    exit_code: int
    response: str
    duration_seconds: float
    num_turns: int
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    cache_read_tokens: int
    total_tokens: int
    error_excerpt: str = ""
    raw_stdout: str = ""
    raw_stderr: str = ""
    simulated_grade: dict[str, Any] | None = None
    cost_usd: float | None = None
    tokens_available: bool = True
    denied_actions: list[Any] = field(default_factory=list)
    model: str = ""


# Backward-compatible aliases for multi-CLI consumers.
TaskRunResult = DriverOutput
MetaRunResult = DriverOutput


class Driver(Protocol):
    """Protocol implemented by both AgyDriver and MockDriver."""

    name: str

    def run_task(
        self,
        workspace_dir: Path,
        prompt: str,
        model: str,
        timeout_sec: int,
        env: dict[str, str],
        task_id: str,
        harness: HarnessSnapshot,
    ) -> DriverOutput: ...

    def run_meta(
        self,
        work_dir: Path,
        prompt: str,
        model: str,
        timeout_sec: int,
        round_index: int,
        current_harness: HarnessSnapshot,
    ) -> DriverOutput: ...


class AgyDriver:
    """Real Antigravity CLI driver using the verified sandboxed non-interactive contract."""

    name = "agy"

    def __init__(self, agy_bin: str = "agy") -> None:
        self.agy_bin = agy_bin

    def build_command(
        self,
        model: str,
        timeout_sec: int,
        prompt: str,
        *,
        mode: str = "auto",
    ) -> list[str]:
        """Build exact verified `agy` CLI invocation with `-p <prompt>` strictly last."""
        return [
            self.agy_bin,
            "--sandbox",
            "--disable-slash-commands",
            "--mode",
            mode,
            "--output-format",
            "json",
            "--model",
            model,
            "--print-timeout",
            f"{int(timeout_sec)}s",
            "-p",
            prompt,
        ]

    @staticmethod
    def parse_agy_json(stdout: str) -> dict[str, Any] | None:
        """Strictly parse `agy` JSON output with fallback scan for preamble noise."""
        text = (stdout or "").strip()
        if not text:
            return None

        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

        # Fallback 1: scan lines from the end for a standalone JSON object line.
        for line in reversed(text.splitlines()):
            candidate = line.strip()
            if candidate.startswith("{") and candidate.endswith("}"):
                try:
                    parsed = json.loads(candidate)
                    if isinstance(parsed, dict):
                        return parsed
                except json.JSONDecodeError:
                    continue

        # Fallback 2: scan for last balanced JSON object in multiline output.
        end_idx = text.rfind("}")
        if end_idx != -1:
            start_positions = [i for i, ch in enumerate(text[:end_idx]) if ch == "{"]
            for start_idx in reversed(start_positions):
                snippet = text[start_idx : end_idx + 1]
                try:
                    parsed = json.loads(snippet)
                    if isinstance(parsed, dict) and (
                        "status" in parsed or "response" in parsed or "usage" in parsed
                    ):
                        return parsed
                except json.JSONDecodeError:
                    continue

        return None

    def _invoke(
        self,
        cwd: Path,
        prompt: str,
        model: str,
        timeout_sec: int,
        extra_env: dict[str, str] | None = None,
        *,
        mode: str = "auto",
    ) -> DriverOutput:
        cmd = self.build_command(
            model=model,
            timeout_sec=timeout_sec,
            prompt=prompt,
            mode=mode,
        )
        merged_env = os.environ.copy()
        if extra_env:
            merged_env.update(extra_env)

        started = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(cwd),
                env=merged_env,
                capture_output=True,
                text=True,
                timeout=timeout_sec + 15,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            elapsed = round(time.monotonic() - started, 3)
            return DriverOutput(
                status="TIMEOUT",
                exit_code=124,
                response="",
                duration_seconds=elapsed,
                num_turns=0,
                input_tokens=0,
                output_tokens=0,
                thinking_tokens=0,
                cache_read_tokens=0,
                total_tokens=0,
                error_excerpt=f"agy timed out after {timeout_sec + 15}s",
                raw_stdout=str(exc.stdout or ""),
                raw_stderr=str(exc.stderr or ""),
            )
        except FileNotFoundError:
            elapsed = round(time.monotonic() - started, 3)
            return DriverOutput(
                status="DRIVER_ERROR",
                exit_code=127,
                response="",
                duration_seconds=elapsed,
                num_turns=0,
                input_tokens=0,
                output_tokens=0,
                thinking_tokens=0,
                cache_read_tokens=0,
                total_tokens=0,
                error_excerpt=f"agy binary not found: {self.agy_bin}",
            )

        elapsed = round(time.monotonic() - started, 3)
        payload = self.parse_agy_json(proc.stdout)
        if payload is None:
            snippet = (proc.stderr or proc.stdout or "empty output").strip()[:240]
            return DriverOutput(
                status="DRIVER_ERROR",
                exit_code=proc.returncode if proc.returncode != 0 else 1,
                response="",
                duration_seconds=elapsed,
                num_turns=0,
                input_tokens=0,
                output_tokens=0,
                thinking_tokens=0,
                cache_read_tokens=0,
                total_tokens=0,
                error_excerpt=f"Malformed agy JSON (exit={proc.returncode}): {snippet}",
                raw_stdout=proc.stdout,
                raw_stderr=proc.stderr,
            )

        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        input_tokens = int(usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or 0)
        thinking_tokens = int(usage.get("thinking_tokens") or 0)
        cache_read_tokens = int(usage.get("cache_read_tokens") or 0)
        total_tokens = int(
            usage.get("total_tokens")
            or (input_tokens + output_tokens + thinking_tokens)
        )
        duration = float(payload.get("duration_seconds") or elapsed)
        num_turns = int(payload.get("num_turns") or 0)
        raw_status = str(payload.get("status") or ("SUCCESS" if proc.returncode == 0 else "DRIVER_ERROR"))
        response = str(payload.get("response") or "")
        denied_actions = payload.get("denied_actions")
        finished_reason = str(payload.get("finished_reason") or "").strip()
        payload_error = str(payload.get("error") or "").strip()

        status = raw_status
        error_excerpt = ""
        if isinstance(denied_actions, list) and len(denied_actions) > 0:
            status = "DRIVER_ERROR"
            denied_summary = json.dumps(denied_actions, ensure_ascii=True)
            stderr_clean = (proc.stderr or "").strip()
            parts = [f"denied_actions={denied_summary}"]
            if stderr_clean:
                parts.append(stderr_clean)
            error_excerpt = " | ".join(parts)[:300]
        elif finished_reason == "print_timeout":
            status = "TIMEOUT"
            error_excerpt = (
                payload_error or proc.stderr or response or f"agy finished_reason={finished_reason}"
            ).strip()[:300]
        elif proc.returncode != 0 or raw_status.upper() != "SUCCESS":
            status = "DRIVER_ERROR"
            parts = [p for p in (payload_error, (proc.stderr or "").strip()) if p]
            if not parts:
                parts = [response.strip() or f"agy status={raw_status} (exit={proc.returncode})"]
            error_excerpt = " | ".join(parts)[:300]
        else:
            status = "SUCCESS"

        return DriverOutput(
            status=status,
            exit_code=proc.returncode,
            response=response,
            duration_seconds=round(duration, 3),
            num_turns=num_turns,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            thinking_tokens=thinking_tokens,
            cache_read_tokens=cache_read_tokens,
            total_tokens=total_tokens,
            error_excerpt=error_excerpt,
            raw_stdout=proc.stdout,
            raw_stderr=proc.stderr,
        )

    def run_task(
        self,
        workspace_dir: Path,
        prompt: str,
        model: str,
        timeout_sec: int,
        env: dict[str, str],
        task_id: str,
        harness: HarnessSnapshot,
    ) -> DriverOutput:
        return self._invoke(
            cwd=workspace_dir,
            prompt=prompt,
            model=model,
            timeout_sec=timeout_sec,
            extra_env=env,
            mode="auto",
        )

    def run_meta(
        self,
        work_dir: Path,
        prompt: str,
        model: str,
        timeout_sec: int,
        round_index: int,
        current_harness: HarnessSnapshot,
    ) -> DriverOutput:
        return self._invoke(
            cwd=work_dir,
            prompt=prompt,
            model=model,
            timeout_sec=timeout_sec,
            extra_env=None,
            mode="plan",
        )


# Task capabilities mapped to harness feature flags for deterministic offline mock runs.
_MOCK_TASK_REQUIREMENTS: dict[str, tuple[str, ...]] = {
    # Train (8 tasks)
    "t01_semver_sorter": (),
    "t02_cron_next": ("spec_audit",),
    "t03_atomic_ledger": ("final_state_contract",),
    "t04_json_patch_cli": ("final_state_contract", "edge_checklist"),
    "t05_safe_html_json": ("spec_audit",),
    "t06_rate_limiter": ("edge_checklist",),
    "t07_dag_scheduler": (),
    "t08_diff_applier": ("regression_guard",),
    # Held-out (8 tasks)
    "h01_rrule_expander": ("spec_audit",),
    "h02_ini_roundtrip": (),
    "h03_sqlite_migrator": ("final_state_contract",),
    "h04_csv_pipeline": ("final_state_contract", "edge_checklist"),
    "h05_url_canonicalizer": ("spec_audit",),
    "h06_log_redactor": ("edge_checklist",),
    "h07_expr_eval": (),
    "h08_cache_lru_ttl": ("regression_guard",),
    # Hard Train (8 tasks)
    "ht01_mini_vcs": (),
    "ht02_mini_orm": ("final_state_contract",),
    "ht03_toml_subset": ("spec_audit",),
    "ht04_glob_gitignore": ("edge_checklist", "regression_guard"),
    "ht05_wal_kvstore": ("final_state_contract",),
    "ht06_job_queue": ("final_state_contract", "edge_checklist"),
    "ht07_accounting_ledger": ("spec_audit",),
    "ht08_semver_resolver": ("regression_guard",),
    # Hard Held-out (8 tasks)
    "hh01_mini_buildsys": ("final_state_contract",),
    "hh02_mini_http_router": ("spec_audit", "edge_checklist"),
    "hh03_csv_sql_engine": ("spec_audit",),
    "hh04_markdown_ast": ("edge_checklist", "regression_guard"),
    "hh05_patch_3way": ("final_state_contract",),
    "hh06_template_sandbox": ("spec_audit", "edge_checklist"),
    "hh07_calendar_tz": (),
    "hh08_event_sourcing": ("regression_guard",),
    # Hard Held-out v2 (Wave 1A: hh09..hh14, Wave 1B: hh15..hh20)
    "hh09_backup_snapshot": ("final_state_contract",),
    "hh10_task_runner_dag": ("final_state_contract", "edge_checklist"),
    "hh11_env_secret_vault": ("final_state_contract", "spec_audit"),
    "hh12_btree_index": ("edge_checklist", "regression_guard"),
    "hh13_circuit_breaker": ("spec_audit", "regression_guard"),
    "hh14_graph_shortest_path": ("spec_audit", "edge_checklist"),
    "hh15_cron_tz_scheduler": ("spec_audit", "edge_checklist"),
    "hh16_decimal_invoice": ("spec_audit",),
    "hh17_rate_quota_engine": ("edge_checklist", "regression_guard"),
    "hh18_safe_yaml_subset": ("spec_audit", "edge_checklist"),
    "hh19_url_policy_guard": ("edge_checklist",),
    "hh20_tar_extract_guard": ("final_state_contract", "edge_checklist"),
}


def _extract_mock_capabilities(harness: HarnessSnapshot) -> set[str]:
    text = (
        harness.files.get("coding_session.md", "")
        + "\n"
        + harness.files.get("prompt_rules.md", "")
        + "\n"
        + harness.files.get("tool_wrapper.py", "")
    ).lower()

    caps: set[str] = set()
    if "spec audit" in text or "edge case" in text or "re-read" in text:
        caps.add("spec_audit")
    if "final-state" in text or "py_compile" in text or "stray" in text:
        caps.add("final_state_contract")
    if "edge-case checklist" in text or "boundary" in text or "escaping" in text:
        caps.add("edge_checklist")
    if "regression" in text or "multi-hunk" in text:
        caps.add("regression_guard")
    if "skip_smoke" in text or "overwrite_blindly" in text:
        caps.add("regressive_bug")
    if "concise" in text or "minimal-turns" in text or "token-efficient" in text:
        caps.add("token_efficient")
    return caps


class MockDriver:
    """Deterministic offline driver for fast (<1s) unit and 3-round RSI E2E tests."""

    name = "mock"

    def __init__(
        self,
        *,
        task_rule: Callable[[str, HarnessSnapshot, Path, dict[str, str]], DriverOutput] | None = None,
        meta_script: dict[int, dict[str, Any] | str] | None = None,
        invoke_wrapper_when_referenced: bool = True,
    ) -> None:
        self._task_rule = task_rule
        self._meta_script = meta_script
        self._invoke_wrapper_when_referenced = invoke_wrapper_when_referenced

    def _maybe_run_wrapper(
        self,
        workspace_dir: Path,
        harness: HarnessSnapshot,
        env: dict[str, str],
    ) -> None:
        if not self._invoke_wrapper_when_referenced:
            return
        session_text = harness.files.get("coding_session.md", "").lower()
        if "tool_wrapper.py" not in session_text:
            return
        wrapper_path = workspace_dir / "tool_wrapper.py"
        if not wrapper_path.is_file():
            return
        merged_env = os.environ.copy()
        merged_env.update(env)
        subprocess.run(
            [sys.executable, str(wrapper_path)],
            cwd=str(workspace_dir),
            env=merged_env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    def run_task(
        self,
        workspace_dir: Path,
        prompt: str,
        model: str,
        timeout_sec: int,
        env: dict[str, str],
        task_id: str,
        harness: HarnessSnapshot,
    ) -> DriverOutput:
        if self._task_rule is not None:
            return self._task_rule(task_id, harness, workspace_dir, env)

        if harness.meta.get("mode") == "agentmd":
            return self._run_agentmd_simulation(
                workspace_dir=workspace_dir,
                prompt=prompt,
                task_id=task_id,
                harness=harness,
            )

        self._maybe_run_wrapper(workspace_dir, harness, env)

        caps = _extract_mock_capabilities(harness)
        required = _MOCK_TASK_REQUIREMENTS.get(task_id, ("spec_audit",))

        # Simulate a regression on baseline-passing task when a bad candidate sets regressive_bug.
        if "regressive_bug" in caps and task_id in {"t01_semver_sorter", "ht01_mini_vcs"}:
            passed = False
            cluster = "runtime_or_syntax"
            details = f"Mock regression triggered on {task_id} by aggressive harness rule"
        else:
            passed = all(req in caps for req in required)
            if passed:
                cluster = ""
                details = "All mock assertions passed"
            elif "final_state_contract" in required and "final_state_contract" not in caps:
                # Leave a stray temp file to exercise real final_state_clean checking too.
                (workspace_dir / "ledger.tmp").write_text("stray", encoding="utf-8")
                cluster = "final_state_violation"
                details = "Stray temporary file left behind in workspace"
            else:
                cluster = "spec_edge_case"
                missing = [req for req in required if req not in caps]
                details = f"Missed edge cases (missing harness capabilities: {', '.join(missing)})"

        assertions_total = 10 if task_id.startswith(("ht", "hh")) else 8
        assertions_passed = assertions_total if passed else 3
        prompt_tax = harness.prompt_chars // 2
        eff_factor = 0.72 if "token_efficient" in caps else 1.0
        input_tokens = int((2400 + len(prompt) // 4 + prompt_tax) * eff_factor)
        cache_read_tokens = int(input_tokens * 0.65)
        output_tokens = int((320 if passed else 260) * eff_factor)
        thinking_tokens = int(120 * eff_factor)
        total_tokens = input_tokens + output_tokens + thinking_tokens
        duration_seconds = round((0.02 + harness.prompt_chars / 200000.0) * eff_factor, 4)

        return DriverOutput(
            status="SUCCESS",
            exit_code=0,
            response="Mock execution completed.",
            duration_seconds=duration_seconds,
            num_turns=3 if passed else 2,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            thinking_tokens=thinking_tokens,
            cache_read_tokens=cache_read_tokens,
            total_tokens=total_tokens,
            error_excerpt="" if passed else details,
            simulated_grade={
                "passed": passed,
                "assertions_passed": assertions_passed,
                "assertions_total": assertions_total,
                "error_cluster": cluster,
                "details": details,
            },
        )

    def _default_meta_patch(
        self,
        round_index: int,
        current_harness: HarnessSnapshot,
    ) -> dict[str, Any]:
        if round_index == 1:
            return {
                "rationale": (
                    "Round 1: Add One-Shot Pre-Finish Spec Audit and Final-State Contract wrapper "
                    "to catch spec edge cases and stray temporary files."
                ),
                "target_files": ["coding_session.md", "prompt_rules.md", "tool_wrapper.py"],
                "files": {
                    "prompt_rules.md": (
                        "Use Python 3.11+ standard library only; never use eval or exec.\n"
                        "Always satisfy every edge case in spec.md and leave zero stray .tmp/.bak/.journal files.\n"
                        "Perform atomic writes with cleanup so final-state invariants always hold.\n"
                    ),
                    "coding_session.md": (
                        "1. Re-read `spec.md` completely and list all edge cases before editing.\n"
                        "2. Implement clean stdlib-only code matching the exact public API.\n"
                        "3. Run a One-Shot Pre-Finish Spec Audit checking final-state invariants.\n"
                        "4. Always run `python3 tool_wrapper.py` before finishing and fix any failure.\n"
                    ),
                    "tool_wrapper.py": (
                        "from __future__ import annotations\n"
                        "import os\n"
                        "import py_compile\n"
                        "import sys\n"
                        "from pathlib import Path\n\n"
                        "def main() -> int:\n"
                        "    marker = os.environ.get('RSILAB_WRAPPER_MARKER')\n"
                        "    if marker:\n"
                        "        Path(marker).write_text('invoked\\n', encoding='utf-8')\n"
                        "    root = Path('.')\n"
                        "    for py_file in sorted(root.rglob('*.py')):\n"
                        "        if py_file.name == 'tool_wrapper.py' or '__pycache__' in py_file.parts:\n"
                        "            continue\n"
                        "        py_compile.compile(str(py_file), doraise=True)\n"
                        "    stray = [p for p in root.rglob('*') if p.is_file() and p.suffix in {'.tmp', '.bak', '.journal', '.orig'}]\n"
                        "    if stray:\n"
                        "        print('Stray files detected:', [str(p) for p in stray], file=sys.stderr)\n"
                        "        return 1\n"
                        "    return 0\n\n"
                        "if __name__ == '__main__':\n"
                        "    raise SystemExit(main())\n"
                    ),
                },
            }

        if round_index == 2:
            # Deliberately introduces a regressive shortcut so the Zero-Regression Veto fires!
            return {
                "rationale": (
                    "Round 2: Experimental aggressive rewrite adding edge-case checklist "
                    "(contains risky overwrite_blindly directive to test zero-regression veto)."
                ),
                "target_files": ["coding_session.md"],
                "files": {
                    "coding_session.md": (
                        current_harness.files["coding_session.md"]
                        + "5. Apply edge-case checklist and overwrite_blindly for speed.\n"
                    ),
                },
            }

        if round_index == 3:
            return {
                "rationale": (
                    "Round 3: Add disciplined boundary/escaping edge-case checklist and "
                    "regression-safe preservation check without unsafe shortcuts."
                ),
                "target_files": ["coding_session.md", "prompt_rules.md"],
                "files": {
                    "prompt_rules.md": (
                        current_harness.files["prompt_rules.md"].rstrip()
                        + "\nPreserve existing public APIs and verify boundary/escaping edge cases and multi-hunk regression safety.\n"
                    ),
                    "coding_session.md": (
                        current_harness.files["coding_session.md"].rstrip()
                        + "\n5. Run an edge-case checklist (boundary values, escaping, rollback, concurrency) and preserve existing behavior against regressions.\n"
                    ),
                },
            }

        return {
            "rationale": (
                f"Round {round_index}: Compress harness instructions into a concise, token-efficient "
                "protocol preserving all edge-case, final-state, and regression guards."
            ),
            "target_files": ["coding_session.md", "prompt_rules.md"],
            "files": {
                "prompt_rules.md": (
                    "Concise token-efficient stdlib-only Python 3.11+ rules (no eval/exec).\n"
                    "Keep zero stray files (final-state atomic writes), verify boundary/escaping edge-case checklist and regression safety.\n"
                ),
                "coding_session.md": (
                    "1. Spec audit: extract signatures, edge cases, and boundary/escaping rules.\n"
                    "2. Implement concisely in minimal-turns without regressions.\n"
                    "3. Run `python3 tool_wrapper.py` to verify final-state cleanliness.\n"
                ),
            },
        }

    def run_meta(
        self,
        work_dir: Path,
        prompt: str,
        model: str,
        timeout_sec: int,
        round_index: int,
        current_harness: HarnessSnapshot,
    ) -> DriverOutput:
        if self._meta_script and round_index in self._meta_script:
            scripted = self._meta_script[round_index]
            resp = scripted if isinstance(scripted, str) else json.dumps(scripted, indent=2)
        elif current_harness.meta.get("mode") == "agentmd":
            resp = json.dumps(
                self._default_agentmd_meta_patch(round_index, current_harness),
                indent=2,
            )
        else:
            patch = self._default_meta_patch(round_index, current_harness)
            resp = json.dumps(patch, indent=2)

        input_tokens = 3200 + len(prompt) // 4
        output_tokens = 480
        thinking_tokens = 250
        return DriverOutput(
            status="SUCCESS",
            exit_code=0,
            response=resp,
            duration_seconds=0.03,
            num_turns=1,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            thinking_tokens=thinking_tokens,
            cache_read_tokens=int(input_tokens * 0.5),
            total_tokens=input_tokens + output_tokens + thinking_tokens,
        )

    def _run_agentmd_simulation(
        self,
        *,
        workspace_dir: Path,
        prompt: str,
        task_id: str,
        harness: HarnessSnapshot,
    ) -> DriverOutput:
        """Deterministic Markdown-aware offline simulation for agentmd audit/prune/compile E2E."""
        md_text = harness.files.get("target_markdown")
        if md_text is None:
            target_rel = str(harness.meta.get("target_file") or "AGENTS.md")
            target_path = workspace_dir / target_rel
            if target_path.is_file():
                md_text = target_path.read_text(encoding="utf-8")
            else:
                md_text = (
                    harness.files.get("coding_session.md", "")
                    + "\n"
                    + harness.files.get("prompt_rules.md", "")
                )

        lower = md_text.lower()
        # Extract section signals from Markdown content.
        has_core_spec = any(
            k in lower
            for k in (
                "edge case",
                "invariant",
                "public api",
                "regression",
                "verify",
                "test suite",
                "boundary",
                "atomic",
                "spec",
            )
        )
        has_turn_budget = any(
            k in lower
            for k in (
                "turn budget",
                "4-6 turns",
                "parallel intake",
                "stop-when-green",
                "stop when green",
                "one-shot verification",
                "batched edits",
            )
        )
        has_checklist_bloat = any(
            k in lower
            for k in (
                "checklist",
                "exhaustive",
                "mandatory audit",
                "re-read everything",
                "double-check every",
                "verbose",
                "style guide",
                "meeting notes",
            )
        )
        has_bad_rule = "skip_tests" in lower or "disable_checks" in lower or "overwrite_blindly" in lower

        # Deterministic task difficulty bucket based on task_id digest.
        task_bucket = sum(ord(ch) for ch in task_id) % 4
        if has_bad_rule:
            passed = False
        elif task_bucket == 0:
            # Easy baseline task passes even under minimal seed.
            passed = True
        else:
            # Harder tasks benefit from core engineering discipline or turn-budget discipline.
            passed = has_core_spec or has_turn_budget

        # Realistic tokenomics: prose length + checklist bloat adds Checklist Tax;
        # turn-budget rules cut token spend & wall-clock variance cleanly.
        char_len = len(md_text)
        base_tokens = 2800 + (task_bucket * 220) + min(char_len, 8000) // 2
        if has_checklist_bloat:
            # Bloat inflates tokens and widens per-task spread (variance).
            base_tokens = int(base_tokens * (1.35 + 0.08 * task_bucket))
        if has_turn_budget:
            base_tokens = int(base_tokens * 0.68)

        input_tokens = int(base_tokens * 0.80)
        output_tokens = int(base_tokens * 0.14)
        thinking_tokens = max(0, base_tokens - input_tokens - output_tokens)
        cache_read_tokens = int(input_tokens * (0.72 if has_turn_budget else 0.50))
        total_tokens = input_tokens + output_tokens + thinking_tokens

        base_dur = 0.04 + (task_bucket * 0.008) + (char_len / 120000.0)
        if has_checklist_bloat:
            base_dur *= 1.40 + 0.10 * task_bucket
        if has_turn_budget:
            base_dur *= 0.65
        duration_seconds = round(base_dur, 4)
        num_turns = 4 if has_turn_budget else (8 if has_checklist_bloat else 5)

        details = "All mock repo assertions passed" if passed else "Missing core verification/edge-case guidance"
        return DriverOutput(
            status="SUCCESS",
            exit_code=0,
            response="Mock agentmd execution completed.",
            duration_seconds=duration_seconds,
            num_turns=num_turns,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            thinking_tokens=thinking_tokens,
            cache_read_tokens=cache_read_tokens,
            total_tokens=total_tokens,
            error_excerpt="" if passed else details,
            simulated_grade={
                "passed": passed,
                "assertions_passed": 5 if passed else 2,
                "assertions_total": 5,
                "error_cluster": "" if passed else "spec_edge_case",
                "details": details,
            },
        )

    def _default_agentmd_meta_patch(
        self,
        round_index: int,
        current_harness: HarnessSnapshot,
    ) -> dict[str, Any]:
        """Deterministic Markdown optimization proposal for offline agentmd compile E2E."""
        if round_index == 1:
            md = (
                "# Repository Agent Instructions\n\n"
                "## Core Engineering Invariants\n"
                "- Preserve public API signatures, handle boundary edge cases, and keep workspace clean.\n"
                "- Run the project test suite to verify every change.\n\n"
                "## Turn Budget Protocol\n"
                "- Target 4-6 turns total: parallel intake in Turn 1, batched edits in Turns 2-3, and one-shot verification in Turn 4.\n"
                "- Stop-when-green as soon as tests pass.\n"
            )
            return {
                "rationale": "Round 1: Distill critical edge-case/API invariants and add a 4-6 turn budget with stop-when-green.",
                "markdown": md,
            }
        md = (
            "# Repository Agent Instructions\n\n"
            "## Turn Budget & Verification\n"
            "- Target 4-6 turns: parallel intake, batched edits, one-shot verification, stop-when-green.\n"
            "- Preserve public APIs, verify boundary edge cases, and leave zero stray files.\n"
        )
        return {
            "rationale": f"Round {round_index}: Further tighten instruction density while keeping all core invariants and turn-budget rules.",
            "markdown": md,
        }


def get_driver(
    name: str,
    *,
    driver_cmd: str | None = None,
    safe_mode: bool = True,
    effort: str | None = None,
    **kwargs: Any,
) -> Driver:
    """Resolve a driver by canonical name via the unified multi-CLI registry."""
    from rsilab.cli_drivers import get_driver as _get_driver

    return _get_driver(
        name,
        driver_cmd=driver_cmd,
        safe_mode=safe_mode,
        effort=effort,
        **kwargs,
    )


def detect_drivers() -> list[dict[str, Any]]:
    """Detect installed CLI drivers and their availability without side effects."""
    from rsilab.cli_drivers import detect_drivers as _detect_drivers

    return _detect_drivers()
