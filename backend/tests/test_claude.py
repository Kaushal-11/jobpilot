import json
import logging
import subprocess
from pathlib import Path

import pytest
from pydantic import BaseModel

import app.llm.claude as claude_mod
from app.config import Settings
from app.llm.claude import (
    ClaudeError,
    ClaudeOutputInvalid,
    ClaudeTimeout,
    ClaudeUsageLimit,
    build_command,
    extract_json,
    run_claude,
    run_structured,
)
from tests.claude_fakes import FakeClaude, cli_json


@pytest.fixture(autouse=True)
def _settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    settings = Settings(
        claude_bin="claude-test-bin", claude_timeout_s=42, claude_workdir=tmp_path / "work"
    )
    monkeypatch.setattr(claude_mod, "get_settings", lambda: settings)
    return settings


class Answer(BaseModel):
    company: str
    score: int


# ---------- command line ----------


def test_build_command_with_tools() -> None:
    cmd = build_command("claude", ["WebFetch"])
    assert cmd[:4] == ["claude", "-p", "--output-format", "json"]
    assert cmd[cmd.index("--tools") + 1] == "WebFetch"
    assert cmd[cmd.index("--allowedTools") + 1] == "WebFetch"
    assert "--no-session-persistence" in cmd
    assert "--strict-mcp-config" in cmd
    assert "--model" not in cmd


def test_build_command_without_tools_disables_all() -> None:
    cmd = build_command("claude", [], model="sonnet")
    assert cmd[cmd.index("--tools") + 1] == ""
    assert "--allowedTools" not in cmd
    assert cmd[cmd.index("--model") + 1] == "sonnet"


def test_prompt_goes_through_stdin_not_argv(_settings: Settings) -> None:
    fake = FakeClaude([cli_json("hello")])
    result = run_claude("intake", "SECRET PROMPT TEXT", allowed_tools=["WebFetch"], runner=fake)

    assert result.text == "hello"
    assert result.session_id == "sess-test"
    call = fake.calls[0]
    assert call["stdin"] == "SECRET PROMPT TEXT"
    assert all("SECRET" not in part for part in call["cmd"])
    assert call["timeout_s"] == 42
    assert call["cwd"] == _settings.claude_workdir
    assert _settings.claude_workdir.is_dir()


def test_explicit_timeout_overrides_setting() -> None:
    fake = FakeClaude([cli_json("x")])
    run_claude("extract", "p", timeout_s=7, runner=fake)
    assert fake.calls[0]["timeout_s"] == 7


def test_logs_step_and_duration_without_prompt(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="jobpilot.llm")
    run_claude("extract", "private prompt", runner=FakeClaude([cli_json("x")]))
    text = caplog.text
    assert "step=extract" in text
    assert "duration=" in text
    assert "ok=True" in text
    assert "private prompt" not in text


# ---------- failures ----------


def test_timeout_raises_claude_timeout() -> None:
    fake = FakeClaude([subprocess.TimeoutExpired(cmd="claude", timeout=1)])
    with pytest.raises(ClaudeTimeout) as info:
        run_claude("intake", "p", runner=fake)
    assert info.value.step == "intake"


def test_missing_binary_raises_claude_error() -> None:
    fake = FakeClaude([FileNotFoundError("claude not found")])
    with pytest.raises(ClaudeError, match="could not start"):
        run_claude("intake", "p", runner=fake)


def test_error_result_raises_claude_error() -> None:
    fake = FakeClaude([cli_json("Something broke", is_error=True)])
    with pytest.raises(ClaudeError, match="Something broke") as info:
        run_claude("extract", "p", runner=fake)
    assert not isinstance(info.value, ClaudeUsageLimit)


def test_max_turns_subtype_is_an_error() -> None:
    fake = FakeClaude([cli_json("", subtype="error_max_turns")])
    with pytest.raises(ClaudeError, match="error_max_turns"):
        run_claude("extract", "p", runner=fake)


@pytest.mark.parametrize(
    ("text", "resets"),
    [
        ("Claude AI usage limit reached|1765900800", "1765900800"),
        ("5-hour limit reached ∙ resets 3pm (Europe/Berlin)", "3pm (Europe/Berlin)"),
        (
            "You've hit your 5-hour limit · resets 12:30am (Europe/Berlin)",
            "12:30am (Europe/Berlin)",
        ),
        ("You've hit your weekly limit", None),
        ("You're out of extra usage", None),
    ],
)
def test_usage_limit_in_result(text: str, resets: str | None) -> None:
    fake = FakeClaude([cli_json(text, is_error=True)])
    with pytest.raises(ClaudeUsageLimit) as info:
        run_claude("intake", "p", runner=fake)
    assert info.value.resets_at == resets


def test_usage_limit_on_plain_stdout() -> None:
    fake = FakeClaude(["Claude AI usage limit reached|1765900800"], returncode=1)
    with pytest.raises(ClaudeUsageLimit):
        run_claude("intake", "p", runner=fake)


def test_non_json_output_raises_with_exit_code() -> None:
    fake = FakeClaude(["segfault or something"], returncode=3)
    with pytest.raises(ClaudeError, match="code 3"):
        run_claude("intake", "p", runner=fake)


# ---------- JSON extraction ----------


@pytest.mark.parametrize(
    "text",
    [
        '{"company": "Acme", "score": 3}',
        'Here you go:\n```json\n{"company": "Acme", "score": 3}\n```',
        'Sure. {"company": "Acme", "score": 3} Done.',
    ],
)
def test_extract_json_variants(text: str) -> None:
    assert extract_json(text) == {"company": "Acme", "score": 3}


def test_extract_json_rejects_prose() -> None:
    with pytest.raises(ValueError):
        extract_json("I could not find anything.")


# ---------- structured output ----------


def test_run_structured_valid_first_time() -> None:
    fake = FakeClaude([cli_json(json.dumps({"company": "Acme", "score": 3}))])
    result = run_structured("extract", "p", Answer, runner=fake)
    assert result == Answer(company="Acme", score=3)
    assert len(fake.calls) == 1


def test_run_structured_retries_once_with_the_error() -> None:
    fake = FakeClaude(
        [
            cli_json('{"company": "Acme"}'),
            cli_json('{"company": "Acme", "score": 5}'),
        ]
    )
    result = run_structured("extract", "ORIGINAL", Answer, runner=fake)
    assert result.score == 5
    retry_prompt = fake.calls[1]["stdin"]
    assert retry_prompt.startswith("ORIGINAL")
    assert "score" in retry_prompt
    assert "Field required" in retry_prompt


def test_run_structured_fails_after_one_retry() -> None:
    fake = FakeClaude([cli_json("no json here"), cli_json('{"company": 1}')])
    with pytest.raises(ClaudeOutputInvalid) as info:
        run_structured("extract", "p", Answer, runner=fake)
    assert info.value.step == "extract"
    assert len(fake.calls) == 2


def test_run_structured_does_not_retry_usage_limit() -> None:
    fake = FakeClaude([cli_json("usage limit reached", is_error=True)])
    with pytest.raises(ClaudeUsageLimit):
        run_structured("extract", "p", Answer, runner=fake)
    assert len(fake.calls) == 1
