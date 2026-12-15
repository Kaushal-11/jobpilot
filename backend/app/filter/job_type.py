"""Rule stage of the filter: what kind of job is it, and does it ask for years of work?

Plain code, German and English. The title decides first ("Werkstudent", "Praktikum",
"Masterarbeit"), then what the alert or search listed ("For students", "Teilzeit",
"Praktikum/Trainee"), then the job text ("immatrikuliert", "20 Stunden pro Woche"). What
stays unclear is left to Claude's fit step.
"""

import re
from dataclasses import dataclass
from enum import StrEnum


class JobType(StrEnum):
    WERKSTUDENT = "werkstudent"
    INTERNSHIP = "internship"
    THESIS = "thesis"
    PART_TIME = "part_time"
    FULL_TIME = "full_time"
    APPRENTICESHIP = "apprenticeship"  # Ausbildung, duales Studium
    UNKNOWN = "unknown"


LABEL = {
    JobType.WERKSTUDENT: "Werkstudent",
    JobType.INTERNSHIP: "Internship",
    JobType.THESIS: "Thesis",
    JobType.PART_TIME: "Part-time",
    JobType.FULL_TIME: "Full-time",
    JobType.APPRENTICESHIP: "Apprenticeship / dual study",
    JobType.UNKNOWN: "Unknown",
}


def _words(*patterns: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)(?:" + "|".join(patterns) + r")", re.IGNORECASE)


_TITLE_RULES: tuple[tuple[JobType, re.Pattern[str]], ...] = (
    (
        JobType.THESIS,
        _words(
            r"abschlussarbeit", r"masterarbeit", r"bachelorarbeit", r"master'?s thesis", r"thesis"
        ),
    ),
    (
        JobType.WERKSTUDENT,
        _words(
            r"werkstudent",
            r"working student",
            r"work student",
            r"student assistant",
            r"studentische[rn]? (?:hilfskraft|mitarbeit)",
            r"hiwi",
            r"student job",
        ),
    ),
    (
        JobType.INTERNSHIP,
        _words(r"praktik", r"intern(?:ship)?\b", r"pflichtpraktikum"),
    ),
    (JobType.APPRENTICESHIP, _words(r"duales studium", r"dual(?:er|es)? student", r"ausbildung")),
    (JobType.PART_TIME, _words(r"teilzeit", r"part[- ]time", r"minijob")),
)

# Listing details from XING, StepStone, Indeed and the BA.
_DETAIL_RULES: tuple[tuple[JobType, re.Pattern[str]], ...] = (
    (JobType.WERKSTUDENT, _words(r"for students", r"für studierende", r"werkstudent")),
    (JobType.INTERNSHIP, _words(r"praktikum", r"internship")),
    (JobType.PART_TIME, _words(r"teilzeit", r"part[- ]time", r"minijob")),
    (JobType.FULL_TIME, _words(r"vollzeit", r"full[- ]time")),
)

# Job text that shows a student job even when the title does not say so.
_STUDENT_TEXT = _words(
    r"immatrikuliert",
    r"eingeschrieben(?:e[rn]?)? (?:student|studierende)",
    r"enrolled (?:as a |in a )?(?:student|university|master|bachelor)",
    r"werkstudententätigkeit",
    r"working student position",
    r"(?:1[0-9]|20) (?:stunden|std\.?|hours) (?:pro |per |/ ?)?(?:woche|week)",
)
_INTERN_TEXT = _words(r"pflichtpraktikum", r"freiwilliges praktikum", r"internship of \d+ months")

# "mindestens 3 Jahre Berufserfahrung", "3+ years of experience", "5 years' experience".
_YEARS = re.compile(
    r"(?:mindestens |at least |minimum (?:of )?)?(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?"
    r"(?:jahre?n?|years?'?)\s+(?:of\s+)?(?:\w+\s+){0,3}?"
    r"(?:berufserfahrung|erfahrung|experience|work experience|professional experience)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TypeGuess:
    job_type: JobType
    source: str  # "title", "listing", "job text" or "none"
    years_required: int | None = None


def years_required(text: str) -> int | None:
    """The most years of work experience the job text asks for, or None."""
    found = [int(m.group(1)) for m in _YEARS.finditer(text) if 0 < int(m.group(1)) <= 15]
    return max(found) if found else None


def guess_type(title: str | None, details: list[str] | None, jd_text: str | None) -> TypeGuess:
    years = years_required(jd_text or "")
    for kind, pattern in _TITLE_RULES:
        if title and pattern.search(title):
            return TypeGuess(kind, "title", years)
    listed = " | ".join(details or [])
    for kind, pattern in _DETAIL_RULES:
        if kind is not JobType.FULL_TIME and pattern.search(listed):
            return TypeGuess(kind, "listing", years)
    text = jd_text or ""
    if _STUDENT_TEXT.search(text):
        return TypeGuess(JobType.WERKSTUDENT, "job text", years)
    if _INTERN_TEXT.search(text):
        return TypeGuess(JobType.INTERNSHIP, "job text", years)
    if _DETAIL_RULES[-1][1].search(listed):
        return TypeGuess(JobType.FULL_TIME, "listing", years)
    return TypeGuess(JobType.UNKNOWN, "none", years)
