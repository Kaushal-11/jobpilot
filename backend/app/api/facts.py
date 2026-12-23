"""The Knowledge page: read and edit `cv/facts.yaml` and the project files in `cv/projects/`.

The agent reads both fresh on every step, so a saved change applies to the next run.
Every save is validated against the facts schema first (nothing is written on an error)
and the previous facts.yaml is copied to `cv/facts.backups/` (the last 20 are kept).
Project files of deleted projects are moved there too, never deleted.
"""

import re
import shutil
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any

import yaml
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ValidationError

from app.config import get_settings
from app.profile import get_profile
from app.tools.facts import Facts, missing_projects
from app.tools.latex.rules import kind_of_name

router = APIRouter(prefix="/facts", tags=["facts"])

KEEP_BACKUPS = 20
_PROJECT_FILE = re.compile(r"^[a-z0-9][a-z0-9-]*\.md$")

HEADER = """\
# facts.yaml: every verifiable fact JobPilot may put in a CV, cover letter or email.
# Edited on the Knowledge page (saving there rewrites this file; the previous version is
# kept in cv/facts.backups/).
#
# Rules for the agent: wording may change, these facts may not. A number, tool, title,
# employer or date that is not here (or in the answers for a job) must not appear.
# `details` and `notes` are facts too: numbers and tools written there may be used.

"""


@dataclass(frozen=True)
class FactsFiles:
    facts: Path
    projects: Path
    backups: Path


def facts_files() -> FactsFiles:
    """Where the facts live (tests use temp copies)."""
    settings = get_settings()
    return FactsFiles(
        facts=settings.facts_path,
        projects=settings.projects_dir,
        backups=settings.cv_dir / "facts.backups",
    )


FilesDep = Annotated[FactsFiles, Depends(facts_files)]


class FactsState(BaseModel):
    facts: dict[str, Any]
    yaml: str
    project_files: dict[str, str]  # file name in cv/projects/ -> Markdown text
    locked: list[str]  # names of the projects that stay on every CV
    uncovered: list[str]  # project files without a facts entry


class FactsUpdate(BaseModel):
    facts: dict[str, Any]
    # Project descriptions to write, by file name (only the changed ones are needed).
    project_files: dict[str, str] = {}


class YamlUpdate(BaseModel):
    text: str


# ---------- reading ----------


def _project_files(folder: Path) -> dict[str, str]:
    if not folder.is_dir():
        return {}
    return {
        p.name: p.read_text(encoding="utf-8")
        for p in sorted(folder.glob("*.md"))
        if not p.name.startswith(("_", "."))
    }


def _locked_names(facts: Facts) -> list[str]:
    """The facts names of the locked projects (matched like the CV does, by kind)."""
    locked = set(get_profile().locked_names)
    return [p.name for p in facts.projects if kind_of_name(p.name) in locked]


def _state(files: FactsFiles) -> FactsState:
    text = files.facts.read_text(encoding="utf-8")
    facts = _validate(yaml.safe_load(text))
    return FactsState(
        facts=facts.model_dump(mode="json", exclude_none=True),
        yaml=text,
        project_files=_project_files(files.projects),
        locked=_locked_names(facts),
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


def _check_file_name(name: str) -> None:
    if not _PROJECT_FILE.match(name):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"'{name}' is not a project file name (lower-case letters, digits, dashes, .md).",
        )


def _write_facts(files: FactsFiles, text: str) -> None:
    stamp = _stamp()
    if files.facts.is_file():
        _backup(files, files.facts, stamp)
    files.facts.write_text(text, encoding="utf-8")


def _sync_project_files(
    files: FactsFiles, facts: Facts, previous: Facts | None, texts: dict[str, str]
) -> None:
    """Write the given descriptions; move files of projects that were removed."""
    files.projects.mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        (files.projects / name).write_text(text.rstrip() + "\n", encoding="utf-8")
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
    """Save the facts from the page's forms, with today's date, and the changed project
    descriptions. Every project description must belong to a project in the facts."""
    for name in data.project_files:
        _check_file_name(name)
    facts = _validate({**data.facts, "updated": date.today().isoformat()})
    linked = {p.source_file for p in facts.projects if p.source_file}
    stray = sorted(set(data.project_files) - linked)
    if stray:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"No project in the facts uses {', '.join(stray)}.",
        )
    for project in facts.projects:
        if project.source_file:
            _check_file_name(project.source_file)
    previous = (
        Facts.model_validate(yaml.safe_load(files.facts.read_text(encoding="utf-8")))
        if files.facts.is_file()
        else None
    )
    _write_facts(files, to_yaml(facts))
    _sync_project_files(files, facts, previous, data.project_files)
    return _state(files)


@router.put("/yaml")
def save_facts_yaml(data: YamlUpdate, files: FilesDep) -> FactsState:
    """Save facts.yaml exactly as written (comments kept), if it is valid."""
    try:
        parsed = yaml.safe_load(data.text)
    except yaml.YAMLError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Not valid YAML: {exc}"
        ) from exc
    _validate(parsed)
    _write_facts(files, data.text if data.text.endswith("\n") else data.text + "\n")
    return _state(files)
