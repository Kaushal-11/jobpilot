"""Structured outputs of Agent 1 steps, validated with Pydantic."""

from typing import Annotated, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.models import Language
from app.tools.dates import JobDates

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def _dedupe(items: list[str]) -> list[str]:
    """Strip, drop empties and drop case-insensitive repeats, keeping the first spelling."""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        text = item.strip()
        key = text.casefold()
        if text and key not in seen:
            seen.add(key)
            result.append(text)
    return result


class ContactHint(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    title: str | None = None
    email: str | None = None
    note: str | None = None

    @field_validator("name", "title", "email", "note")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        return _clean_optional(value)

    @field_validator("email")
    @classmethod
    def _plausible_email(cls, value: str | None) -> str | None:
        if value is not None and ("@" not in value or " " in value):
            raise ValueError(f"not an email address: {value!r}")
        return value

    def is_empty(self) -> bool:
        return not any((self.name, self.title, self.email, self.note))


class JobExtract(BaseModel):
    """What the extract step reads from a job description."""

    model_config = ConfigDict(extra="ignore")

    company: ShortText
    role: ShortText
    location: str | None = Field(default=None, max_length=200)
    language: Language
    cover_letter_required: bool
    required_skills: list[str] = []
    preferred_skills: list[str] = []
    contact_hints: list[ContactHint] = []
    # Posted, apply-by and start dates, only where the text states them.
    dates: JobDates = Field(default_factory=JobDates)

    @field_validator("location")
    @classmethod
    def _strip_location(cls, value: str | None) -> str | None:
        return _clean_optional(value)

    @field_validator("language", mode="before")
    @classmethod
    def _lower_language(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("required_skills", "preferred_skills")
    @classmethod
    def _clean_skills(cls, value: list[str]) -> list[str]:
        return _dedupe(value)

    @field_validator("contact_hints")
    @classmethod
    def _drop_empty_hints(cls, value: list[ContactHint]) -> list[ContactHint]:
        return [hint for hint in value if not hint.is_empty()]

    @model_validator(mode="after")
    def _required_wins(self) -> Self:
        """A skill listed as both required and preferred counts as required."""
        required = {s.casefold() for s in self.required_skills}
        self.preferred_skills = [s for s in self.preferred_skills if s.casefold() not in required]
        return self

    def summary(self) -> str:
        lang = self.language.value.upper()
        return f"{self.company}, {self.role} ({lang}), {len(self.required_skills)} required skills"
