"""Universal multi-CLI execution drivers (Claude, Codex, OpenCode, Gemini, Custom) and registry."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from rsilab.drivers import AgyDriver, Driver, DriverOutput, MockDriver
from rsilab.models import HarnessSnapshot

DRIVER_NAMES: tuple[str, ...] = (
    "agy",
    "claude",
    "codex",
    "opencode",
    "gemini",
    "custom",
    "mock",
)

_CLI_DRIVER_BINS: tuple[tuple[str, str, str], ...] = (
    ("agy", "agy", "Antigravity CLI (--sandbox --output-format json)"),
    ("claude", "claude", "Claude Code CLI (-p --output-format json)"),
    ("codex", "codex", "OpenAI Codex CLI (codex exec --json)"),
    ("opencode", "opencode", "OpenCode CLI (opencode run --format json)"),
    ("gemini", "gemini", "Gemini CLI (gemini -p --output-format json)"),
)


def _extract_last_json_object(stdout: str) -> dict[str, Any] | None:
    """Parse a JSON dict from stdout, tolerating preamble/log lines."""
    text = (stdout or "").strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    for line in reversed(text.splitlines()):
        candidate = line.strip()
        if candidate.startswith("{") and candidate.endswith("}"):
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue

    decoder = json.JSONDecoder()
    last_obj: dict[str, Any] | None = None
    idx = 0
    while True:
        brace_idx = text.find("{", idx)
        if brace_idx == -1:
            break
        try:
            obj, end_idx = decoder.raw_decode(text, brace_idx)
        except json.JSONDecodeError:
            idx = brace_idx + 1
            continue
        if isinstance(obj, dict):
            last_obj = obj
        idx = max(end_idx, brace_idx + 1)
    return last_obj


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None or isinstance(val, bool):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _contains_rate_limit(text: str) -> bool:
    lower = (text or "").lower()
    return "429" in lower or "rate limit" in lower or "rate_limit" in lower or "too many requests" in lower


def _contains_timeout(text: str) -> bool:
    lower = (text or "").lower()
    return "timeout" in lower or "timed out" in lower


def _timeout_output(label: str, timeout_sec: int, elapsed: float, exc: subprocess.TimeoutExpired) -> DriverOutput:
    return DriverOutput(
        status="TIMEOUT",
        exit_code=124,
        response="",
        duration_seconds=round(elapsed, 3),
        num_turns=0,
        input_tokens=0,
        output_tokens=0,
        thinking_tokens=0,
        cache_read_tokens=0,
        total_tokens=0,
        error_excerpt=f"{label} timed out after {timeout_sec}s",
        raw_stdout=str(exc.stdout or ""),
        raw_stderr=str(exc.stderr or ""),
        tokens_available=False,
    )


def _missing_binary_output(label: str, binary: str, elapsed: float) -> DriverOutput:
    return DriverOutput(
        status="DRIVER_ERROR",
        exit_code=127,
        response="",
        duration_seconds=round(elapsed, 3),
        num_turns=0,
        input_tokens=0,
        output_tokens=0,
        thinking_tokens=0,
        cache_read_tokens=0,
        total_tokens=0,
        error_excerpt=f"{label} unavailable: binary not found ({binary})",
        tokens_available=False,
    )


class ClaudeDriver:
    """Headless Claude Code CLI driver (`claude -p --output-format json`)."""

    name = "claude"

    def __init__(
        self,
        claude_bin: str = "claude",
        *,
        safe_mode: bool = True,
        effort: str | None = None,
        permission_mode: str = "auto",
    ) -> None:
        self.claude_bin = claude_bin
        self.safe_mode = safe_mode
        self.effort = effort
        self.permission_mode = permission_mode

    def build_command(
        self,
        model: str | None = None,
        *,
        mode: str = "auto",
        safe_mode: bool | None = None,
        effort: str | None = None,
    ) -> list[str]:
        perm_mode = "plan" if mode == "plan" else self.permission_mode
        cmd = [
            self.claude_bin,
            "-p",
            "--output-format",
            "json",
            "--no-session-persistence",
            "--disable-slash-commands",
            "--permission-mode",
            perm_mode,
        ]
        use_safe = self.safe_mode if safe_mode is None else safe_mode
        if use_safe:
            cmd.append("--safe-mode")
        if model and model.strip().lower() != "default":
            cmd.extend(["--model", model])
        use_effort = self.effort if effort is None else effort
        if use_effort:
            cmd.extend(["--effort", use_effort])
        return cmd

    @staticmethod
    def parse_claude_json(
        stdout: str,
        *,
        elapsed: float,
        returncode: int,
        stderr: str = "",
    ) -> DriverOutput:
        payload = _extract_last_json_object(stdout)
        if payload is None:
            snippet = (stderr or stdout or "empty output").strip()[:240]
            status = "TIMEOUT" if _contains_timeout(snippet) else "DRIVER_ERROR"
            return DriverOutput(
                status=status,
                exit_code=returncode if returncode != 0 else 1,
                response="",
                duration_seconds=round(elapsed, 3),
                num_turns=0,
                input_tokens=0,
                output_tokens=0,
                thinking_tokens=0,
                cache_read_tokens=0,
                total_tokens=0,
                error_excerpt=f"Malformed claude JSON (exit={returncode}): {snippet}",
                raw_stdout=stdout,
                raw_stderr=stderr,
                tokens_available=False,
            )

        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        input_tokens = _safe_int(usage.get("input_tokens"))
        output_tokens = _safe_int(usage.get("output_tokens"))
        cache_read_tokens = _safe_int(
            usage.get("cache_read_input_tokens")
            if usage.get("cache_read_input_tokens") is not None
            else usage.get("cache_read_tokens")
        )
        cache_creation_tokens = _safe_int(usage.get("cache_creation_input_tokens"))
        out_details = (
            usage.get("output_tokens_details")
            if isinstance(usage.get("output_tokens_details"), dict)
            else {}
        )
        thinking_tokens = _safe_int(
            out_details.get("thinking_tokens")
            if out_details.get("thinking_tokens") is not None
            else usage.get("thinking_tokens")
        )

        if usage.get("total_tokens") is not None:
            total_tokens = _safe_int(usage.get("total_tokens"))
        else:
            total_tokens = input_tokens + output_tokens + cache_read_tokens + cache_creation_tokens

        tokens_available = bool(usage) or total_tokens > 0
        duration_ms = _safe_float(payload.get("duration_ms"))
        if duration_ms is not None and duration_ms > 0:
            duration_seconds = round(duration_ms / 1000.0, 3)
        else:
            dur_s = _safe_float(payload.get("duration_seconds"))
            duration_seconds = round(dur_s if dur_s is not None and dur_s > 0 else elapsed, 3)

        num_turns = _safe_int(payload.get("num_turns"))
        cost_usd = _safe_float(
            payload.get("total_cost_usd")
            if payload.get("total_cost_usd") is not None
            else payload.get("cost_usd")
        )

        denied: list[Any] = []
        for key in ("denied_actions", "permission_denials"):
            val = payload.get(key)
            if isinstance(val, list) and val:
                denied.extend(val)

        response = str(payload.get("result") if payload.get("result") is not None else payload.get("response") or "")
        is_error = bool(payload.get("is_error", False))
        subtype = str(payload.get("subtype") or "").strip()
        terminal_reason = str(payload.get("terminal_reason") or "").strip()
        api_error_status = payload.get("api_error_status")

        status = "SUCCESS"
        error_excerpt = ""
        if denied:
            status = "DRIVER_ERROR"
            error_excerpt = f"denied_actions={json.dumps(denied, ensure_ascii=True)}"[:300]
        elif is_error or returncode != 0 or subtype.lower().startswith("error"):
            combined_err = " | ".join(
                p
                for p in (
                    f"api_error_status={api_error_status}" if api_error_status is not None else "",
                    f"terminal_reason={terminal_reason}" if terminal_reason else "",
                    response.strip(),
                    (stderr or "").strip(),
                )
                if p
            )
            if _contains_timeout(combined_err):
                status = "TIMEOUT"
            else:
                status = "DRIVER_ERROR"
            error_excerpt = (combined_err or f"claude error (exit={returncode}, subtype={subtype})")[:300]

        return DriverOutput(
            status=status,
            exit_code=returncode,
            response=response,
            duration_seconds=duration_seconds,
            num_turns=num_turns,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            thinking_tokens=thinking_tokens,
            cache_read_tokens=cache_read_tokens,
            total_tokens=total_tokens,
            error_excerpt=error_excerpt,
            raw_stdout=stdout,
            raw_stderr=stderr,
            cost_usd=cost_usd,
            tokens_available=tokens_available,
            denied_actions=denied,
        )

    def _invoke(
        self,
        cwd: Path,
        prompt: str,
        model: str | None,
        timeout_sec: int,
        extra_env: dict[str, str] | None = None,
        *,
        mode: str = "auto",
    ) -> DriverOutput:
        cmd = self.build_command(model=model, mode=mode)
        merged_env = os.environ.copy()
        if extra_env:
            merged_env.update(extra_env)

        started = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(cwd),
                input=prompt,
                env=merged_env,
                capture_output=True,
                text=True,
                timeout=timeout_sec + 15,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            return _timeout_output("claude", timeout_sec + 15, time.monotonic() - started, exc)
        except FileNotFoundError:
            return _missing_binary_output("claude", self.claude_bin, time.monotonic() - started)

        elapsed = time.monotonic() - started
        return self.parse_claude_json(
            proc.stdout,
            elapsed=elapsed,
            returncode=proc.returncode,
            stderr=proc.stderr,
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
            model=model or None,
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
        out = self._invoke(
            cwd=work_dir,
            prompt=prompt,
            model=model or None,
            timeout_sec=timeout_sec,
            extra_env=None,
            mode="plan",
        )
        # Bounded retry (at most 1 retry) on denied_actions in read-only meta mode.
        if out.denied_actions or "denied_actions" in (out.error_excerpt or "").lower():
            retry_prompt = (
                prompt.rstrip()
                + "\n\nCRITICAL: Strict read-only mode. Do NOT invoke any tools; output ONLY the JSON object directly.\n"
            )
            retry = self._invoke(
                cwd=work_dir,
                prompt=retry_prompt,
                model=model or None,
                timeout_sec=timeout_sec,
                extra_env=None,
                mode="plan",
            )
            combined_cost: float | None = None
            if out.cost_usd is not None or retry.cost_usd is not None:
                combined_cost = round((out.cost_usd or 0.0) + (retry.cost_usd or 0.0), 6)
            return DriverOutput(
                status=retry.status,
                exit_code=retry.exit_code,
                response=retry.response,
                duration_seconds=round(out.duration_seconds + retry.duration_seconds, 3),
                num_turns=out.num_turns + retry.num_turns,
                input_tokens=out.input_tokens + retry.input_tokens,
                output_tokens=out.output_tokens + retry.output_tokens,
                thinking_tokens=out.thinking_tokens + retry.thinking_tokens,
                cache_read_tokens=out.cache_read_tokens + retry.cache_read_tokens,
                total_tokens=out.total_tokens + retry.total_tokens,
                error_excerpt=retry.error_excerpt,
                raw_stdout=retry.raw_stdout,
                raw_stderr=retry.raw_stderr,
                cost_usd=combined_cost,
                tokens_available=out.tokens_available or retry.tokens_available,
                denied_actions=retry.denied_actions,
            )
        return out


class CodexDriver:
    """Headless OpenAI Codex CLI driver (`codex exec --json ... -`)."""

    name = "codex"

    def __init__(
        self,
        codex_bin: str = "codex",
        *,
        effort: str | None = None,
    ) -> None:
        self.codex_bin = codex_bin
        self.effort = effort

    def build_command(
        self,
        workdir: Path,
        model: str | None = None,
        *,
        mode: str = "auto",
        effort: str | None = None,
    ) -> list[str]:
        sandbox = "read-only" if mode == "plan" else "workspace-write"
        cmd = [
            self.codex_bin,
            "exec",
            "--json",
            "--ephemeral",
            "--skip-git-repo-check",
            "--ignore-user-config",
            "--ignore-rules",
            "--sandbox",
            sandbox,
            "-C",
            str(workdir),
        ]
        if model and model.strip().lower() != "default":
            cmd.extend(["--model", model])
        use_effort = self.effort if effort is None else effort
        if use_effort:
            cmd.extend(["--effort", use_effort])
        cmd.append("-")
        return cmd

    @staticmethod
    def parse_codex_jsonl(
        stdout: str,
        *,
        elapsed: float,
        returncode: int,
        stderr: str = "",
    ) -> DriverOutput:
        input_tokens = 0
        output_tokens = 0
        thinking_tokens = 0
        cache_read_tokens = 0
        explicit_total_tokens = 0
        usage_seen = False
        turns_completed = 0
        turns_started = 0
        tool_call_items = 0
        fallback_action_items = 0
        json_events = 0
        detected_model = ""
        assistant_messages: list[str] = []
        fatal_errors: list[str] = []

        for raw_line in (stdout or "").splitlines():
            line = raw_line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            json_events += 1
            if not detected_model:
                for container in (
                    event,
                    event.get("session"),
                    event.get("thread"),
                    event.get("turn"),
                    event.get("item"),
                    event.get("usage"),
                ):
                    if isinstance(container, dict):
                        mval = container.get("model") or container.get("model_name")
                        if isinstance(mval, str) and mval.strip():
                            detected_model = mval.strip()
                            break
            ev_type = str(event.get("type") or "")

            if ev_type == "turn.started":
                turns_started += 1
            elif ev_type == "turn.completed":
                turns_completed += 1
                usage = event.get("usage")
                if isinstance(usage, dict):
                    usage_seen = True
                    input_tokens += _safe_int(usage.get("input_tokens"))
                    output_tokens += _safe_int(usage.get("output_tokens"))
                    cache_read_tokens += _safe_int(
                        usage.get("cached_input_tokens")
                        if usage.get("cached_input_tokens") is not None
                        else usage.get("cache_read_tokens")
                    )
                    thinking_tokens += _safe_int(
                        usage.get("reasoning_output_tokens")
                        if usage.get("reasoning_output_tokens") is not None
                        else usage.get("thinking_tokens")
                    )
                    if usage.get("total_tokens") is not None:
                        explicit_total_tokens += _safe_int(usage.get("total_tokens"))
            elif ev_type == "item.completed":
                item = event.get("item")
                if isinstance(item, dict):
                    item_type = str(item.get("type") or "")
                    if item_type == "tool_call":
                        tool_call_items += 1
                    elif item_type in {"command_execution", "file_change", "mcp_tool_call", "web_search"}:
                        fallback_action_items += 1
                    if item_type in {"agent_message", "assistant_message", "message"}:
                        text_val = item.get("text") or item.get("content") or ""
                        if isinstance(text_val, str) and text_val.strip():
                            assistant_messages.append(text_val)
                    elif item_type == "error":
                        severity = str(item.get("severity") or "").lower()
                        if severity != "warning":
                            msg = str(item.get("message") or "").strip()
                            if msg:
                                fatal_errors.append(msg)
            elif ev_type in {"turn.failed", "error"}:
                err_obj = event.get("error")
                if isinstance(err_obj, dict):
                    msg = str(err_obj.get("message") or json.dumps(err_obj, ensure_ascii=True))
                else:
                    msg = str(event.get("message") or err_obj or ev_type)
                if msg.strip():
                    fatal_errors.append(msg.strip())

        total_tokens = (
            explicit_total_tokens
            if explicit_total_tokens > 0
            else (input_tokens + output_tokens + thinking_tokens)
        )
        base_turns = turns_completed or turns_started or (1 if assistant_messages else 0)
        action_steps = tool_call_items if tool_call_items > 0 else fallback_action_items
        num_turns = max(base_turns, action_steps + 1) if action_steps > 0 else base_turns
        response = assistant_messages[-1] if assistant_messages else ""

        error_parts = list(fatal_errors)
        if returncode != 0 and stderr.strip():
            error_parts.append(stderr.strip())
        combined_err = " | ".join(error_parts)

        if fatal_errors or returncode != 0 or json_events == 0:
            if _contains_timeout(combined_err):
                status = "TIMEOUT"
            else:
                status = "DRIVER_ERROR"
            if not combined_err:
                snippet = (stderr or stdout or "empty output").strip()[:200]
                combined_err = f"codex failed (exit={returncode}): {snippet}"
            elif _contains_rate_limit(combined_err) and "429" not in combined_err:
                combined_err = f"rate_limit (429): {combined_err}"
            error_excerpt = combined_err[:300]
        else:
            status = "SUCCESS"
            error_excerpt = ""

        return DriverOutput(
            status=status,
            exit_code=returncode if (status == "SUCCESS" or returncode != 0) else 1,
            response=response,
            duration_seconds=round(elapsed, 3),
            num_turns=num_turns,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            thinking_tokens=thinking_tokens,
            cache_read_tokens=cache_read_tokens,
            total_tokens=total_tokens,
            error_excerpt=error_excerpt,
            raw_stdout=stdout,
            raw_stderr=stderr,
            tokens_available=usage_seen,
            model=detected_model,
        )

    def _invoke(
        self,
        cwd: Path,
        prompt: str,
        model: str | None,
        timeout_sec: int,
        extra_env: dict[str, str] | None = None,
        *,
        mode: str = "auto",
    ) -> DriverOutput:
        cmd = self.build_command(workdir=cwd, model=model, mode=mode)
        merged_env = os.environ.copy()
        if extra_env:
            merged_env.update(extra_env)

        started = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(cwd),
                input=prompt,
                env=merged_env,
                capture_output=True,
                text=True,
                timeout=timeout_sec + 15,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            return _timeout_output("codex", timeout_sec + 15, time.monotonic() - started, exc)
        except FileNotFoundError:
            return _missing_binary_output("codex", self.codex_bin, time.monotonic() - started)

        return self.parse_codex_jsonl(
            proc.stdout,
            elapsed=time.monotonic() - started,
            returncode=proc.returncode,
            stderr=proc.stderr,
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
            model=model or None,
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
            model=model or None,
            timeout_sec=timeout_sec,
            extra_env=None,
            mode="plan",
        )


class OpenCodeDriver:
    """Headless OpenCode CLI driver (`opencode run --format json --archived`)."""

    name = "opencode"

    def __init__(self, opencode_bin: str = "opencode") -> None:
        self.opencode_bin = opencode_bin

    def build_command(
        self,
        prompt: str,
        model: str | None = None,
        *,
        mode: str = "auto",
    ) -> list[str]:
        cmd = [
            self.opencode_bin,
            "run",
            "--format",
            "json",
            "--archived",
        ]
        if mode != "plan":
            cmd.append("--auto")
        if model and model.strip().lower() != "default":
            cmd.extend(["--model", model])
        cmd.append(prompt)
        return cmd

    @staticmethod
    def parse_opencode_output(
        stdout: str,
        *,
        elapsed: float,
        returncode: int,
        stderr: str = "",
    ) -> DriverOutput:
        events: list[dict[str, Any]] = []
        text = (stdout or "").strip()
        if text:
            try:
                single = json.loads(text)
                if isinstance(single, dict):
                    events.append(single)
                elif isinstance(single, list):
                    events.extend(e for e in single if isinstance(e, dict))
            except json.JSONDecodeError:
                for raw_line in text.splitlines():
                    line = raw_line.strip()
                    if not line.startswith("{"):
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(obj, dict):
                        events.append(obj)

        input_tokens = 0
        output_tokens = 0
        thinking_tokens = 0
        cache_read_tokens = 0
        explicit_total = 0
        tokens_seen = False
        cost_total = 0.0
        cost_seen = False
        num_turns = 0
        text_parts: list[str] = []
        errors: list[str] = []

        for ev in events:
            ev_type = str(ev.get("type") or "")
            part = ev.get("part") if isinstance(ev.get("part"), dict) else {}

            if ev_type == "text":
                t = part.get("text") or ev.get("text") or ""
                if isinstance(t, str) and t:
                    text_parts.append(t)
            elif ev_type == "step_finish":
                num_turns += 1
                toks = part.get("tokens") if isinstance(part.get("tokens"), dict) else {}
                if toks:
                    tokens_seen = True
                    input_tokens += _safe_int(toks.get("input"))
                    output_tokens += _safe_int(toks.get("output"))
                    thinking_tokens += _safe_int(toks.get("reasoning"))
                    cache = toks.get("cache") if isinstance(toks.get("cache"), dict) else {}
                    cache_read_tokens += _safe_int(cache.get("read"))
                    if toks.get("total") is not None:
                        explicit_total += _safe_int(toks.get("total"))
                step_cost = _safe_float(part.get("cost"))
                if step_cost is not None:
                    cost_seen = True
                    cost_total += step_cost
            elif ev_type == "error" or ev.get("error"):
                err_val = ev.get("error") or part.get("error") or ev.get("message") or "opencode error"
                if isinstance(err_val, dict):
                    errors.append(str(err_val.get("message") or json.dumps(err_val, ensure_ascii=True)))
                else:
                    errors.append(str(err_val))
            else:
                # Flat JSON fallback
                if isinstance(ev.get("response"), str) and ev["response"]:
                    text_parts.append(ev["response"])
                elif isinstance(ev.get("result"), str) and ev["result"]:
                    text_parts.append(ev["result"])
                usage = ev.get("usage") if isinstance(ev.get("usage"), dict) else {}
                if usage:
                    tokens_seen = True
                    input_tokens += _safe_int(usage.get("input_tokens") or usage.get("input"))
                    output_tokens += _safe_int(usage.get("output_tokens") or usage.get("output"))
                    thinking_tokens += _safe_int(usage.get("thinking_tokens") or usage.get("reasoning"))
                    cache_read_tokens += _safe_int(usage.get("cache_read_tokens") or usage.get("cache_read"))
                    if usage.get("total_tokens") is not None:
                        explicit_total += _safe_int(usage.get("total_tokens"))
                if ev.get("num_turns") is not None:
                    num_turns = max(num_turns, _safe_int(ev.get("num_turns")))
                c = _safe_float(ev.get("cost_usd") if ev.get("cost_usd") is not None else ev.get("cost"))
                if c is not None:
                    cost_seen = True
                    cost_total += c

        total_tokens = (
            explicit_total
            if explicit_total > 0
            else (input_tokens + output_tokens + thinking_tokens + cache_read_tokens)
        )
        if num_turns == 0 and text_parts:
            num_turns = 1
        response = "".join(text_parts).strip()

        err_parts = list(errors)
        if returncode != 0 and stderr.strip():
            err_parts.append(stderr.strip())
        combined_err = " | ".join(err_parts)

        if errors or returncode != 0 or not events:
            status = "TIMEOUT" if _contains_timeout(combined_err) else "DRIVER_ERROR"
            if not combined_err:
                snippet = (stderr or stdout or "empty output").strip()[:200]
                combined_err = f"opencode failed (exit={returncode}): {snippet}"
            error_excerpt = combined_err[:300]
        else:
            status = "SUCCESS"
            error_excerpt = ""

        return DriverOutput(
            status=status,
            exit_code=returncode if (status == "SUCCESS" or returncode != 0) else 1,
            response=response,
            duration_seconds=round(elapsed, 3),
            num_turns=num_turns,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            thinking_tokens=thinking_tokens,
            cache_read_tokens=cache_read_tokens,
            total_tokens=total_tokens,
            error_excerpt=error_excerpt,
            raw_stdout=stdout,
            raw_stderr=stderr,
            cost_usd=round(cost_total, 6) if cost_seen else None,
            tokens_available=tokens_seen,
        )

    def _invoke(
        self,
        cwd: Path,
        prompt: str,
        model: str | None,
        timeout_sec: int,
        extra_env: dict[str, str] | None = None,
        *,
        mode: str = "auto",
    ) -> DriverOutput:
        cmd = self.build_command(prompt=prompt, model=model, mode=mode)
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
            return _timeout_output("opencode", timeout_sec + 15, time.monotonic() - started, exc)
        except FileNotFoundError:
            return _missing_binary_output("opencode", self.opencode_bin, time.monotonic() - started)

        return self.parse_opencode_output(
            proc.stdout,
            elapsed=time.monotonic() - started,
            returncode=proc.returncode,
            stderr=proc.stderr,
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
            model=model or None,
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
            model=model or None,
            timeout_sec=timeout_sec,
            extra_env=None,
            mode="plan",
        )


class GeminiDriver:
    """Headless Gemini CLI driver (`gemini -p <prompt> --output-format json`)."""

    name = "gemini"

    def __init__(self, gemini_bin: str = "gemini") -> None:
        self.gemini_bin = gemini_bin

    def build_command(
        self,
        prompt: str,
        model: str | None = None,
        *,
        mode: str = "auto",
    ) -> list[str]:
        cmd = [
            self.gemini_bin,
            "-p",
            prompt,
            "--output-format",
            "json",
        ]
        if model and model.strip().lower() != "default":
            cmd.extend(["--model", model])
        if mode != "plan":
            cmd.append("--yolo")
        return cmd

    @staticmethod
    def parse_gemini_json(
        stdout: str,
        *,
        elapsed: float,
        returncode: int,
        stderr: str = "",
    ) -> DriverOutput:
        payload = _extract_last_json_object(stdout)
        if payload is None:
            snippet = (stderr or stdout or "empty output").strip()[:240]
            status = "TIMEOUT" if _contains_timeout(snippet) else "DRIVER_ERROR"
            return DriverOutput(
                status=status,
                exit_code=returncode if returncode != 0 else 1,
                response="",
                duration_seconds=round(elapsed, 3),
                num_turns=0,
                input_tokens=0,
                output_tokens=0,
                thinking_tokens=0,
                cache_read_tokens=0,
                total_tokens=0,
                error_excerpt=f"Malformed gemini JSON (exit={returncode}): {snippet}",
                raw_stdout=stdout,
                raw_stderr=stderr,
                tokens_available=False,
            )

        input_tokens = 0
        output_tokens = 0
        thinking_tokens = 0
        cache_read_tokens = 0
        total_tokens = 0
        num_turns = 0
        latency_ms = 0.0
        tokens_seen = False

        stats = payload.get("stats") if isinstance(payload.get("stats"), dict) else {}
        models_map = stats.get("models") if isinstance(stats.get("models"), dict) else {}
        if models_map:
            for mdata in models_map.values():
                if not isinstance(mdata, dict):
                    continue
                toks = mdata.get("tokens") if isinstance(mdata.get("tokens"), dict) else {}
                if toks:
                    tokens_seen = True
                    p_tok = _safe_int(toks.get("prompt") or toks.get("input"))
                    c_tok = _safe_int(toks.get("candidates") or toks.get("output"))
                    t_tok = _safe_int(toks.get("thoughts") or toks.get("thinking"))
                    cached = _safe_int(toks.get("cached"))
                    tot = _safe_int(toks.get("total"))
                    input_tokens += p_tok
                    output_tokens += c_tok
                    thinking_tokens += t_tok
                    cache_read_tokens += cached
                    total_tokens += tot if tot > 0 else (p_tok + c_tok + t_tok)
                api_info = mdata.get("api") if isinstance(mdata.get("api"), dict) else {}
                num_turns += _safe_int(api_info.get("totalRequests"))
                latency_ms += float(_safe_float(api_info.get("totalLatencyMs"), 0.0) or 0.0)
        elif isinstance(payload.get("usage"), dict):
            usage = payload["usage"]
            tokens_seen = True
            input_tokens = _safe_int(usage.get("input_tokens") or usage.get("prompt_tokens"))
            output_tokens = _safe_int(usage.get("output_tokens") or usage.get("candidates_tokens"))
            thinking_tokens = _safe_int(usage.get("thinking_tokens") or usage.get("thoughts_tokens"))
            cache_read_tokens = _safe_int(usage.get("cache_read_tokens") or usage.get("cached_tokens"))
            total_tokens = _safe_int(
                usage.get("total_tokens"),
                input_tokens + output_tokens + thinking_tokens,
            )
            num_turns = _safe_int(payload.get("num_turns"), 1)

        response = str(payload.get("response") or payload.get("result") or "")
        if num_turns == 0 and response:
            num_turns = 1
        duration_seconds = round(latency_ms / 1000.0, 3) if latency_ms > 0 else round(elapsed, 3)

        err_field = payload.get("error")
        err_msg = ""
        if isinstance(err_field, dict):
            err_msg = str(err_field.get("message") or json.dumps(err_field, ensure_ascii=True))
        elif err_field:
            err_msg = str(err_field)

        if err_msg or returncode != 0:
            combined = " | ".join(p for p in (err_msg, stderr.strip()) if p)
            status = "TIMEOUT" if _contains_timeout(combined) else "DRIVER_ERROR"
            error_excerpt = (combined or f"gemini error (exit={returncode})")[:300]
        else:
            status = "SUCCESS"
            error_excerpt = ""

        return DriverOutput(
            status=status,
            exit_code=returncode if (status == "SUCCESS" or returncode != 0) else 1,
            response=response,
            duration_seconds=duration_seconds,
            num_turns=num_turns,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            thinking_tokens=thinking_tokens,
            cache_read_tokens=cache_read_tokens,
            total_tokens=total_tokens,
            error_excerpt=error_excerpt,
            raw_stdout=stdout,
            raw_stderr=stderr,
            tokens_available=tokens_seen,
        )

    def _invoke(
        self,
        cwd: Path,
        prompt: str,
        model: str | None,
        timeout_sec: int,
        extra_env: dict[str, str] | None = None,
        *,
        mode: str = "auto",
    ) -> DriverOutput:
        cmd = self.build_command(prompt=prompt, model=model, mode=mode)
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
            return _timeout_output("gemini", timeout_sec + 15, time.monotonic() - started, exc)
        except FileNotFoundError:
            return _missing_binary_output("gemini", self.gemini_bin, time.monotonic() - started)

        return self.parse_gemini_json(
            proc.stdout,
            elapsed=time.monotonic() - started,
            returncode=proc.returncode,
            stderr=proc.stderr,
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
            model=model or None,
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
            model=model or None,
            timeout_sec=timeout_sec,
            extra_env=None,
            mode="plan",
        )


class CustomCommandDriver:
    """Generic stdlib-only custom command driver using `shlex.split` and `shell=False`."""

    name = "custom"

    def __init__(self, driver_cmd: str) -> None:
        if not isinstance(driver_cmd, str) or not driver_cmd.strip():
            raise ValueError("CustomCommandDriver requires a non-empty --driver-cmd string")
        tokens = shlex.split(driver_cmd)
        if not tokens:
            raise ValueError("CustomCommandDriver parsed an empty command from --driver-cmd")
        self.driver_cmd = driver_cmd
        self.template_tokens = tokens

    def build_command(
        self,
        *,
        prompt_file: Path,
        workdir: Path,
        model: str,
        mode: str,
        harness_file: Path | str,
    ) -> list[str]:
        subs = {
            "{prompt_file}": str(prompt_file),
            "{workdir}": str(workdir),
            "{model}": str(model or ""),
            "{mode}": str(mode),
            "{harness_file}": str(harness_file),
        }
        out: list[str] = []
        for tok in self.template_tokens:
            replaced = tok
            for placeholder, value in subs.items():
                if placeholder in replaced:
                    replaced = replaced.replace(placeholder, value)
            out.append(replaced)
        return out

    @staticmethod
    def parse_custom_output(
        stdout: str,
        *,
        elapsed: float,
        returncode: int,
        stderr: str = "",
    ) -> DriverOutput:
        payload = _extract_last_json_object(stdout)
        tokens_available = False
        input_tokens = 0
        output_tokens = 0
        thinking_tokens = 0
        cache_read_tokens = 0
        total_tokens = 0
        num_turns = 1
        cost_usd: float | None = None
        response = (stdout or "").strip()
        duration_seconds = round(elapsed, 3)

        if payload is not None:
            usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
            if "total_tokens" in payload or "total_tokens" in usage or "input_tokens" in usage or "output_tokens" in usage:
                tokens_available = True
                input_tokens = _safe_int(usage.get("input_tokens") if usage else payload.get("input_tokens"))
                output_tokens = _safe_int(usage.get("output_tokens") if usage else payload.get("output_tokens"))
                thinking_tokens = _safe_int(usage.get("thinking_tokens") if usage else payload.get("thinking_tokens"))
                cache_read_tokens = _safe_int(usage.get("cache_read_tokens") if usage else payload.get("cache_read_tokens"))
                raw_tot = usage.get("total_tokens") if "total_tokens" in usage else payload.get("total_tokens")
                total_tokens = (
                    _safe_int(raw_tot)
                    if raw_tot is not None
                    else (input_tokens + output_tokens + thinking_tokens)
                )
            if payload.get("num_turns") is not None:
                num_turns = _safe_int(payload.get("num_turns"), 1)
            if payload.get("duration_seconds") is not None:
                d = _safe_float(payload.get("duration_seconds"))
                if d is not None and d > 0:
                    duration_seconds = round(d, 3)
            cost_usd = _safe_float(
                payload.get("cost_usd")
                if payload.get("cost_usd") is not None
                else payload.get("total_cost_usd")
            )
            if isinstance(payload.get("response"), str):
                response = payload["response"]
            elif isinstance(payload.get("result"), str):
                response = payload["result"]

        if returncode != 0:
            snippet = (stderr or stdout or f"custom command exited {returncode}").strip()[:280]
            status = "TIMEOUT" if _contains_timeout(snippet) else "DRIVER_ERROR"
            error_excerpt = snippet
        else:
            status = "SUCCESS"
            error_excerpt = ""

        return DriverOutput(
            status=status,
            exit_code=returncode,
            response=response,
            duration_seconds=duration_seconds,
            num_turns=num_turns,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            thinking_tokens=thinking_tokens,
            cache_read_tokens=cache_read_tokens,
            total_tokens=total_tokens,
            error_excerpt=error_excerpt,
            raw_stdout=stdout,
            raw_stderr=stderr,
            cost_usd=cost_usd,
            tokens_available=tokens_available,
        )

    def _invoke(
        self,
        cwd: Path,
        prompt: str,
        model: str,
        timeout_sec: int,
        extra_env: dict[str, str] | None,
        harness: HarnessSnapshot,
        *,
        mode: str,
    ) -> DriverOutput:
        with tempfile.TemporaryDirectory(prefix="agentmd_custom_") as tmp_dir:
            prompt_file = Path(tmp_dir) / "prompt.txt"
            prompt_file.write_text(prompt, encoding="utf-8")

            target_rel = str(harness.meta.get("target_file") or "")
            harness_file: Path | str = ""
            if target_rel and (cwd / target_rel).is_file():
                harness_file = cwd / target_rel
            elif (cwd / "AGENTS.md").is_file():
                harness_file = cwd / "AGENTS.md"
            elif (cwd / "CLAUDE.md").is_file():
                harness_file = cwd / "CLAUDE.md"
            else:
                # Provide a temporary snapshot if target harness file is not on disk.
                hf = Path(tmp_dir) / "harness.md"
                hf.write_text(
                    harness.files.get("target_markdown")
                    or harness.files.get("coding_session.md", ""),
                    encoding="utf-8",
                )
                harness_file = hf

            cmd = self.build_command(
                prompt_file=prompt_file,
                workdir=cwd,
                model=model,
                mode=mode,
                harness_file=harness_file,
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
                return _timeout_output("custom", timeout_sec + 15, time.monotonic() - started, exc)
            except FileNotFoundError:
                return _missing_binary_output("custom", cmd[0], time.monotonic() - started)

            return self.parse_custom_output(
                proc.stdout,
                elapsed=time.monotonic() - started,
                returncode=proc.returncode,
                stderr=proc.stderr,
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
            harness=harness,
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
            harness=current_harness,
            mode="plan",
        )


def get_driver(
    name: str,
    *,
    driver_cmd: str | None = None,
    safe_mode: bool = True,
    effort: str | None = None,
    **kwargs: Any,
) -> Driver:
    """Instantiate a driver by canonical name."""
    key = (name or "").strip().lower()
    if key == "agy":
        return AgyDriver(agy_bin=str(kwargs.get("agy_bin", "agy")))
    if key == "claude":
        return ClaudeDriver(
            claude_bin=str(kwargs.get("claude_bin", "claude")),
            safe_mode=safe_mode,
            effort=effort,
            permission_mode=str(kwargs.get("permission_mode", "auto")),
        )
    if key == "codex":
        return CodexDriver(
            codex_bin=str(kwargs.get("codex_bin", "codex")),
            effort=effort,
        )
    if key == "opencode":
        return OpenCodeDriver(
            opencode_bin=str(kwargs.get("opencode_bin", "opencode")),
        )
    if key == "gemini":
        return GeminiDriver(
            gemini_bin=str(kwargs.get("gemini_bin", "gemini")),
        )
    if key == "custom":
        if not driver_cmd:
            raise ValueError("Driver 'custom' requires --driver-cmd")
        return CustomCommandDriver(driver_cmd=driver_cmd)
    if key == "mock":
        return MockDriver(
            task_rule=kwargs.get("task_rule"),
            meta_script=kwargs.get("meta_script"),
            invoke_wrapper_when_referenced=bool(kwargs.get("invoke_wrapper_when_referenced", True)),
        )
    raise ValueError(f"Unsupported driver '{name}'; valid choices: {', '.join(DRIVER_NAMES)}")


def detect_drivers() -> list[dict[str, Any]]:
    """Detect installed CLI binaries and return structured driver availability metadata."""
    rows: list[dict[str, Any]] = []
    for name, binary, description in _CLI_DRIVER_BINS:
        found = shutil.which(binary)
        rows.append(
            {
                "name": name,
                "binary": binary,
                "available": found is not None,
                "status": "available" if found is not None else "unavailable",
                "resolved_path": found or "",
                "description": description,
            }
        )
    rows.append(
        {
            "name": "custom",
            "binary": "<--driver-cmd>",
            "available": True,
            "status": "available",
            "resolved_path": "",
            "description": "Custom shell=False command with {prompt_file}/{workdir}/{model}/{mode}/{harness_file}",
        }
    )
    rows.append(
        {
            "name": "mock",
            "binary": "<builtin>",
            "available": True,
            "status": "available",
            "resolved_path": "",
            "description": "Deterministic offline Markdown-aware simulator",
        }
    )
    return rows
