"""The user's profile: whose CV this is and which of its projects always stay on it.

Read from `cv/profile.yaml` (see `examples/cv/profile.yaml`). Everything personal lives
under `cv/`, so the code works for anyone with their own CV in the same macro format.
There is no fallback: without a profile the app stops with a clear message instead of
quietly using example data.
"""

import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.config import get_settings

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
WordRange = tuple[int, int]
_KEY = re.compile(r"^[a-z][a-z0-9_]*$")


class ProfileError(RuntimeError):
    pass


class LockedProject(BaseModel):
    """A real project that keeps its slot on every CV and is rewritten per job."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Name = Field(description="Text in the \\project name that identifies it, e.g. 'MediBot'.")
    key: str = Field(default="", description="JSON key in the tailoring output; from the name.")
    words: WordRange = Field(description="Words across all its bullets (min, max).")
    bullets: int | None = Field(default=None, ge=1, le=3, description="Exact bullet count.")
    bullet_words: WordRange | None = Field(
        default=None, description="About this many words per bullet (warning only, +-1)."
    )

    @model_validator(mode="after")
    def _derive_key(self) -> "LockedProject":
        key = self.key or re.sub(r"[^a-z0-9]+", "_", self.name.lower()).strip("_")
        if not _KEY.match(key):
            raise ValueError(f"locked project '{self.name}': key must be a lowercase identifier")
        object.__setattr__(self, "key", key)
        return self

    def limit_text(self) -> str:
        """'30-40 words as two bullets of about 18-20 words each' and the like."""
        text = f"{self.words[0]}-{self.words[1]} words"
        if self.bullets:
            count = "two" if self.bullets == 2 else str(self.bullets)
            text += f" as {count} bullet{'s' if self.bullets != 1 else ''}"
            if self.bullet_words:
                text += f" of about {self.bullet_words[0]}-{self.bullet_words[1]} words each"
        return text


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Name
    cv_file: Name = Field(description="English content .tex in cv/master/.")
    cv_file_de: Name | None = Field(default=None, description="German content .tex, optional.")
    jd_project_words: WordRange = (50, 60)
    locked_projects: tuple[LockedProject, ...] = ()
    placeholder_markers: tuple[str, ...] = Field(
        default=(), description="Text marking a placeholder project that must never be used."
    )

    @model_validator(mode="after")
    def _unique(self) -> "Profile":
        keys = [p.key for p in self.locked_projects]
        if len(set(keys)) != len(keys) or "slot1" in keys:
            raise ValueError("locked project keys must be unique and not 'slot1'")
        return self

    @property
    def first_name(self) -> str:
        return self.name.split()[0]

    @property
    def locked_names(self) -> tuple[str, ...]:
        return tuple(p.name for p in self.locked_projects)

    def locked(self, name: str) -> LockedProject | None:
        return next((p for p in self.locked_projects if p.name == name), None)

    def locked_list(self) -> str:
        """'InterviewKit and MediBot'."""
        return join_and(list(self.locked_names)) or "none"

    def project_rules(self) -> str:
        """The project lines of the Resume rules, built from this profile."""
        n = len(self.locked_projects)
        slot1 = (
            "Slot 1 is the JD-specific project, chosen from "
            f"{self.first_name}'s real projects to fill the JD's remaining skill gaps."
        )
        if n == 0:
            lines = [f"- One project slot for a real project. {slot1}"]
        else:
            fixed = (
                f"Slot 2 is always {self.locked_names[0]}"
                if n == 1
                else f"Slots 2 {'and' if n == 2 else 'to'} {n + 1} are always {self.locked_list()}"
            )
            lines = [
                f"- {_count_word(n + 1)} project slots. {slot1} {fixed}, rewritten per JD to "
                "cover its required skills."
            ]
        for marker in self.placeholder_markers:
            lines.append(
                f"- The {marker} project in the master CV is a placeholder, not a real "
                "project. Never use it or any of its claims."
            )
        lines.append(
            "- If no real project fits slot 1, remove slot 1 entirely and use the space for "
            "stronger experience bullets and skills."
        )
        limits = [
            f"JD-specific project {self.jd_project_words[0]}-{self.jd_project_words[1]} "
            "words across two bullets."
        ]
        limits += [f"{p.name} {p.limit_text()}." for p in self.locked_projects]
        lines.append("- Word limits: " + " ".join(limits))
        return "\n".join(lines)

    def prompt_values(self) -> dict[str, str]:
        """Placeholders every prompt may use; filled in by `load_prompt`."""
        return {
            "name": self.name,
            "first_name": self.first_name,
            "locked_projects": self.locked_list(),
            "project_rules": self.project_rules(),
        }


def join_and(items: list[str]) -> str:
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _count_word(n: int) -> str:
    return {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five"}.get(n, str(n))


def load_profile(path: Path) -> Profile:
    if not path.is_file():
        raise ProfileError(
            f"No profile at {path}. Run `python scripts/init_profile.py` to start from the "
            "example, then put your own CV, facts and profile in cv/ (see README)."
        )
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    try:
        return Profile.model_validate(data)
    except ValueError as exc:
        raise ProfileError(f"{path} is not a valid profile: {exc}") from exc


@lru_cache
def get_profile() -> Profile:
    return load_profile(get_settings().profile_path)
