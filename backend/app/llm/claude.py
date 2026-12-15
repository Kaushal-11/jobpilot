"""The only module that calls Claude: Claude Code headless (`claude -p`) on the Pro plan.

Each call names its agent step, gets an explicit list of built-in tools (none by default)
and a timeout. Prompts go in on stdin, so long job descriptions never hit the Windows
command-line limit. The CLI answers with one JSON object (`--output-format json`).

`run_structured` additionally parses the reply as JSON, validates it with a Pydantic
model (plus an optional `check` done in code, for rules that need outside data) and
retries once with the error before giving up.
"""

import json
import logging
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import get_settings

log = logging.getLogger("jobpilot.llm")

T = TypeVar("T", bound=BaseModel)

# Phrases the CLI uses when the Pro plan's usage window is used up.
_USAGE_LIMIT = re.compile(
    r"usage limit|limit reached|rate.?limit|out of (extra )?usage"
    r"|hit your [\w -]*limit|\d+-hour limit|weekly limit",
    re.I,
)
_RESET_HINT = re.compile(r"resets?\s+(?:at\s+)?([^.\n|]+)|\|(\d{9,})", re.I)


class ClaudeError(Exception):
    """A `claude -p` call failed. `step` is the agent step that made the call."""

    def __init__(self, step: str, message: str) -> None:
        self.step = step
        super().__init__(f"[{step}] {message}")


class ClaudeTimeout(ClaudeError):
    pass


class ClaudeUsageLimit(ClaudeError):
    """The Pro usage limit was hit. The job must pause, not fail."""

    def __init__(self, step: str, message: str, resets_at: str | None = None) -> None:
        self.resets_at = resets_at
        super().__init__(step, message)


class ClaudeOutputInvalid(ClaudeError):
    pass


@dataclass(frozen=True)
class ClaudeResult:
    text: str
    session_id: str | None
    duration_s: float


# (command, stdin, timeout_s, cwd) -> completed process. Tests replace this.
ProcessRunner = Callable[[list[str], str, float, Path], "subprocess.CompletedProcess[str]"]


def _subprocess_runner(
    cmd: list[str], stdin: str, timeout_s: float, cwd: Path
) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(  # fixed argv, no shell
        cmd,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        cwd=cwd,
        check=False,
    )


def resolve_claude_bin(name: str) -> str:
    """Full path of the CLI (on Windows it is usually `claude.cmd` or `claude.exe`)."""
    found = shutil.which(name)
    return found if found else name


def build_command(
    claude_bin: str, allowed_tools: Sequence[str], model: str | None = None
) -> list[str]:
    tools = ",".join(allowed_tools)
    cmd = [
        claude_bin,
        "-p",
        "--output-format",
        "json",
        "--no-session-persistence",
        "--strict-mcp-config",
        # Only these built-in tools exist for this call ("" means none).
        "--tools",
        tools,
    ]
    if allowed_tools:
        cmd += ["--allowedTools", tools]
    if model:
        cmd += ["--model", model]
    return cmd


def _usage_limit_reset(text: str) -> str | None:
    match = _RESET_HINT.search(text)
    if match is None:
        return None
    return (match.group(1) or match.group(2) or "").strip() or None


def _parse_cli_output(step: str, proc: "subprocess.CompletedProcess[str]") -> dict[str, Any]:
    stdout = (proc.stdout or "").strip()
    try:
        payload = json.loads(stdout) if stdout else None
    except json.JSONDecodeError:
        payload = None

    if not isinstance(payload, dict):
        detail = (proc.stderr or stdout or "no output").strip()[-500:]
        if _USAGE_LIMIT.search(detail):
            raise ClaudeUsageLimit(step, detail, _usage_limit_reset(detail))
        raise ClaudeError(step, f"claude exited with code {proc.returncode}: {detail}")

    if payload.get("is_error") or payload.get("subtype") not in (None, "success"):
        detail = str(payload.get("result") or payload.get("subtype") or "unknown error")
        if _USAGE_LIMIT.search(detail):
            raise ClaudeUsageLimit(step, detail, _usage_limit_reset(detail))
        raise ClaudeError(step, detail[:500])
    return payload


def run_claude(
    step: str,
    prompt: str,
    *,
    allowed_tools: Sequence[str] = (),
    timeout_s: float | None = None,
    runner: ProcessRunner | None = None,
) -> ClaudeResult:
    """Run one `claude -p` call and return its text answer.

    Raises ClaudeTimeout, ClaudeUsageLimit or ClaudeError.
    """
    settings = get_settings()
    timeout = timeout_s if timeout_s is not None else settings.claude_timeout_s
    cmd = build_command(
        resolve_claude_bin(settings.claude_bin), allowed_tools, settings.claude_model
    )
    settings.claude_workdir.mkdir(parents=True, exist_ok=True)
    run = runner or _subprocess_runner

    start = time.monotonic()
    ok = False
    try:
        try:
            proc = run(cmd, prompt, timeout, settings.claude_workdir)
        except subprocess.TimeoutExpired as exc:
            raise ClaudeTimeout(step, f"no answer within {timeout:.0f} s") from exc
        except OSError as exc:
            raise ClaudeError(step, f"could not start claude: {exc}") from exc
        payload = _parse_cli_output(step, proc)
        ok = True
    finally:
        log.info(
            "claude step=%s tools=%s duration=%.1fs ok=%s",
            step,
            ",".join(allowed_tools) or "none",
            time.monotonic() - start,
            ok,
        )

    return ClaudeResult(
        text=str(payload.get("result") or ""),
        session_id=payload.get("session_id"),
        duration_s=time.monotonic() - start,
    )


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def extract_json(text: str) -> Any:
    """Parse the JSON object in a model reply: bare, fenced in ```json, or amid prose."""
    candidates = [text.strip()]
    candidates += [m.strip() for m in _FENCE.findall(text)]
    first, last = text.find("{"), text.rfind("}")
    if 0 <= first < last:
        candidates.append(text[first : last + 1])
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    raise ValueError("The reply contains no valid JSON object.")


def _retry_prompt(prompt: str, error: str) -> str:
    return (
        f"{prompt}\n\n"
        "Your previous answer could not be used:\n"
        f"{error[:1500]}\n\n"
        "Answer again with only the corrected JSON object."
    )


def run_structured(
    step: str,
    prompt: str,
    schema: type[T],
    *,
    allowed_tools: Sequence[str] = (),
    timeout_s: float | None = None,
    runner: ProcessRunner | None = None,
    check: Callable[[T], None] | None = None,
) -> T:
    """Run a step whose answer must be a JSON object matching `schema`.

    `check` may raise ValueError for problems Pydantic cannot see (e.g. a fact reference
    that does not exist). One retry with the parse, validation or check error; then
    ClaudeOutputInvalid.
    """
    current = prompt
    last_error = ""
    for attempt in (1, 2):
        result = run_claude(
            step, current, allowed_tools=allowed_tools, timeout_s=timeout_s, runner=runner
        )
        try:
            parsed = schema.model_validate(extract_json(result.text))
            if check is not None:
                check(parsed)
            return parsed
        except (ValueError, ValidationError) as exc:
            last_error = str(exc)
            log.warning("claude step=%s attempt=%d invalid output: %s", step, attempt, exc)
            current = _retry_prompt(prompt, last_error)
    raise ClaudeOutputInvalid(step, f"invalid output after retry: {last_error[:500]}")
