"""The profile (`cv/profile.yaml`) drives names, CV files and the locked projects."""

from collections.abc import Iterator
from pathlib import Path

import pytest

import app.profile as profile_mod
from app.agent.tailor import TailoredCV, _limits
from app.llm.prompts import PROMPTS_DIR, load_prompt
from app.profile import LockedProject, Profile, ProfileError, load_profile
from app.tools.latex.rules import check_project_slots, kind_of_name
from tests.latex_fixtures import compliant_cv

OTHER = Profile(
    name="Sam Roe",
    cv_file="Sam_Roe_CV.tex",
    locked_projects=(LockedProject(name="MediBot", words=(40, 50)),),
    placeholder_markers=("Demo Project",),
)


@pytest.fixture
def other_profile(monkeypatch: pytest.MonkeyPatch) -> Iterator[Profile]:
    monkeypatch.setattr(profile_mod, "get_profile", lambda: OTHER)
    for mod in ("app.tools.latex.rules", "app.agent.tailor", "app.llm.prompts"):
        monkeypatch.setattr(f"{mod}.get_profile", lambda: OTHER)
    yield OTHER


def test_example_profile_loads() -> None:
    profile = profile_mod.get_profile()
    assert profile.name == "Alex Example" and profile.first_name == "Alex"
    assert profile.locked_names == ("InterviewKit", "MediBot")
    assert [p.key for p in profile.locked_projects] == ["interviewkit", "medibot"]


def test_missing_profile_stops_with_a_clear_message(tmp_path: Path) -> None:
    with pytest.raises(ProfileError, match="init_profile"):
        load_profile(tmp_path / "profile.yaml")


def test_invalid_profile_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "profile.yaml"
    path.write_text("name: X\ncv_file: x.tex\nunknown: 1\n", encoding="utf-8")
    with pytest.raises(ProfileError, match="not a valid profile"):
        load_profile(path)


def test_locked_project_text() -> None:
    p = LockedProject(name="Two Words", words=(30, 40), bullets=2, bullet_words=(18, 20))
    assert p.key == "two_words"
    assert p.limit_text() == "30-40 words as two bullets of about 18-20 words each"


def test_project_rules_follow_the_profile(other_profile: Profile) -> None:
    rules = other_profile.project_rules()
    assert "- Two project slots." in rules and "Slot 2 is always MediBot" in rules
    assert "The Demo Project project in the master CV is a placeholder" in rules
    assert "MediBot 40-50 words." in rules


def test_prompts_use_the_profile(other_profile: Profile) -> None:
    values = dict(jd_text="x", facts="f", cv_text="c", language="English", company="Co")
    text = load_prompt(
        "cover_letter", PROMPTS_DIR, **values, gap_summary="g", max_words="300", role="r"
    )
    assert "for Sam Roe." in text and "Alex" not in text
    assert _limits() == "slot 1: 50-60 words in 2 bullets; MediBot: 40-50 words"


def test_kinds_and_slots_follow_the_profile(other_profile: Profile) -> None:
    assert kind_of_name("Demo Project: Something") == "placeholder"
    assert kind_of_name("InterviewKit AI-Based Interview System") == "JD-specific"
    # With this profile only MediBot is locked; InterviewKit counts as a JD-specific project.
    messages = [v.message for v in check_project_slots(compliant_cv())]
    assert "The MediBot project is missing." not in messages


def test_tailored_cv_needs_every_locked_project(other_profile: Profile) -> None:
    project = {"tech": ["Python"], "bullets": [{"text": "Built 1 thing.", "evidence": ["x"]}]}
    cv = TailoredCV.model_validate(
        {"cvrole": "AI Engineer", "medibot": project, "experiences": [], "skills": {}}
    )
    assert list(cv.locked) == ["medibot"] and '"medibot"' in cv.as_prompt_json()
    with pytest.raises(ValueError, match="missing projects: medibot"):
        TailoredCV.model_validate({"cvrole": "AI Engineer", "experiences": [], "skills": {}})
