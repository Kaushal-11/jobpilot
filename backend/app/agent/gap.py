"""Gap analysis: compare the JD with the user's facts, then ask about real unknowns.

Claude classifies every JD skill (matched / partial / missing) with fact references as
evidence, picks the slot 1 project, suggests edits and writes questions. Code then
checks what Pydantic cannot: every extracted skill is classified exactly once, every
reference exists, matched skills have evidence, and the slot 1 project is real. The
match score is computed in code from the verdicts, so it is reproducible.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.agent.cv_context import (
    CvContext,
    Fact,
    KnownAnswer,
    fact_catalog,
    render_catalog,
    render_projects,
)
from app.agent.schemas import JobExtract
from app.llm.claude import run_structured
from app.llm.prompts import load_prompt

MAX_QUESTIONS = 6
REQUIRED_WEIGHT = 0.8
PREFERRED_WEIGHT = 0.2
_CREDIT = {"matched": 1.0, "partial": 0.5, "missing": 0.0}

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
SkillKind = Literal["required", "preferred"]
Verdict = Literal["matched", "partial", "missing"]


class SkillVerdict(BaseModel):
    model_config = ConfigDict(extra="ignore")

    skill: Text
    kind: SkillKind
    status: Verdict
    evidence: list[str] = []
    note: str | None = Field(default=None, max_length=400)


class Slot1(BaseModel):
    project_id: str | None = None
    reason: Text


class SuggestedEdit(BaseModel):
    model_config = ConfigDict(extra="ignore")

    target: Text  # "cvrole" or a fact ref: experience:<id>, projects:<id>, skills:<label>
    change: Text
    evidence: list[str] = []


class Question(BaseModel):
    model_config = ConfigDict(extra="ignore")

    question: Text
    why: Text
    skill: str | None = Field(default=None, max_length=200)


class GapReport(BaseModel):
    """What Claude returns for the gap analysis step."""

    model_config = ConfigDict(extra="ignore")

    summary: Text
    skills: list[SkillVerdict]
    slot1: Slot1
    cvrole: str | None = Field(default=None, max_length=120)
    suggested_edits: list[SuggestedEdit] = Field(default=[], max_length=15)
    questions: list[Question] = Field(default=[], max_length=MAX_QUESTIONS)


class StoredGapReport(GapReport):
    """What is saved on the job: Claude's report plus what code computed."""

    match_score: int = Field(ge=0, le=100)
    warnings: list[str] = []


# ---------- checks done in code ----------


def _key(skill: str) -> str:
    return " ".join(skill.casefold().split())


def check_report(
    report: GapReport,
    extract: JobExtract,
    refs: set[str],
    project_ids: set[str],
) -> None:
    """Raise ValueError listing every problem, so one retry can fix them all."""
    problems: list[str] = []

    expected = {(_key(s), "required"): s for s in extract.required_skills}
    expected |= {(_key(s), "preferred"): s for s in extract.preferred_skills}
    seen: dict[tuple[str, str], int] = {}
    for verdict in report.skills:
        key: tuple[str, str] = (_key(verdict.skill), verdict.kind)
        seen[key] = seen.get(key, 0) + 1
        if key not in expected:
            problems.append(
                f"skills: '{verdict.skill}' ({verdict.kind}) is not in the JD skill list; "
                "copy the skill names and kinds exactly as given"
            )
        bad = [r for r in verdict.evidence if r not in refs]
        if bad:
            problems.append(f"skills: '{verdict.skill}' cites unknown references {bad}")
        if verdict.status != "missing" and not verdict.evidence:
            problems.append(f"skills: '{verdict.skill}' is {verdict.status} but has no evidence")
    for (name, kind), original in expected.items():
        count = seen.get((name, kind), 0)
        if count == 0:
            problems.append(f"skills: '{original}' ({kind}) is not classified")
        elif count > 1:
            problems.append(f"skills: '{original}' ({kind}) is classified {count} times")

    if report.slot1.project_id is not None and report.slot1.project_id not in project_ids:
        allowed = sorted(project_ids) or "none (use null)"
        problems.append(
            f"slot1: project_id '{report.slot1.project_id}' does not exist; allowed: {allowed}"
        )

    edit_targets = {"cvrole"} | {
        r for r in refs if r.startswith(("experience:", "projects:", "skills:"))
    }
    for edit in report.suggested_edits:
        if edit.target not in edit_targets and not edit.target.startswith("slot1"):
            problems.append(f"suggested_edits: target '{edit.target}' is not editable")
        bad = [r for r in edit.evidence if r not in refs]
        if bad:
            problems.append(f"suggested_edits: '{edit.target}' cites unknown references {bad}")

    if problems:
        raise ValueError("Gap report problems:\n- " + "\n- ".join(problems))


# ---------- score ----------


def match_score(skills: Sequence[SkillVerdict]) -> int:
    """0-100. Required skills weigh 80 %, preferred 20 %, a partial match counts half.

    If the JD has only one kind of skill, that kind carries the full weight.
    """

    def share(kind: str) -> float | None:
        group = [s for s in skills if s.kind == kind]
        if not group:
            return None
        return sum(_CREDIT[s.status] for s in group) / len(group)

    required, preferred = share("required"), share("preferred")
    if required is None and preferred is None:
        return 0
    if required is None:
        score = preferred or 0.0
    elif preferred is None:
        score = required
    else:
        score = REQUIRED_WEIGHT * required + PREFERRED_WEIGHT * preferred
    return round(score * 100)


# ---------- the step ----------


@dataclass(frozen=True)
class GapInputs:
    jd_text: str
    extract: JobExtract
    context: CvContext
    answers: tuple[KnownAnswer, ...] = ()

    def catalog(self) -> list[Fact]:
        return fact_catalog(self.context.facts, self.answers)


def _skill_list(extract: JobExtract) -> str:
    rows = [{"skill": s, "kind": "required"} for s in extract.required_skills]
    rows += [{"skill": s, "kind": "preferred"} for s in extract.preferred_skills]
    return json.dumps(rows, ensure_ascii=False, indent=1)


def build_prompt(inputs: GapInputs) -> str:
    extract = inputs.extract
    return load_prompt(
        "gap_analysis",
        jd_text=inputs.jd_text,
        role=extract.role,
        company=extract.company,
        skills_to_classify=_skill_list(extract),
        facts=render_catalog(inputs.catalog()),
        cv_text=inputs.context.cv_text,
        projects=render_projects(inputs.context.projects),
        max_questions=str(MAX_QUESTIONS),
    )


def analyze_gaps(inputs: GapInputs) -> GapReport:
    refs = {fact.ref for fact in inputs.catalog()}
    project_ids = {p.id for p in inputs.context.projects}

    def check(report: GapReport) -> None:
        check_report(report, inputs.extract, refs, project_ids)

    return run_structured(
        "gap_analysis", build_prompt(inputs), GapReport, allowed_tools=(), check=check
    )


def finalize(report: GapReport, context: CvContext) -> StoredGapReport:
    """Add the score and code-side warnings. Without project files, slot 1 is removed."""
    warnings: list[str] = []
    slot1 = report.slot1
    if not context.projects:
        slot1 = Slot1(
            project_id=None,
            reason="cv/projects/ is empty, so slot 1 is removed and its space goes to "
            "experience bullets and skills.",
        )
        warnings.append("No projects in cv/projects/: slot 1 will be removed.")
    if context.uncovered_projects:
        warnings.append(
            "Project files without facts in facts.yaml (their claims cannot be fact-checked): "
            + ", ".join(context.uncovered_projects)
        )
    return StoredGapReport(
        **report.model_dump(exclude={"slot1"}),
        slot1=slot1,
        match_score=match_score(report.skills),
        warnings=warnings,
    )
