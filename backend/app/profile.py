"""The user's profile: whose CV this is and how many project slots it has.

Read from `cv/profile.yaml` (see `examples/cv/profile.yaml`). Everything personal lives
under `cv/`, so the code works for anyone with their own CV in the same macro format.
There is no fallback: without a profile the app stops with a clear message instead of
quietly using example data.
"""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.config import get_settings

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
WordRange = tuple[int, int]


class ProfileError(RuntimeError):
    pass


class ProjectSlot(BaseModel):
    """One project position on the CV: slot 1 is the best match for the job."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    words: WordRange = Field(description="Words across all its bullets (min, max).")
    bullets: int | None = Field(default=None, ge=1, le=3, description="Exact bullet count.")
    bullet_words: WordRange | None = Field(
        default=None, description="About this many words per bullet (warning only, +-1)."
    )

    def limit_text(self) -> str:
        """'30-40 words as two bullets of about 18-20 words each' and the like."""
        text = f"{self.words[0]}-{self.words[1]} words"
        if self.bullets:
            count = "two" if self.bullets == 2 else str(self.bullets)
            text += f" as {count} bullet{'s' if self.bullets != 1 else ''}"
            if self.bullet_words:
                text += f" of about {self.bullet_words[0]}-{self.bullet_words[1]} words each"
        return text


DEFAULT_SLOTS = (
    ProjectSlot(words=(50, 60), bullets=2),
    ProjectSlot(words=(40, 50)),
    ProjectSlot(words=(30, 40), bullets=2, bullet_words=(18, 20)),
)


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Name
    cv_file: Name = Field(description="English content .tex in cv/master/.")
    cv_file_de: Name | None = Field(default=None, description="German content .tex, optional.")
    project_slots: tuple[ProjectSlot, ...] = Field(
        default=DEFAULT_SLOTS,
        description="Project positions on the CV, best match first. Each job fills them "
        "with the best-matching projects from facts.yaml.",
    )
    pinned_projects: tuple[Name, ...] = Field(
        default=(), description="Project names that take one of the slots on every CV."
    )
    placeholder_markers: tuple[str, ...] = Field(
        default=(), description="Text marking a placeholder project that must never be used."
    )

    @model_validator(mode="before")
    @classmethod
    def _from_locked(cls, data: Any) -> Any:
        """Profiles written before slots: a JD project slot plus fixed (locked) projects."""
        if not isinstance(data, dict) or "project_slots" in data:
            return data
        if "jd_project_words" not in data and "locked_projects" not in data:
            return data
        data = dict(data)
        slots: list[dict[str, Any]] = [
            {"words": data.pop("jd_project_words", (50, 60)), "bullets": 2}
        ]
        pinned: list[str] = []
        for locked in data.pop("locked_projects", None) or []:
            slot = {k: v for k, v in locked.items() if k in ("words", "bullets", "bullet_words")}
            slots.append(slot)
            pinned.append(locked["name"])
        data["project_slots"] = slots
        data.setdefault("pinned_projects", pinned)
        return data

    @model_validator(mode="after")
    def _enough_slots(self) -> "Profile":
        if len(self.pinned_projects) > len(self.project_slots):
            raise ValueError("more pinned projects than project slots")
        return self

    @property
    def first_name(self) -> str:
        return self.name.split()[0]

    @property
    def slot_count(self) -> int:
        return len(self.project_slots)

    def slot(self, index: int) -> ProjectSlot | None:
        """The slot at a 0-based CV position, or None past the last slot."""
        return self.project_slots[index] if 0 <= index < len(self.project_slots) else None

    def pinned_list(self) -> str:
        """'InterviewKit and MediBot', or 'none'."""
        return join_and(list(self.pinned_projects)) or "none"

    def project_rules(self) -> str:
        """The project lines of the Resume rules, built from this profile."""
        n = self.slot_count
        lines = [
            f"- Up to {_count_word(n).lower()} project slots. Each job fills them with "
            f"{self.first_name}'s real projects from the facts that best match the JD, the "
            "best match in slot 1. A project's bullets use only that project's facts (and "
            "answers for this job)."
        ]
        if self.pinned_projects:
            verb = "takes" if len(self.pinned_projects) == 1 else "take"
            lines.append(f"- {self.pinned_list()} always {verb} one of the slots.")
        for marker in self.placeholder_markers:
            lines.append(
                f"- The {marker} project in the master CV is a placeholder, not a real "
                "project. Never use it or any of its claims."
            )
        lines.append(
            f"- If fewer than {n} projects fit the JD, remove the empty slots and use the "
            "space for stronger experience bullets and skills."
        )
        limits = [f"slot {i} {s.limit_text()}." for i, s in enumerate(self.project_slots, 1)]
        lines.append("- Word limits by position: " + " ".join(limits))
        return "\n".join(lines)

    def prompt_values(self) -> dict[str, str]:
        """Placeholders every prompt may use; filled in by `load_prompt`."""
        return {
            "name": self.name,
            "first_name": self.first_name,
            "slot_count": str(self.slot_count),
            "pinned_projects": self.pinned_list(),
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
