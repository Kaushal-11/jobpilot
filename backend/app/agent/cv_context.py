"""What the agent knows about the user, turned into prompt text with citable references.

- `fact_catalog` lists every fact from `facts.yaml` (and the user's answers for the job)
  under a stable reference such as `experience:speech-lab` or `answer:12`. Claude must
  cite these references as evidence, and code checks that each one exists.
- `cv_plain_text` renders the master CV without the placeholder project, so Claude
  never sees its claims.
- `load_project_files` reads `cv/projects/*.md` fresh on every run.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from app.config import get_settings
from app.profile import get_profile
from app.tools.facts import Facts, load_facts, missing_projects
from app.tools.latex.rules import project_kind
from app.tools.latex.texdoc import TexDocument
from app.tools.latex.text import latex_to_plain

# Order of sections in the plain-text CV given to Claude.
_CV_SECTIONS: tuple[tuple[str, str], ...] = (
    ("education", "Education"),
    ("project", "Projects"),
    ("experience", "Experience"),
    ("skill", "Skills"),
    ("certification", "Certifications"),
    ("publication", "Publications"),
    ("hackathon", "Hackathons"),
)


class FactsNotConfirmedError(ValueError):
    pass


@dataclass(frozen=True)
class Fact:
    ref: str
    text: str


@dataclass(frozen=True)
class KnownAnswer:
    """An answered question, detached from the database session."""

    id: int
    question: str
    answer: str


@dataclass(frozen=True)
class ProjectFile:
    id: str  # file stem, e.g. "speech-search" for speech-search.md
    file_name: str
    text: str


@dataclass(frozen=True)
class CvContext:
    facts: Facts
    cv_text: str
    projects: tuple[ProjectFile, ...]
    # Project files that facts.yaml does not cover yet (their facts cannot be checked).
    uncovered_projects: tuple[str, ...] = ()


# ---------- facts ----------


def _join(items: Sequence[str]) -> str:
    return ", ".join(items)


def fact_catalog(facts: Facts, answers: Sequence[KnownAnswer] = ()) -> list[Fact]:
    """Every fact under a stable reference. Answered questions become `answer:<id>`."""
    catalog: list[Fact] = []
    langs = _join([f"{lang} ({level})" for lang, level in facts.person.languages.items()])
    catalog.append(Fact("person:languages", f"Spoken languages: {langs}"))
    catalog.append(Fact("person:location", f"Location: {facts.person.location}"))

    for i, edu in enumerate(facts.education):
        grade = f", {edu.grade}" if edu.grade else ""
        catalog.append(
            Fact(f"education:{i}", f"{edu.degree}, {edu.institution}, {edu.dates}{grade}")
        )

    for exp in facts.experience:
        parts = [f"{exp.role}, {exp.org}, {exp.dates}, {exp.location}"]
        parts.append(f"Tools: {_join(exp.tools)}")
        parts += [
            f"Metric: {m.value}{' ' + m.unit if m.unit else ''} ({m.context})" for m in exp.metrics
        ]
        parts += [f"Claim: {c}" for c in exp.claims]
        if exp.details:
            parts.append(f"Details: {exp.details.strip()}")
        catalog.append(Fact(f"experience:{exp.id}", ". ".join(parts)))

    for proj in facts.projects:
        parts = [f"Project {proj.name}", f"Tools: {_join(proj.tools)}"]
        parts += [
            f"Metric: {m.value}{' ' + m.unit if m.unit else ''} ({m.context})" for m in proj.metrics
        ]
        parts += [f"Claim: {c}" for c in proj.claims]
        if proj.details:
            parts.append(f"Details: {proj.details.strip()}")
        catalog.append(Fact(f"projects:{proj.id}", ". ".join(parts)))

    for label, items in facts.skills.items():
        catalog.append(Fact(f"skills:{label}", f"Skills ({label}): {_join(items)}"))

    for kind, entries in (
        ("certifications", facts.certifications),
        ("publications", facts.publications),
        ("hackathons", facts.hackathons),
    ):
        for i, entry in enumerate(entries):
            catalog.append(Fact(f"{kind}:{i}", f"{entry.name}, {entry.date}: {entry.detail}"))

    for note in facts.notes:
        catalog.append(Fact(f"notes:{note.id}", f"{note.title}: {note.text.strip()}"))

    for answer in answers:
        catalog.append(
            Fact(
                f"answer:{answer.id}",
                f"Q: {answer.question} A ({get_profile().first_name}): {answer.answer}",
            )
        )
    return catalog


def render_catalog(catalog: Sequence[Fact]) -> str:
    return "\n".join(f"[{fact.ref}] {fact.text}" for fact in catalog)


# ---------- master CV ----------


def cv_plain_text(doc: TexDocument) -> str:
    """The master CV as readable text, without the placeholder project."""
    lines = [f"Role line: {latex_to_plain(doc.role)}"]
    for macro, heading in _CV_SECTIONS:
        entries = doc.of(macro)
        if macro == "project":
            entries = [e for e in entries if project_kind(e) != "placeholder"]
        if not entries:
            continue
        lines.append(f"\n## {heading}")
        for entry in entries:
            args = [latex_to_plain(a.text).strip().rstrip(",") for a in entry.args]
            lines.append("- " + " | ".join(a for a in args if a))
            if entry.bullets is not None:
                lines += [f"    * {b.plain}" for b in entry.bullets.items]
    return "\n".join(lines)


# ---------- project bank ----------


def load_project_files(projects_dir: Path) -> list[ProjectFile]:
    if not projects_dir.is_dir():
        return []
    return [
        ProjectFile(id=path.stem, file_name=path.name, text=path.read_text(encoding="utf-8"))
        for path in sorted(projects_dir.glob("*.md"))
        if not path.name.startswith(("_", "."))
    ]


def render_projects(projects: Sequence[ProjectFile]) -> str:
    if not projects:
        return "(none: cv/projects/ is empty, so slot 1 must be removed)"
    return "\n\n".join(f"### project_id: {p.id}\n{p.text.strip()}" for p in projects)


# ---------- loading ----------


def load_cv_context(
    facts_path: Path | None = None,
    master_cv: Path | None = None,
    projects_dir: Path | None = None,
) -> CvContext:
    """Read facts.yaml, the master CV and cv/projects/ (fresh every call)."""
    settings = get_settings()
    facts_path = facts_path or settings.facts_path
    master_cv = master_cv or settings.master_cv_dir / get_profile().cv_file
    projects_dir = projects_dir or settings.projects_dir

    facts = load_facts(facts_path)
    if not facts.confirmed:
        raise FactsNotConfirmedError(
            f"{facts_path.name} is not confirmed. Review it and set `confirmed: true`."
        )
    projects = load_project_files(projects_dir)
    uncovered = tuple(p.name for p in missing_projects(facts, projects_dir))
    return CvContext(
        facts=facts,
        cv_text=cv_plain_text(TexDocument.from_file(master_cv)),
        projects=tuple(projects),
        uncovered_projects=uncovered,
    )


ContextLoader = Callable[[], CvContext]
