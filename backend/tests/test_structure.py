import shutil
from pathlib import Path

import pytest

from app.tools.latex.compile import SUPPORT_FILES
from app.tools.latex.structure import check_structure, check_support_files
from app.tools.latex.texdoc import TexDocument
from tests.latex_fixtures import MASTER_DIR, compliant_cv, master_doc


def test_unchanged_and_allowed_edits_pass() -> None:
    master = master_doc()
    assert check_structure(master, master) == []
    assert check_structure(master, compliant_cv()) == []
    tailored = (
        master.with_role("Speech AI Engineer")
        .with_skill_items("Concepts", ["NLP", "Deep Learning"])
        .with_experience(3, tech="Flask, Gymnasium")
        .without_project(0)
        .without_project(0)
        .without_project(0)
    )
    assert check_structure(master, tailored) == []


def _tamper(old: str, new: str) -> TexDocument:
    source = master_doc().source
    assert source.count(old) == 1, old
    return TexDocument(source.replace(old, new))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("{10/2026 -- Present}", "{09/2026 -- Present}"),  # education date
        ("{CGPA: 9.20 / 10.00}", "{CGPA: 9.90 / 10.00}"),
        ("{Data Science Intern,}", "{Senior Data Scientist,}"),  # experience role
        ("{Nimbus AI Consulting}", "{Google}"),  # organisation
        ("{02/2026 -- 06/2026}", "{01/2026 -- 06/2026}"),  # experience dates
        ("{Pune, India}\n  {Soundfile", "{Berlin, Germany}\n  {Soundfile"),
        ("\\skill{Concepts}", "\\skill{Core Concepts}"),  # skill label
        ("{EXPERIENCE}", "{WORK EXPERIENCE}"),  # section title
        ("\\cvname}{ALEX EXAMPLE}", "\\cvname}{A. EXAMPLE}"),
        ("\\documentclass[10pt,a4paper]", "\\documentclass[9pt,a4paper]"),
        ("\\input{cv-format}", "\\input{cv-format}\\vspace{-5pt}"),
        ("{Top 100 of 1,200 teams;", "{Top 10 of 1,200 teams;"),  # hackathon
        ("Example Academy | June 2024", "Example Academy | May 2024"),  # certification
    ],
)
def test_protected_changes_are_caught(old: str, new: str) -> None:
    problems = check_structure(master_doc(), _tamper(old, new))
    assert problems and "Protected" in problems[0]


def test_skill_reorder_is_caught() -> None:
    master = master_doc()
    lines = master.source.splitlines(keepends=True)
    idx = [i for i, line in enumerate(lines) if line.startswith("\\skill{")]
    lines[idx[0]], lines[idx[1]] = lines[idx[1]], lines[idx[0]]
    assert check_structure(master, TexDocument("".join(lines)))


def test_added_project_is_caught() -> None:
    extra = "\\project{Extra}{Python}\n\\begin{bullets}\n  \\item Did 1 thing.\n\\end{bullets}\n\n"
    tailored = _tamper("\\project{InterviewKit", extra + "\\project{InterviewKit")
    assert any("can be removed, not added" in p for p in check_structure(master_doc(), tailored))


def test_moved_project_is_caught() -> None:
    master = master_doc()
    block = "\\project{Moved}{Python}\n\\begin{bullets}\n  \\item Did 1 thing.\n\\end{bullets}\n\n"
    tailored = TexDocument(
        master.without_project(0).source.replace(
            "\\cvsection{\\faBrain}", block + "\\cvsection{\\faBrain}"
        )
    )
    assert any("moved out of the projects section" in p for p in check_structure(master, tailored))


def test_support_files(tmp_path: Path) -> None:
    for name in SUPPORT_FILES:
        shutil.copy2(MASTER_DIR / name, tmp_path / name)
    assert check_support_files(MASTER_DIR, tmp_path, SUPPORT_FILES) == []

    fmt = tmp_path / "cv-format.tex"
    fmt.write_text(fmt.read_text(encoding="utf-8") + "\n% edited\n", encoding="utf-8")
    (tmp_path / "photo.png").unlink()
    problems = check_support_files(MASTER_DIR, tmp_path, SUPPORT_FILES)
    assert any("cv-format.tex differs" in p for p in problems)
    assert any("photo.png is missing" in p for p in problems)
