"""The profile (`cv/profile.yaml`) drives names, CV files and the project slots."""

from collections.abc import Iterator
from pathlib import Path

import pytest

import app.profile as profile_mod
from app.agent.tailor import _limits
from app.llm.prompts import PROMPTS_DIR, load_prompt
from app.profile import Profile, ProfileError, ProjectSlot, load_profile
from app.tools.latex.rules import (
    bullet_count,
    bullet_word_range,
    check_project_slots,
    kind_of_name,
    word_limits,
)
from app.tools.latex.texdoc import TexDocument
from tests.latex_fixtures import compliant_cv, master_doc

OTHER = Profile(
    name="Sam Roe",
    cv_file="Sam_Roe_CV.tex",
    project_slots=(ProjectSlot(words=(50, 60), bullets=2), ProjectSlot(words=(40, 50))),
    pinned_projects=("MediBot",),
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
    assert profile.slot_count == 3 and profile.pinned_projects == ()
    assert [s.words for s in profile.project_slots] == [(50, 60), (40, 50), (30, 40)]


def test_missing_profile_stops_with_a_clear_message(tmp_path: Path) -> None:
    with pytest.raises(ProfileError, match="init_profile"):
        load_profile(tmp_path / "profile.yaml")


def test_invalid_profile_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "profile.yaml"
    path.write_text("name: X\ncv_file: x.tex\nunknown: 1\n", encoding="utf-8")
    with pytest.raises(ProfileError, match="not a valid profile"):
        load_profile(path)


def test_profile_with_locked_projects_still_loads(tmp_path: Path) -> None:
    """Profiles written before slots: slot 1 plus one slot per locked project, pinned."""
    path = tmp_path / "profile.yaml"
    path.write_text(
        "name: X Y\ncv_file: x.tex\njd_project_words: [50, 60]\nlocked_projects:\n"
        "  - name: PrepArc\n    words: [30, 40]\n    bullets: 2\n    bullet_words: [18, 20]\n"
        "  - name: HealAI\n    words: [40, 50]\n",
        encoding="utf-8",
    )
    profile = load_profile(path)
    assert [s.words for s in profile.project_slots] == [(50, 60), (30, 40), (40, 50)]
    assert profile.project_slots[1].bullet_words == (18, 20)
    assert profile.pinned_projects == ("PrepArc", "HealAI")


def test_more_pinned_than_slots_is_refused() -> None:
    with pytest.raises(ValueError, match="more pinned projects"):
        Profile(
            name="A B",
            cv_file="a.tex",
            project_slots=(ProjectSlot(words=(1, 2)),),
            pinned_projects=("X", "Y"),
        )


def test_slot_text() -> None:
    slot = ProjectSlot(words=(30, 40), bullets=2, bullet_words=(18, 20))
    assert slot.limit_text() == "30-40 words as two bullets of about 18-20 words each"


def test_limits_follow_the_position(other_profile: Profile) -> None:
    assert word_limits(0) == (50, 60) and bullet_count(0) == 2
    assert word_limits(1) == (40, 50) and bullet_count(1) is None
    assert word_limits(2) is None and bullet_word_range(1) is None


def test_project_rules_follow_the_profile(other_profile: Profile) -> None:
    rules = other_profile.project_rules()
    assert "- Up to two project slots." in rules and "best match in slot 1" in rules
    assert "- MediBot always takes one of the slots." in rules
    assert "The Demo Project project in the master CV is a placeholder" in rules
    assert "slot 2 40-50 words." in rules


def test_prompts_use_the_profile(other_profile: Profile) -> None:
    values = dict(jd_text="x", facts="f", cv_text="c", language="English", company="Co")
    text = load_prompt(
        "cover_letter", PROMPTS_DIR, **values, gap_summary="g", max_words="300", role="r"
    )
    assert "for Sam Roe." in text and "Alex" not in text
    assert _limits(2) == "slot 1: 50-60 words as two bullets; slot 2: 40-50 words"


def test_kinds_and_slots_follow_the_profile(other_profile: Profile) -> None:
    assert kind_of_name("Demo Project: Something") == "placeholder"
    assert kind_of_name("InterviewKit AI-Based Interview System") == "project"
    assert "The MediBot project is missing." not in _messages(compliant_cv())
    # The master still has the placeholder: three projects for this profile's two slots.
    assert "3 projects; the CV has 2 project slots." in _messages(master_doc())
    assert "The MediBot project is missing." in _messages(compliant_cv().without_project(1))


def _messages(doc: TexDocument) -> list[str]:
    return [v.message for v in check_project_slots(doc)]
