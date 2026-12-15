from pathlib import Path

import pytest

from app.tools.latex.texdoc import TexDocument, TexEditError, TexParseError
from tests.latex_fixtures import MASTER_DIR, MASTER_TEX, master_doc


def test_parse_and_write_is_lossless(tmp_path: Path) -> None:
    doc = master_doc()
    out = tmp_path / "copy.tex"
    doc.save(out)
    assert out.read_bytes() == MASTER_TEX.read_bytes()


def test_master_structure_is_understood() -> None:
    doc = master_doc()
    assert doc.role == "AI Engineer"
    assert [p.title for p in doc.projects] == [
        "AgentOps Gateway: Monitored MCP Agent Service",
        "InterviewKit AI-Based Interview System",
        "MediBot Personalized Medical Chatbot",
    ]
    assert len(doc.experiences) == 4
    assert all(e.bullets and len(e.bullets.items) == 2 for e in doc.experiences)
    assert doc.experiences[1].arg(2) == r"12/2025 -- 06/2026\sep Remote"
    assert doc.skills[0].arg(0) == "Programming Languages"
    assert doc.skill_items("Programming Languages") == [
        "Python",
        "JavaScript",
        "SQL",
        "C++",
        "C",
        "Java",
    ]
    assert len(doc.of("certification")) == 4
    assert len(doc.of("hackathon")) == 4
    first_bullet = doc.experiences[0].bullets.items[0]  # type: ignore[union-attr]
    assert first_bullet.plain.startswith("Simulated a 100+ hour military speech corpus")


def test_set_role() -> None:
    doc = master_doc().with_role("NLP Engineer")
    assert doc.role == "NLP Engineer"
    assert r"\newcommand{\cvrole}{NLP Engineer}          % leave {} empty to hide" in doc.source
    assert master_doc().with_role("").role == ""


def test_edit_project() -> None:
    doc = master_doc().with_project(
        1, name="InterviewKit Interview System,", tech="Python, Whisper", bullets=["Built 1 thing."]
    )
    project = doc.projects[1]
    assert project.arg(0) == "InterviewKit Interview System,"
    assert project.arg(1) == "Python, Whisper"
    assert [b.text for b in project.bullets.items] == ["Built 1 thing."]  # type: ignore[union-attr]
    assert "\\begin{bullets}\n  \\item Built 1 thing.\n\\end{bullets}" in doc.source


def test_remove_project_leaves_clean_layout() -> None:
    doc = master_doc().without_project(0)
    assert doc.projects[0].title == "InterviewKit AI-Based Interview System"
    assert "AgentOps" not in doc.source
    assert "{PROJECTS}\n\n\\project{InterviewKit" in doc.source


def test_remove_all_projects() -> None:
    doc = master_doc().without_project(0).without_project(0).without_project(0)
    assert doc.projects == []
    assert "{PROJECTS}\n\n\\cvsection{\\faBriefcase}{EXPERIENCE}" in doc.source


def test_edit_experience_tech_and_bullets() -> None:
    doc = master_doc().with_experience(0, tech="PyTorch, Whisper", bullets=["A 1", "B 2", "C 3"])
    exp = doc.experiences[0]
    assert exp.arg(4) == "PyTorch, Whisper"
    assert [b.text for b in exp.bullets.items] == ["A 1", "B 2", "C 3"]  # type: ignore[union-attr]
    assert exp.arg(0) == "Research Intern,"
    assert exp.arg(2) == "02/2026 -- 06/2026"


def test_edit_skill_items() -> None:
    doc = master_doc().with_skill_items("Programming Languages", ["Python", "C++", "SQL"])
    assert doc.skill_items("Programming Languages") == ["Python", "C++", "SQL"]
    assert r"\skill{Programming Languages}{Python, C++, SQL}" in doc.source


def test_edits_do_not_change_the_original() -> None:
    doc = master_doc()
    doc.with_role("X")
    assert doc.role == "AI Engineer"


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d.with_project(5, name="x"),
        lambda d: d.with_experience(9, tech="x"),
        lambda d: d.with_skill_items("Hobbies", ["x"]),
        lambda d: d.with_skill_items("Programming Languages", []),
        lambda d: d.with_skill_items("Programming Languages", ["a, b"]),
        lambda d: d.with_project(1, bullets=[]),
        lambda d: d.with_project(1, bullets=["50% better"]),
        lambda d: d.with_project(1, name=r"\textbf{Bold}"),
        lambda d: d.with_experience(0, bullets=[r"Fine \vspace{-3pt}"]),
        lambda d: d.with_role("A}B{"),
        lambda d: d.without_project(3),
    ],
)
def test_forbidden_edits_raise(edit) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(TexEditError):
        edit(master_doc())


def test_only_allowed_edit_methods_exist() -> None:
    """Education, dates, org names and labels have no setters by design."""
    setters = {name for name in dir(TexDocument) if name.startswith(("with_", "without_"))}
    assert setters == {
        "with_role",
        "with_project",
        "without_project",
        "with_experience",
        "with_skill_items",
    }


def test_save_refuses_master_folder() -> None:
    with pytest.raises(TexEditError, match="protected"):
        master_doc().save(MASTER_TEX, protected_dir=MASTER_DIR)


def test_crlf_is_preserved() -> None:
    source = MASTER_TEX.read_text(encoding="utf-8").replace("\n", "\r\n")
    doc = TexDocument(source).with_experience(0, bullets=["A 1", "B 2"])
    assert "\r\n  \\item A 1\r\n  \\item B 2\r\n\\end{bullets}" in doc.source
    assert "\n" not in doc.source.replace("\r\n", "")


def test_comments_and_escaped_braces_inside_arguments() -> None:
    doc = TexDocument(
        "\\skill{Odd \\} label}{a, b % comment with }\n  , c}\n% \\project{commented}{out}\n"
    )
    assert doc.skills[0].arg(0) == "Odd \\} label"
    assert doc.projects == []


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("\\project{only one}\n", "needs 2 arguments"),
        ("\\skill{open}{never closed\n", "unclosed"),
        ("\\project{a}{b}\n\\begin{bullets}\n  \\item x\n", "without \\\\end"),
        ("\\project{a}{b}\n\\begin{bullets}\n\\end{bullets}\n", "no \\\\item"),
        ("\\project{a}{b}\n\\begin{bullets}stray \\item x\\end{bullets}\n", "before the first"),
        ("\\begin{bullets}\\item x\\end{bullets}\n", "without a"),
    ],
)
def test_parse_errors(source: str, message: str) -> None:
    with pytest.raises(TexParseError, match=message):
        TexDocument(source)
