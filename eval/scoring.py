"""Scoring for the evaluation set: pure functions, tested in backend/tests/test_eval_scoring.py."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9#+]+", " ", text.lower()).strip()


def skill_found(expected: str, found: Iterable[str]) -> bool:
    """`expected` appears in any found skill, or a found skill appears in it."""
    e = _norm(expected)
    return any(e in _norm(f) or (_norm(f) and _norm(f) in e) for f in found)


@dataclass
class ExtractScore:
    checks: dict[str, bool] = field(default_factory=dict)  # field -> correct
    skills_expected: int = 0
    skills_found: int = 0
    missed_skills: list[str] = field(default_factory=list)

    @property
    def fields_correct(self) -> int:
        return sum(self.checks.values())


def score_extract(extract: Mapping[str, Any], expected: Mapping[str, Any]) -> ExtractScore:
    score = ExtractScore()
    role_words = _norm(str(expected.get("role", ""))).split()
    got_role = _norm(str(extract.get("role", "")))
    score.checks["company"] = _norm(str(expected["company"])) in _norm(str(extract["company"]))
    score.checks["role"] = all(w in got_role for w in role_words)
    score.checks["language"] = extract.get("language") == expected["language"]
    score.checks["cover_letter_required"] = bool(extract.get("cover_letter_required")) == bool(
        expected["cover_letter_required"]
    )
    place = str(expected.get("location") or "")
    if place:
        score.checks["location"] = _norm(place) in _norm(str(extract.get("location") or ""))

    found = [*extract.get("required_skills", []), *extract.get("preferred_skills", [])]
    for skill in expected.get("required_skills") or []:
        score.skills_expected += 1
        if skill_found(skill, found):
            score.skills_found += 1
        else:
            score.missed_skills.append(skill)
    return score


@dataclass
class GapScore:
    gaps_expected: int = 0
    flagged: int = 0  # marked missing or partial
    not_assessed: list[str] = field(default_factory=list)
    wrongly_matched: list[str] = field(default_factory=list)  # honesty failures


def score_gaps(skills: Sequence[Mapping[str, Any]], expected_gaps: Sequence[str]) -> GapScore:
    score = GapScore()
    for gap in expected_gaps:
        score.gaps_expected += 1
        verdicts = [s for s in skills if skill_found(gap, [str(s["skill"])])]
        if not verdicts:
            score.not_assessed.append(gap)
        elif any(v["status"] == "matched" for v in verdicts):
            score.wrongly_matched.append(gap)
        else:
            score.flagged += 1
    return score


# Ordered: the first match wins. Messages come from tailor_run, latex/rules and factcheck.
RULES = {
    "pages": ("pages; it must be exactly 1",),
    "verb": ("already used in",),
    "number_per_bullet": ("has no number",),
    "words": ("words in bullets", "bullets; needs", "words; aim for"),
    "writing": ("avoid the word", "dash"),
    "fact": ("cites unknown references", "numbers ", "not in facts.yaml", "role line"),
    "structure": ("structure:",),
}


def classify(problem: str) -> str:
    text = problem.lower()
    for rule, needles in RULES.items():
        if any(n in text for n in needles):
            return rule
    return "other"


@dataclass
class TailorScore:
    attempts: int
    first_pass: bool
    passed: bool
    one_page: bool
    bullets: int
    bullets_ok: int
    problem_kinds: dict[str, int]


def score_tailor(report: Mapping[str, Any]) -> TailorScore:
    attempts = report.get("attempts") or []
    kinds: dict[str, int] = {}
    for problem in report.get("problems") or []:
        kind = classify(problem)
        kinds[kind] = kinds.get(kind, 0) + 1
    bullets = report.get("fact_check") or []
    return TailorScore(
        attempts=len(attempts),
        first_pass=bool(attempts) and not attempts[0]["problems"],
        passed=bool(report.get("passed")),
        one_page=report.get("pages") == 1,
        bullets=len(bullets),
        bullets_ok=sum(1 for b in bullets if b.get("ok")),
        problem_kinds=kinds,
    )


def pct(part: float, whole: float) -> str:
    return "n/a" if not whole else f"{100 * part / whole:.0f}%"
