"""The evaluation scoring helpers in eval/scoring.py."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "eval"))

from scoring import classify, score_extract, score_gaps, score_tailor, skill_found

EXPECTED = {
    "company": "Bosch",
    "role": "Praktikum Full Stack",
    "language": "de",
    "cover_letter_required": False,
    "location": "Stuttgart",
    "required_skills": ["C#", "WPF", "Git"],
}


def test_skill_matching_ignores_case_and_punctuation() -> None:
    assert skill_found("C#", ["c# (WPF, XAML)"])
    assert skill_found("ROS 2", ["ROS2 / ROS 2"])
    assert skill_found("GPU", ["GPU programming"])
    assert not skill_found("C#", ["C++"])


def test_extract_score() -> None:
    extract = {
        "company": "Robert Bosch Manufacturing Solutions GmbH",
        "role": "Praktikum Full Stack Entwicklung",
        "language": "de",
        "cover_letter_required": False,
        "location": "Stuttgart, Germany",
        "required_skills": ["C#", "WPF"],
        "preferred_skills": ["gRPC"],
    }
    score = score_extract(extract, EXPECTED)
    assert all(score.checks.values())
    assert (score.skills_found, score.skills_expected) == (2, 3)
    assert score.missed_skills == ["Git"]
    wrong = score_extract({**extract, "language": "en"}, EXPECTED)
    assert wrong.checks["language"] is False


def test_gap_score_catches_claimed_skills() -> None:
    skills = [
        {"skill": "C#", "status": "missing"},
        {"skill": "WPF / XAML", "status": "matched"},
    ]
    score = score_gaps(skills, ["C#", "WPF", "Rust"])
    assert score.flagged == 1
    assert score.wrongly_matched == ["WPF"]
    assert score.not_assessed == ["Rust"]


def test_tailor_score_and_problem_kinds() -> None:
    report = {
        "passed": False,
        "pages": 1,
        "attempts": [{"problems": ["x"]}, {"problems": ["y"]}],
        "problems": [
            "projects:1 bullet 2: Starts with 'built', already used in experience:1.",
            "experience:2 bullet 1: Bullet has no number (metric, scale, count).",
            "experience bullet 1: numbers ['42']: not in facts",
            "the CV is 2 pages; it must be exactly 1. Shorten bullets",
        ],
        "fact_check": [{"ok": True}, {"ok": False}],
    }
    score = score_tailor(report)
    assert (score.attempts, score.first_pass, score.passed, score.one_page) == (
        2,
        False,
        False,
        True,
    )
    assert (score.bullets_ok, score.bullets) == (1, 2)
    assert score.problem_kinds == {"verb": 1, "number_per_bullet": 1, "fact": 1, "pages": 1}
    assert classify("something else") == "other"
