from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import get_settings
from app.tools.facts import Facts, load_facts, missing_projects
from app.tools.latex.diff import Op, diff_cv, word_diff
from tests.latex_fixtures import compliant_cv, master_doc

# ---------- word diff ----------


def test_word_diff_merges_runs() -> None:
    chunks = word_diff("Tuned Whisper to 0.23 WER", "Fine-tuned Whisper-Small to 0.23 WER")
    assert [(c.op, c.text) for c in chunks] == [
        (Op.DELETE, "Tuned Whisper"),
        (Op.INSERT, "Fine-tuned Whisper-Small"),
        (Op.EQUAL, "to 0.23 WER"),
    ]


def test_identical_documents_have_no_diff() -> None:
    assert diff_cv(master_doc(), master_doc()) == []


def test_diff_of_tailored_cv() -> None:
    diffs = {d.location: d for d in diff_cv(master_doc(), compliant_cv())}
    removed = [loc for loc in diffs if loc.startswith("Project 'AgentOps") and "(removed)" in loc]
    assert removed, list(diffs)
    assert all(c.op is Op.DELETE for loc in removed for c in diffs[loc].chunks)

    interviewkit = diffs["Project 'InterviewKit AI-Based Interview System' / bullet 1"]
    assert interviewkit.words_added > 0 and interviewkit.words_removed > 0
    # Unchanged experience bullets are not reported.
    assert not any(loc.startswith("Experience 'Research Intern, Speech") for loc in diffs)
    assert any(loc.startswith("Experience 'Research Intern, Language") for loc in diffs)


def test_diff_includes_skills_and_role() -> None:
    tailored = (
        master_doc()
        .with_role("NLP Engineer")
        .with_skill_items("Concepts", ["NLP", "Machine Learning"])
    )
    locations = [d.location for d in diff_cv(master_doc(), tailored)]
    assert locations == ["Role", "Skills / Concepts"]


# ---------- facts.yaml ----------

FACTS_PATH = get_settings().facts_path


def test_real_facts_file_is_valid() -> None:
    facts = load_facts(FACTS_PATH)
    assert {e.id for e in facts.experience} == {
        "speech-lab",
        "nimbus",
        "language-lab",
        "cloudline",
    }
    assert {p.id for p in facts.projects} == {"interviewkit", "medibot"}
    assert "0.23" in (facts.experience[0].description or "")
    assert "PyTorch" in facts.all_tools()


def test_facts_reject_placeholder_and_unknown_keys() -> None:
    data = load_facts(FACTS_PATH).model_dump()
    bad = {**data, "projects": [{"id": "x", "name": "AgentOps Gateway", "tools": []}]}
    with pytest.raises(ValidationError, match="placeholder"):
        Facts.model_validate(bad)
    with pytest.raises(ValidationError):
        Facts.model_validate({**data, "surprise": 1})
    dup = {**data, "projects": data["projects"] + data["projects"][:1]}
    with pytest.raises(ValidationError, match="Duplicate"):
        Facts.model_validate(dup)


def test_certifications_and_publications_have_links() -> None:
    facts = load_facts(FACTS_PATH)
    for item in [*facts.certifications, *facts.publications]:
        assert item.url and item.url.startswith("https://"), item.name
    assert facts.publications[0].doi == "10.0000/example.2025.14"
    assert facts.person.links["github"].startswith("https://")


def test_achievement_url_must_be_http() -> None:
    data = load_facts(FACTS_PATH).model_dump()
    cert = {**data["certifications"][0], "url": "coursera.org/x"}
    with pytest.raises(ValidationError, match="http"):
        Facts.model_validate({**data, "certifications": [cert]})


def test_missing_projects(tmp_path: Path) -> None:
    facts = load_facts(FACTS_PATH)
    assert missing_projects(facts, tmp_path / "nope") == []
    (tmp_path / "speech-search.md").write_text("# Speech search", encoding="utf-8")
    (tmp_path / "_template.md").write_text("", encoding="utf-8")
    assert missing_projects(facts, tmp_path) == [tmp_path / "speech-search.md"]

    covered = facts.model_copy(
        update={
            "projects": [
                *facts.projects,
                facts.projects[0].model_copy(
                    update={"id": "ss", "source_file": "speech-search.md"}
                ),
            ]
        }
    )
    assert missing_projects(covered, tmp_path) == []
