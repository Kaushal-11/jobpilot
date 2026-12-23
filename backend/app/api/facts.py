"""The Knowledge page: read and edit `cv/facts.yaml`, and tidy text with Claude.

The agent reads facts.yaml fresh on every step, so a saved change applies to the next
run. Every save is validated against the facts schema first (nothing is written on an
error) and the previous facts.yaml is copied to `cv/facts.backups/` (the last 20 are
kept). Older setups kept project descriptions in `cv/projects/*.md`: they show as the
project's description, and the file of a deleted project is moved to the backups.
"""

import shutil
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any

import yaml
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, ValidationError

from app.agent.organize import MAX_TEXT, Kind, Organized, OrganizeFn, OrganizeInputs, organize_text
from app.agent.tailor import editable_skill_labels
from app.config import get_settings
from app.llm.claude import ClaudeError, ClaudeUsageLimit
from app.profile import get_profile
from app.tools.facts import Facts, missing_projects, with_project_files
from app.tools.latex.texdoc import TexDocument

router = APIRouter(prefix="/facts", tags=["facts"])

KEEP_BACKUPS = 20

HEADER = """\
# facts.yaml: every verifiable fact JobPilot may put in a CV, cover letter or email.
# Edited on the Knowledge page (saving there rewrites this file; the previous version is
# kept in cv/facts.backups/).
#
# Rules for the agent: wording may change, these facts may not. A number, tool, title,
# employer or date that is not here (or in the answers for a job) must not appear.
# Descriptions and notes are facts too: numbers and tools written there may be used.

"""


@dataclass(frozen=True)
class FactsFiles:
    facts: Path
    projects: Path
    backups: Path
    master_cv: Path | None = None  # for the CV's skill line names


def facts_files() -> FactsFiles:
    """Where the facts live (tests use temp copies)."""
    settings = get_settings()
    return FactsFiles(
        facts=settings.facts_path,
        projects=settings.projects_dir,
        backups=settings.cv_dir / "facts.backups",
        master_cv=settings.master_cv_dir / get_profile().cv_file,
    )


def organizer() -> OrganizeFn:
    """The Claude step behind "Organize with Claude" (tests replace it)."""
    return organize_text


FilesDep = Annotated[FactsFiles, Depends(facts_files)]
OrganizerDep = Annotated[OrganizeFn, Depends(organizer)]


class FactsState(BaseModel):
    facts: dict[str, Any]
    # Skill categories that are lines on the CV: they keep their names.
    cv_skill_labels: list[str]
    uncovered: list[str]  # files in cv/projects/ that no project uses


class FactsUpdate(BaseModel):
    facts: dict[str, Any]


class OrganizeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    kind: Kind
    title: str = Field(default="", max_length=200)


# ---------- reading ----------


def _cv_skill_labels(files: FactsFiles) -> list[str]:
    if files.master_cv is None or not files.master_cv.is_file():
        return []
    try:
        return list(editable_skill_labels(TexDocument.from_file(files.master_cv)))
    except (OSError, ValueError):
        return []


def _state(files: FactsFiles) -> FactsState:
    facts = _validate(yaml.safe_load(files.facts.read_text(encoding="utf-8")))
    return FactsState(
        facts=with_project_files(facts, files.projects).model_dump(mode="json", exclude_none=True),
        cv_skill_labels=_cv_skill_labels(files),
        uncovered=[p.name for p in missing_projects(facts, files.projects)],
    )


# ---------- validating and writing ----------


def _validate(data: object) -> Facts:
    try:
        return Facts.model_validate(data)
    except ValidationError as exc:
        problems = [
            f"{'.'.join(str(part) for part in err['loc']) or 'facts'}: {err['msg']}"
            for err in exc.errors()
        ]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "; ".join(problems)) from exc


class _Dumper(yaml.SafeDumper):
    """Multi-line text (details, notes) as readable `|` blocks."""


def _str(dumper: yaml.SafeDumper, value: str) -> yaml.Node:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _str)


def to_yaml(facts: Facts) -> str:
    data = facts.model_dump(mode="json", exclude_none=True)
    body = yaml.dump(data, Dumper=_Dumper, allow_unicode=True, sort_keys=False, width=100)
    return HEADER + body


def _backup(files: FactsFiles, source: Path, stamp: str) -> None:
    files.backups.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, files.backups / f"{source.stem}-{stamp}{source.suffix}")
    old = sorted(files.backups.glob("facts-*.yaml"))
    for path in old[:-KEEP_BACKUPS]:
        path.unlink()


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def _write_facts(files: FactsFiles, text: str) -> None:
    stamp = _stamp()
    if files.facts.is_file():
        _backup(files, files.facts, stamp)
    files.facts.write_text(text, encoding="utf-8")


def _move_removed_files(files: FactsFiles, facts: Facts, previous: Facts | None) -> None:
    """Move the description files of projects that were removed to the backups."""
    if previous is None:
        return
    kept = {p.source_file for p in facts.projects if p.source_file}
    stamp = _stamp()
    for project in previous.projects:
        old = project.source_file
        if not old or old in kept or not (files.projects / old).is_file():
            continue
        path = files.projects / old
        if path.is_file():
            files.backups.mkdir(parents=True, exist_ok=True)
            shutil.move(path, files.backups / f"{path.stem}-{stamp}{path.suffix}")


# ---------- routes ----------


@router.get("")
def read_facts(files: FilesDep) -> FactsState:
    if not files.facts.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{files.facts.name} does not exist yet.")
    return _state(files)


@router.put("")
def save_facts(data: FactsUpdate, files: FilesDep) -> FactsState:
    """Save the facts from the page's forms, with today's date."""
    facts = _validate({**data.facts, "updated": date.today().isoformat()})
    previous = (
        Facts.model_validate(yaml.safe_load(files.facts.read_text(encoding="utf-8")))
        if files.facts.is_file()
        else None
    )
    had = set(previous.skills) if previous else set()
    missing = [k for k in _cv_skill_labels(files) if k in had and k not in facts.skills]
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"skills: {', '.join(missing)} are skill lines on your CV and must stay.",
        )
    _write_facts(files, to_yaml(facts))
    _move_removed_files(files, facts, previous)
    return _state(files)


@router.post("/organize")
def organize(data: OrganizeRequest, run: OrganizerDep) -> Organized:
    """Claude splits the text into one-fact points and lists its tools. Nothing is saved."""
    try:
        return run(OrganizeInputs(text=data.text, kind=data.kind, title=data.title))
    except ClaudeUsageLimit as exc:
        when = f" It resets {exc.resets_at}." if exc.resets_at else ""
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, f"Claude usage limit reached.{when}"
        ) from exc
    except ClaudeError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Claude failed: {exc}") from exc
