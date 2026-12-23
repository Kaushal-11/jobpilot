"""`cv/facts.yaml`: every verifiable fact about the user, confirmed by them.

The fact checker (Phase 5) accepts a number, tool, title or date in a tailored CV only
if it appears here or in the user's answers for that job.
"""

from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.tools.latex.rules import PLACEHOLDER, kind_of_name


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Metric(_Strict):
    value: str = Field(min_length=1, description="As written, e.g. '0.23', '100+', '97.4%'.")
    unit: str | None = None
    context: str = Field(min_length=1, description="What the number measures.")


class Person(_Strict):
    name: str
    location: str
    languages: dict[str, str]
    links: dict[str, str] = Field(
        default={}, description="Public profiles by name, e.g. {'github': 'https://...'}."
    )


class Education(_Strict):
    institution: str
    degree: str
    dates: str
    grade: str | None = None


class Experience(_Strict):
    id: str
    role: str
    org: str
    dates: str
    location: str
    tools: list[str]
    metrics: list[Metric] = []
    claims: list[str] = []
    details: str | None = Field(
        default=None,
        description="More about it in your own words; numbers and tools here count as facts.",
    )


class Project(_Strict):
    id: str
    name: str
    source_file: str | None = Field(
        default=None, description="File name in cv/projects/, or None if it comes from the CV."
    )
    tools: list[str]
    metrics: list[Metric] = []
    claims: list[str] = []
    details: str | None = Field(
        default=None,
        description="More about it in your own words; numbers and tools here count as facts.",
    )

    @field_validator("name")
    @classmethod
    def _not_placeholder(cls, value: str) -> str:
        if kind_of_name(value) == PLACEHOLDER:
            raise ValueError("A placeholder project is not a real project.")
        return value


class Achievement(_Strict):
    name: str
    date: str
    detail: str
    url: str | None = Field(default=None, description="Public proof: certificate or paper link.")
    doi: str | None = None

    @field_validator("url")
    @classmethod
    def _http_url(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith(("https://", "http://")):
            raise ValueError("url must start with http:// or https://")
        return value


class Note(_Strict):
    """Free-form knowledge that fits no other section: courses, side work, tools used..."""

    id: str = Field(min_length=1, pattern=r"^[a-z0-9][a-z0-9-]*$")
    title: str = Field(min_length=1)
    text: str = Field(min_length=1)


class Facts(_Strict):
    confirmed: bool = Field(description="Set to true by the user after reviewing every entry.")
    updated: date
    person: Person
    education: list[Education]
    experience: list[Experience]
    projects: list[Project]
    skills: dict[str, list[str]]
    certifications: list[Achievement] = []
    publications: list[Achievement] = []
    hackathons: list[Achievement] = []
    notes: list[Note] = []

    @field_validator("experience", "projects", "notes")
    @classmethod
    def _unique_ids(
        cls, items: list[Experience] | list[Project] | list[Note]
    ) -> list[Experience] | list[Project] | list[Note]:
        ids = [item.id for item in items]
        duplicates = {i for i in ids if ids.count(i) > 1}
        if duplicates:
            raise ValueError(f"Duplicate ids: {', '.join(sorted(duplicates))}")
        return items

    def all_tools(self) -> set[str]:
        tools = {t for e in self.experience for t in e.tools}
        tools |= {t for p in self.projects for t in p.tools}
        tools |= {s for items in self.skills.values() for s in items}
        return tools

    def all_metric_values(self) -> set[str]:
        return {m.value for e in self.experience for m in e.metrics} | {
            m.value for p in self.projects for m in p.metrics
        }


def load_facts(path: Path) -> Facts:
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return Facts.model_validate(data)


def missing_projects(facts: Facts, projects_dir: Path) -> list[Path]:
    """Project files in cv/projects/ that facts.yaml does not cover yet."""
    if not projects_dir.is_dir():
        return []
    known = {p.source_file for p in facts.projects if p.source_file}
    return sorted(
        path
        for path in projects_dir.glob("*.md")
        if path.name not in known and not path.name.startswith(("_", "."))
    )
