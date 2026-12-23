"""Tailoring: Claude rewrites the editable CV content; code applies and checks it.

Claude answers with plain text only (never LaTeX). Code escapes it, turns `**term**`
into `\\highlight{term}` (sparingly), and applies it through `TexDocument`'s edit
methods, so the format file, macro names, argument counts and section order cannot
change. Every bullet carries fact references, which the fact check verifies.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.agent.cv_context import (
    CvContext,
    Fact,
    KnownAnswer,
    cv_plain_text,
    fact_catalog,
    render_catalog,
)
from app.agent.factcheck import (
    FactSource,
    TextCheck,
    check_cited_text,
    check_role,
    check_tools,
)
from app.agent.gap import StoredGapReport
from app.agent.schemas import JobExtract
from app.llm.claude import run_structured
from app.llm.prompts import load_prompt
from app.models import Language
from app.profile import get_profile
from app.tools.latex.rules import PLACEHOLDER, project_kind
from app.tools.latex.texdoc import TexDocument, TexEditError
from app.tools.latex.text import escape_latex, latex_to_plain

MAX_HIGHLIGHTS = 4
# Skill categories that tailoring never touches (spoken languages are personal details).
FIXED_SKILL_LABELS = frozenset({"Spoken Languages", "Sprachen"})

Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
_HIGHLIGHT = re.compile(r"\*\*(.+?)\*\*")


class CitedBullet(BaseModel):
    model_config = ConfigDict(extra="ignore")

    text: Line
    evidence: list[str] = Field(min_length=1)


class ProjectOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tech: list[str] = Field(min_length=1)
    bullets: list[CitedBullet] = Field(min_length=1, max_length=3)


class SlotProjectOut(ProjectOut):
    """One filled project slot: which real project it is, and its rewritten content."""

    project_id: str
    name: Line


class ExperienceOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tech: list[str] = Field(min_length=1)
    bullets: list[CitedBullet] = Field(min_length=1, max_length=3)


class TailoredCV(BaseModel):
    """What Claude returns for the tailoring step: plain text, never LaTeX.

    `projects` fills the CV's project slots in order (slot 1 first); slots without a
    project are removed.
    """

    model_config = ConfigDict(extra="ignore")

    cvrole: str = Field(max_length=120)
    projects: list[SlotProjectOut] = Field(default=[], max_length=10)
    experiences: list[ExperienceOut]
    skills: dict[str, list[str]]

    def as_prompt_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), ensure_ascii=False, indent=1)


# ---------- plain text -> LaTeX ----------


def to_latex(text: str) -> str:
    """Escape plain text for LaTeX and turn `**term**` into `\\highlight{term}`."""
    escaped = escape_latex(" ".join(text.split()))
    return _HIGHLIGHT.sub(lambda m: rf"\highlight{{{m.group(1)}}}", escaped)


def count_highlights(cv: TailoredCV) -> int:
    texts = [b.text for e in cv.experiences for b in e.bullets]
    for project in cv.projects:
        texts += [b.text for b in project.bullets]
    return sum(len(_HIGHLIGHT.findall(t)) for t in texts)


def plain(text: str) -> str:
    """The text as it reads in the PDF (highlight markers removed)."""
    return " ".join(_HIGHLIGHT.sub(r"\1", text).split())


def slot_count(master: TexDocument) -> int:
    """Project slots this CV has: the profile's slots, at most the master's projects."""
    return min(get_profile().slot_count, len(master.projects))


def editable_skill_labels(master: TexDocument) -> dict[str, str]:
    """Plain label -> LaTeX label, for categories tailoring may change."""
    labels = {latex_to_plain(s.arg(0)): s.arg(0) for s in master.skills}
    return {k: v for k, v in labels.items() if k not in FIXED_SKILL_LABELS}


def _bullets(items: Sequence[CitedBullet]) -> list[str]:
    return [to_latex(b.text) for b in items]


def _tech(items: Sequence[str]) -> str:
    return ", ".join(to_latex(i) for i in items)


def _name_comma(master: TexDocument) -> str:
    """',' when the CV's real project names end with one (it sets the name off the stack)."""
    real = [p for p in master.projects if project_kind(p) != PLACEHOLDER]
    return "," if any(p.arg(0).rstrip().endswith(",") for p in real or master.projects) else ""


def apply_tailoring(master: TexDocument, cv: TailoredCV) -> TexDocument:
    """Apply Claude's content to a copy of the master. Raises TexEditError on misuse."""
    slots = slot_count(master)
    if len(cv.projects) > slots:
        raise TexEditError(f"projects: give at most {slots} (got {len(cv.projects)})")
    if len(cv.experiences) != len(master.experiences):
        raise TexEditError(
            f"experiences: give exactly {len(master.experiences)} entries in CV order "
            f"(got {len(cv.experiences)})"
        )
    labels = editable_skill_labels(master)
    unknown = sorted(set(cv.skills) - set(labels))
    if unknown:
        raise TexEditError(f"skills: unknown categories {unknown}; use exactly {sorted(labels)}")

    doc = master.with_role(to_latex(cv.cvrole))
    comma = _name_comma(master)
    for index, out in enumerate(cv.projects):
        doc = doc.with_project(
            index,
            name=to_latex(out.name).rstrip(",") + comma,
            tech=_tech(out.tech),
            bullets=_bullets(out.bullets),
        )
    for index, exp in enumerate(cv.experiences):
        doc = doc.with_experience(index, tech=_tech(exp.tech), bullets=_bullets(exp.bullets))
    for label, items in cv.skills.items():
        doc = doc.with_skill_items(labels[label], [to_latex(i) for i in items])
    # Empty slots (and any master project past the last slot) go, last first.
    for index in range(len(master.projects) - 1, len(cv.projects) - 1, -1):
        doc = doc.without_project(index)
    return doc


# ---------- fact check of the whole CV ----------


@dataclass
class FactReport:
    bullets: list[TextCheck]
    problems: list[str]

    @property
    def ok(self) -> bool:
        return not self.problems


_SHARED_REFS = ("answer:", "skills:", "notes:")


def _name_key(text: str) -> str:
    return " ".join(text.rstrip(",").casefold().split())


def project_problems(cv: TailoredCV, projects: dict[str, str]) -> list[str]:
    """Each slot holds a real, distinct project under its own name, citing only its own
    facts (or answers, skills and notes), and pinned projects are there."""
    problems: list[str] = []
    seen: set[str] = set()
    for n, out in enumerate(cv.projects, start=1):
        where = f"project {n} '{plain(out.name)}'"
        name = projects.get(out.project_id)
        if name is None:
            problems.append(
                f"{where}: project_id '{out.project_id}' is not a project in the facts; "
                f"allowed: {sorted(projects) or 'none'}"
            )
            continue
        if out.project_id in seen:
            problems.append(f"{where}: the project appears twice")
        seen.add(out.project_id)
        lead = _name_key(name).split()[0] if name.strip() else ""
        if lead not in _name_key(plain(out.name)).split():
            problems.append(f"{where}: name it '{name}' as in the facts (translated for German)")
        own = f"projects:{out.project_id}"
        for b_n, bullet in enumerate(out.bullets, start=1):
            other = [r for r in bullet.evidence if r != own and not r.startswith(_SHARED_REFS)]
            if other:
                problems.append(
                    f"{where} bullet {b_n}: cites {other}; a project bullet may only use "
                    f"[{own}], answers, skills or notes"
                )
    names = " ".join(projects[p.project_id] for p in cv.projects if p.project_id in projects)
    for pinned in get_profile().pinned_projects:
        if any(pinned in n for n in projects.values()) and pinned not in names:
            problems.append(f"projects: {pinned} must be one of the projects")
    return problems


def fact_check(
    cv: TailoredCV, source: FactSource, language: Language, projects: dict[str, str]
) -> FactReport:
    """`projects` maps each real project's id to its name (from facts.yaml)."""
    checks: list[TextCheck] = []
    problems: list[str] = project_problems(cv, projects)

    def bullets(where: str, items: Sequence[CitedBullet]) -> None:
        for n, b in enumerate(items, start=1):
            result = check_cited_text(
                f"{where} bullet {n}", plain(b.text), b.evidence, source, language
            )
            checks.append(result)
            problems.extend(f"{result.location}: {p}" for p in result.problems)

    for n, project in enumerate(cv.projects, start=1):
        where = f"project {n} '{plain(project.name)}'"
        bullets(where, project.bullets)
        problems += check_tools(f"{where} tech line", project.tech, source)
    for n, exp in enumerate(cv.experiences, start=1):
        bullets(f"experience {n}", exp.bullets)
        problems += check_tools(f"experience {n} tech line", exp.tech, source)
    for label, items in cv.skills.items():
        problems += check_tools(f"skills '{label}'", items, source)
    problems += check_role(cv.cvrole, source)
    if count_highlights(cv) > MAX_HIGHLIGHTS:
        problems.append(f"use at most {MAX_HIGHLIGHTS} **highlights** in total")
    return FactReport(checks, problems)


def build_fact_source(
    catalog: Sequence[Fact],
    context: CvContext,
    master: TexDocument,
    gap: StoredGapReport,
) -> FactSource:
    """Facts and answers, plus the tools and role lines the user's own master already uses.

    The placeholder project's tech line is excluded: none of its claims are real.
    """
    tools: list[str] = sorted(context.facts.all_tools())
    for p in master.projects:
        if project_kind(p) != PLACEHOLDER:
            tools += [t.strip() for t in latex_to_plain(p.arg(1)).split(",")]
    for e in master.experiences:
        tools += [t.strip() for t in latex_to_plain(e.arg(4)).split(",")]
    for s in master.skills:
        tools += [t.strip() for t in latex_to_plain(s.arg(1)).split(",")]
    roles = [latex_to_plain(master.role)] + ([gap.cvrole] if gap.cvrole else [])
    return FactSource.build({f.ref: f.text for f in catalog}, tools, roles)


# ---------- the Claude step ----------


@dataclass(frozen=True)
class TailorInputs:
    language: Language
    jd_text: str
    extract: JobExtract
    gap: StoredGapReport
    context: CvContext
    answers: tuple[KnownAnswer, ...]
    master: TexDocument
    feedback: tuple[str, ...] = ()
    previous: TailoredCV | None = None

    def catalog(self) -> list[Fact]:
        return fact_catalog(self.context.facts, self.answers)

    def projects(self) -> dict[str, str]:
        return {p.id: p.name for p in self.context.facts.projects}


def _experience_list(master: TexDocument) -> str:
    rows = []
    for n, e in enumerate(master.experiences, start=1):
        role, org = latex_to_plain(e.arg(0)).rstrip(","), latex_to_plain(e.arg(1))
        rows.append(f"{n}. {role}, {org} (current tech line: {latex_to_plain(e.arg(4))})")
    return "\n".join(rows)


def _skill_list(master: TexDocument) -> str:
    rows = []
    for plain_label, tex_label in editable_skill_labels(master).items():
        items = ", ".join(latex_to_plain(i) for i in master.skill_items(tex_label))
        rows.append(f'- "{plain_label}": {items}')
    return "\n".join(rows)


def _feedback(inputs: TailorInputs) -> str:
    if not inputs.feedback:
        return "(first attempt)"
    previous = inputs.previous.as_prompt_json() if inputs.previous else "{}"
    problems = "\n".join(f"- {p}" for p in inputs.feedback)
    return (
        "Your previous attempt was checked and has these problems. Fix every one and keep "
        f"what was fine.\n{problems}\n\nPrevious attempt:\n{previous}"
    )


def _limits(slots: int) -> str:
    """'slot 1: 50-60 words as two bullets; slot 2: 40-50 words; ...'."""
    profile = get_profile()
    return "; ".join(f"slot {i + 1}: {profile.project_slots[i].limit_text()}" for i in range(slots))


def _project_task(inputs: TailorInputs, slots: int) -> str:
    """Which projects go in which slot: the gap analysis picks, best match first."""
    gap = inputs.gap
    if gap.auto_pick:
        return (
            f"pick up to {slots} projects from the [projects:...] facts that best match the "
            "JD, best match first, and fill one slot each. Use fewer when the others do not "
            "fit; empty slots are removed."
        )
    picks = gap.projects[:slots]
    if not picks:
        return 'no project fits this job: set "projects" to []. Every project slot is removed.'
    names = inputs.projects()
    rows = [
        f"  {n}. project_id {p.project_id} ({names.get(p.project_id, '?')}): {p.reason}"
        for n, p in enumerate(picks, start=1)
    ]
    return (
        "fill the slots with exactly these projects, in this order (slot 1 first), each "
        "rewritten to cover the JD's required skills where its facts allow:\n" + "\n".join(rows)
    )


def build_prompt(inputs: TailorInputs) -> str:
    gap = inputs.gap
    slots = slot_count(inputs.master)
    language = (
        "German. Write every bullet, tech line and skill item in German, in the noun style "
        "of the current CV (e.g. 'Feinabstimmung von ...'), with German number notation "
        "(0,23; 97,4 %). Keep English technical terms that are normal in German CVs."
        if inputs.language == Language.DE
        else "English."
    )
    return load_prompt(
        "tailor",
        language=language,
        role=inputs.extract.role,
        company=inputs.extract.company,
        jd_text=inputs.jd_text,
        gap_report=json.dumps(
            gap.model_dump(include={"summary", "skills", "cvrole", "suggested_edits"}),
            ensure_ascii=False,
            indent=1,
        ),
        allowed_roles=json.dumps(
            [latex_to_plain(inputs.master.role)] + ([gap.cvrole] if gap.cvrole else []),
            ensure_ascii=False,
        ),
        facts=render_catalog(inputs.catalog()),
        cv_text=cv_plain_text(inputs.master),
        project_task=_project_task(inputs, slots),
        experiences=_experience_list(inputs.master),
        skills=_skill_list(inputs.master),
        limits=_limits(slots),
        max_highlights=str(MAX_HIGHLIGHTS),
        feedback=_feedback(inputs),
    )


def tailor_cv(inputs: TailorInputs) -> TailoredCV:
    """One tailoring call. Output that cannot even be applied is retried once."""

    def check(cv: TailoredCV) -> None:
        try:
            apply_tailoring(inputs.master, cv)
        except TexEditError as exc:
            raise ValueError(str(exc)) from exc

    prompt = build_prompt(inputs)
    return run_structured("tailor", prompt, TailoredCV, allowed_tools=(), check=check)
