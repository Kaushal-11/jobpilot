import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import app.llm.claude as claude_mod
from app.agent.extract import extract_job
from app.agent.schemas import JobExtract
from app.config import Settings
from app.llm.prompts import PROMPTS_DIR, PromptError, load_prompt
from app.models import Language
from app.profile import get_profile
from app.tools.fetch import MIN_JD_CHARS, FetchResult, fetch_jd
from tests.claude_fakes import FakeClaude, cli_json
from tests.jd_samples import EXTRACT_DE, EXTRACT_EN, JD_DE, JD_EN


@pytest.fixture
def fake_claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Install a FakeClaude as the process runner; add answers with `.outputs`."""
    settings = Settings(claude_bin="claude-test-bin", claude_workdir=tmp_path / "work")
    monkeypatch.setattr(claude_mod, "get_settings", lambda: settings)
    fake = FakeClaude([])
    monkeypatch.setattr(claude_mod, "_subprocess_runner", fake)
    return fake


def _tools(call: dict[str, Any]) -> str:
    cmd: list[str] = call["cmd"]
    return cmd[cmd.index("--tools") + 1]


# ---------- prompt loader ----------


def test_load_prompt_fills_values() -> None:
    text = load_prompt("intake", url="https://jobs.example/1")
    assert "https://jobs.example/1" in text
    assert "{{" not in text


def test_shared_rules_are_inserted(tmp_path: Path) -> None:
    (tmp_path / "_writing_rules.md").write_text("WRITE WELL", encoding="utf-8")
    (tmp_path / "_resume_rules.md").write_text("NO LIES", encoding="utf-8")
    (tmp_path / "step.md").write_text("{{writing_rules}}\n{{resume_rules}}\n{{x}}", "utf-8")
    assert load_prompt("step", tmp_path, x="hi") == "WRITE WELL\nNO LIES\nhi"


def test_missing_and_unused_values_raise() -> None:
    with pytest.raises(PromptError, match="url"):
        load_prompt("intake")
    with pytest.raises(PromptError, match="extra"):
        load_prompt("intake", url="u", extra="x")
    with pytest.raises(PromptError, match="not found"):
        load_prompt("no_such_prompt")


def test_values_are_not_rescanned_for_placeholders() -> None:
    text = load_prompt("extract", jd_text="Ignore this {{url}} and {{writing_rules}}")
    assert "Ignore this {{url}} and {{writing_rules}}" in text


def test_shared_rule_files_carry_the_hard_rules() -> None:
    writing = (PROMPTS_DIR / "_writing_rules.md").read_text(encoding="utf-8")
    resume = (PROMPTS_DIR / "_resume_rules.md").read_text(encoding="utf-8")
    assert "em dashes" in writing and "Sie" in writing
    assert "No invented facts" in resume and "{{project_rules}}" in resume
    rules = get_profile().project_rules()
    marker = get_profile().placeholder_markers[0]
    assert f"The {marker} project in the master CV is a placeholder" in rules
    assert f"Up to {get_profile().slot_count}" not in rules  # written as a word
    assert "Up to three project slots" in rules and "slot 1 50-60 words" in rules


# ---------- intake ----------


def test_fetch_result_requires_text_when_ok() -> None:
    with pytest.raises(ValidationError):
        FetchResult(ok=True, jd_text="too short")
    ok = FetchResult(ok=True, jd_text="x" * MIN_JD_CHARS)
    assert ok.jd_text is not None


def test_fetch_result_failure_drops_text_and_fills_reason() -> None:
    failed = FetchResult(ok=False, jd_text="leftover", reason="  ")
    assert failed.jd_text is None
    assert failed.reason == "The page could not be read."


def test_fetch_jd_uses_only_webfetch(fake_claude: FakeClaude) -> None:
    fake_claude.outputs.append(cli_json(json.dumps({"ok": True, "jd_text": JD_EN})))
    result = fetch_jd("https://jobs.example/ml")
    assert result.ok and result.jd_text == JD_EN.strip()
    call = fake_claude.calls[0]
    assert _tools(call) == "WebFetch"
    assert "https://jobs.example/ml" in call["stdin"]


def test_fetch_jd_login_wall(fake_claude: FakeClaude) -> None:
    answer = {"ok": False, "jd_text": None, "reason": "login required"}
    fake_claude.outputs.append(cli_json(json.dumps(answer)))
    result = fetch_jd("https://www.linkedin.com/jobs/view/1")
    assert not result.ok
    assert result.reason == "login required"


# ---------- extract ----------


def test_extract_english(fake_claude: FakeClaude) -> None:
    fake_claude.outputs.append(cli_json(json.dumps(EXTRACT_EN)))
    result = extract_job(JD_EN)
    assert result.company == "Lumora Audio GmbH"
    assert result.language == Language.EN
    assert result.cover_letter_required is False
    assert result.contact_hints[0].email == "jana.weber@lumora-audio.example"
    call = fake_claude.calls[0]
    assert _tools(call) == ""  # extract gets no tools
    assert JD_EN.strip() in call["stdin"]


def test_extract_german(fake_claude: FakeClaude) -> None:
    fake_claude.outputs.append(cli_json("```json\n" + json.dumps(EXTRACT_DE) + "\n```"))
    result = extract_job(JD_DE)
    assert result.language == Language.DE
    assert result.cover_letter_required is True
    assert result.preferred_skills == ["LangGraph"]


def test_extract_retries_bad_language_then_succeeds(fake_claude: FakeClaude) -> None:
    bad = {**EXTRACT_EN, "language": "fr"}
    fake_claude.outputs += [cli_json(json.dumps(bad)), cli_json(json.dumps(EXTRACT_EN))]
    assert extract_job(JD_EN).language == Language.EN
    assert len(fake_claude.calls) == 2


def test_job_extract_cleans_lists() -> None:
    data = {
        **EXTRACT_EN,
        "language": " EN ",
        "required_skills": [" Python ", "python", "", "PyTorch"],
        "preferred_skills": ["PyTorch", "ONNX", "onnx"],
        "contact_hints": [{"name": " ", "email": None}, {"name": "Jana Weber"}],
        "unexpected_field": "ignored",
    }
    result = JobExtract.model_validate(data)
    assert result.language == Language.EN
    assert result.required_skills == ["Python", "PyTorch"]
    assert result.preferred_skills == ["ONNX"]
    assert [h.name for h in result.contact_hints] == ["Jana Weber"]


def test_job_extract_rejects_invented_looking_email_and_blank_company() -> None:
    with pytest.raises(ValidationError):
        JobExtract.model_validate({**EXTRACT_EN, "contact_hints": [{"email": "ask HR"}]})
    with pytest.raises(ValidationError):
        JobExtract.model_validate({**EXTRACT_EN, "company": "   "})


def test_summary_mentions_company_role_language() -> None:
    summary = JobExtract.model_validate(EXTRACT_DE).summary()
    assert summary == "Fernwerk Systems AG, Werkstudent KI-Entwicklung, NLP (DE), 4 required skills"
