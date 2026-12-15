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
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.agent.cv_context import (
    CvContext,
    Fact,
    KnownAnswer,
    ProjectFile,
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
from app.profile import get_profile, join_and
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


class Slot1Out(ProjectOut):
    name: Line


class ExperienceOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tech: list[str] = Field(min_length=1)
    bullets: list[CitedBullet] = Field(min_length=1, max_length=3)


class TailoredCV(BaseModel):
    """What Claude returns for the tailoring step: plain text, never LaTeX.

    Claude writes each locked project under its own key ("medibot": {...}); they are
    collected into `locked`, keyed by the profile's project keys.
    """

    model_config = ConfigDict(extra="ignore")

    cvrole: str = Field(max_length=120)
    slot1: Slot1Out | None = None
    locked: dict[str, ProjectOut] = {}
    experiences: list[ExperienceOut]
    skills: dict[str, list[str]]

    @model_validator(mode="before")
    @classmethod
    def _collect_locked(cls, data: Any) -> Any:
        if not isinstance(data, dict) or "locked" in data:
            return data
        data = dict(data)
        keys = [p.key for p in get_profile().locked_projects]
        data["locked"] = {k: data.pop(k) for k in keys if k in data}
        return data

    @model_validator(mode="after")
    def _all_locked(self) -> "TailoredCV":
        missing = [p.key for p in get_profile().locked_projects if p.key not in self.locked]
        if missing:
            raise ValueError(f"missing projects: {', '.join(missing)}")
        return self

    def locked_project(self, name: str) -> ProjectOut:
        """The output for the locked project called `name` in the profile."""
        locked = get_profile().locked(name)
        if locked is None:
            raise KeyError(name)
        return self.locked[locked.key]

    def as_prompt_json(self) -> str:
        """The JSON shape the prompt asks for (locked projects under their own keys)."""
        data = self.model_dump(mode="json")
        out: dict[str, Any] = {"cvrole": data["cvrole"], "slot1": data["slot1"]}
        out.update(data["locked"])
        out.update(experiences=data["experiences"], skills=data["skills"])
        return json.dumps(out, ensure_ascii=False, indent=1)


# ---------- plain text -> LaTeX ----------


def to_latex(text: str) -> str:
    """Escape plain text for LaTeX and turn `**term**` into `\\highlight{term}`."""
    escaped = escape_latex(" ".join(text.split()))
    return _HIGHLIGHT.sub(lambda m: rf"\highlight{{{m.group(1)}}}", escaped)


def count_highlights(cv: TailoredCV) -> int:
    texts = [b.text for e in cv.experiences for b in e.bullets]
    for project in (cv.slot1, *cv.locked.values()):
        if project is not None:
            texts += [b.text for b in project.bullets]
    return sum(len(_HIGHLIGHT.findall(t)) for t in texts)


def plain(text: str) -> str:
    """The text as it reads in the PDF (highlight markers removed)."""
    return " ".join(_HIGHLIGHT.sub(r"\1", text).split())


@dataclass(frozen=True)
class ProjectSlots:
    placeholder: int | None
    locked: dict[str, int]  # locked project name -> its index in the master


def project_slots(master: TexDocument) -> ProjectSlots:
    profile = get_profile()
    kinds = [project_kind(p, profile) for p in master.projects]
    missing = [name for name in profile.locked_names if name not in kinds]
    if missing:
        raise TexEditError(
            f"The master CV must contain the {profile.locked_list()} projects "
            f"(missing: {', '.join(missing)})."
        )
    return ProjectSlots(
        placeholder=kinds.index(PLACEHOLDER) if PLACEHOLDER in kinds else None,
        locked={name: kinds.index(name) for name in profile.locked_names},
    )


def editable_skill_labels(master: TexDocument) -> dict[str, str]:
    """Plain label -> LaTeX label, for categories tailoring may change."""
    labels = {latex_to_plain(s.arg(0)): s.arg(0) for s in master.skills}
    return {k: v for k, v in labels.items() if k not in FIXED_SKILL_LABELS}


def _bullets(items: Sequence[CitedBullet]) -> list[str]:
    return [to_latex(b.text) for b in items]


def _tech(items: Sequence[str]) -> str:
    return ", ".join(to_latex(i) for i in items)


def apply_tailoring(master: TexDocument, cv: TailoredCV) -> TexDocument:
    """Apply Claude's content to a copy of the master. Raises TexEditError on misuse."""
    slots = project_slots(master)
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
    for name, index in slots.locked.items():
        out = cv.locked_project(name)
        doc = doc.with_project(index, tech=_tech(out.tech), bullets=_bullets(out.bullets))
    for index, exp in enumerate(cv.experiences):
        doc = doc.with_experience(index, tech=_tech(exp.tech), bullets=_bullets(exp.bullets))
    for label, items in cv.skills.items():
        doc = doc.with_skill_items(labels[label], [to_latex(i) for i in items])

    # Slot 1 last: removing it shifts project indices.
    if slots.placeholder is not None:
        if cv.slot1 is None:
            doc = doc.without_project(slots.placeholder)
        else:
            doc = doc.with_project(
                slots.placeholder,
                name=to_latex(cv.slot1.name).rstrip(",") + ",",
                tech=_tech(cv.slot1.tech),
                bullets=_bullets(cv.slot1.bullets),
            )
    return doc


# ---------- fact check of the whole CV ----------


@dataclass
class FactReport:
    bullets: list[TextCheck]
    problems: list[str]

    @property
    def ok(self) -> bool:
        return not self.problems


def fact_check(cv: TailoredCV, source: FactSource, language: Language) -> FactReport:
    checks: list[TextCheck] = []
    problems: list[str] = []

    def bullets(where: str, items: Sequence[CitedBullet]) -> None:
        for n, b in enumerate(items, start=1):
            result = check_cited_text(
                f"{where} bullet {n}", plain(b.text), b.evidence, source, language
            )
            checks.append(result)
            problems.extend(f"{result.location}: {p}" for p in result.problems)

    projects: list[tuple[str, ProjectOut]] = [
        (name, cv.locked_project(name)) for name in get_profile().locked_names
    ]
    if cv.slot1 is not None:
        projects.insert(0, (f"slot 1 '{cv.slot1.name}'", cv.slot1))
    for where, project in projects:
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
    slot1_project: ProjectFile | None = None
    feedback: tuple[str, ...] = ()
    previous: TailoredCV | None = None

    def catalog(self) -> list[Fact]:
        return fact_catalog(self.context.facts, self.answers)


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


def _limits() -> str:
    """'slot 1: 50-60 words in 2 bullets; MediBot: 40-50 words'."""
    profile = get_profile()
    low, high = profile.jd_project_words
    parts = [f"slot 1: {low}-{high} words in 2 bullets"]
    for p in profile.locked_projects:
        part = f"{p.name}: {p.words[0]}-{p.words[1]} words"
        if p.bullets:
            part += f" in {p.bullets} bullet{'s' if p.bullets != 1 else ''}"
            if p.bullet_words:
                part += f" of about {p.bullet_words[0]}-{p.bullet_words[1]} words each"
        parts.append(part)
    return "; ".join(parts)


def _locked_keys() -> str:
    return join_and([p.key for p in get_profile().locked_projects]) or "(none)"


def _locked_json() -> str:
    line = (
        '  "{key}": {{"tech": ["string"], "bullets": [{{"text": "string", "evidence": ["ref"]}}]}},'
    )
    return "\n".join(line.format(key=p.key) for p in get_profile().locked_projects)


def build_prompt(inputs: TailorInputs) -> str:
    gap = inputs.gap
    slot1 = (
        f"Use this project for slot 1 (project_id {inputs.slot1_project.id}):\n"
        f"{inputs.slot1_project.text.strip()}"
        if inputs.slot1_project
        else 'No project for slot 1: set "slot1" to null. The slot is removed.'
    )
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
        slot1=slot1,
        experiences=_experience_list(inputs.master),
        skills=_skill_list(inputs.master),
        limits=_limits(),
        locked_keys=_locked_keys(),
        locked_json=_locked_json(),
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
