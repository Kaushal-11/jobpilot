"""Drafts step: a cold email to HR and one LinkedIn note per profile.

Claude writes plain text; code checks the Writing rules (email under 110 words, notes
under 280 characters, no dashes or stock words, formal "Sie" in German, numbers from
the user's facts) and that there is exactly one note per profile. Nothing is sent.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.agent.contacts import normalize_linkedin
from app.agent.cv_context import Fact, render_catalog
from app.agent.factcheck import FactSource
from app.agent.schemas import JobExtract
from app.agent.writing import writing_problems
from app.llm.claude import run_structured
from app.llm.prompts import load_prompt
from app.models import Language

MAX_EMAIL_WORDS = 110
MAX_NOTE_CHARS = 280

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Note(BaseModel):
    model_config = ConfigDict(extra="ignore")

    linkedin_url: str
    text: Text


class Outreach(BaseModel):
    """What Claude returns for the drafts step."""

    model_config = ConfigDict(extra="ignore")

    email_subject: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    email_body: Text
    notes: list[Note] = Field(default=[])


@dataclass(frozen=True)
class Recipient:
    name: str | None
    title: str | None
    address: str  # email or LinkedIn URL
    reason: str | None = None


@dataclass(frozen=True)
class OutreachInputs:
    language: Language
    jd_text: str
    extract: JobExtract
    gap_summary: str
    cv_text: str  # the tailored CV
    catalog: tuple[Fact, ...]
    source: FactSource
    hr: Recipient | None
    people: tuple[Recipient, ...]
    linkedin_url: str | None  # the user's profile, may be mentioned in the email


def outreach_problems(out: Outreach, inputs: OutreachInputs) -> list[str]:
    def check(
        text: str, label: str, *, max_words: int | None = None, max_chars: int | None = None
    ) -> list[str]:
        return writing_problems(
            text,
            source=inputs.source,
            language=inputs.language,
            jd_text=inputs.jd_text,
            label=label,
            max_words=max_words,
            max_chars=max_chars,
        )

    problems = check(out.email_subject, "email subject")
    problems += check(out.email_body, "email body", max_words=MAX_EMAIL_WORDS)
    expected = {p.address for p in inputs.people}
    seen: list[str] = []
    for note in out.notes:
        url = normalize_linkedin(note.linkedin_url) or note.linkedin_url
        seen.append(url)
        if url not in expected:
            problems.append(f"note for {note.linkedin_url}: not one of the given profiles")
        problems += check(note.text, f"note for {url}", max_chars=MAX_NOTE_CHARS)
    missing = sorted(expected - set(seen))
    if missing:
        problems.append(f"notes missing for {missing}: write exactly one note per profile")
    if len(seen) != len(set(seen)):
        problems.append("more than one note for the same profile")
    return problems


def _people(people: Sequence[Recipient]) -> str:
    if not people:
        return "(none: return an empty notes list)"
    return "\n".join(
        f"- {p.address}: {p.name or 'unknown'}, {p.title or 'title unknown'}. {p.reason or ''}"
        for p in people
    )


def build_prompt(inputs: OutreachInputs) -> str:
    hr = (
        f"{inputs.hr.name or 'name unknown'} ({inputs.hr.title or 'HR'})"
        if inputs.hr
        else "No verified HR address was found. Address the hiring team in general."
    )
    language = "German, formal 'Sie' throughout" if inputs.language == Language.DE else "English"
    return load_prompt(
        "outreach",
        language=language,
        role=inputs.extract.role,
        company=inputs.extract.company,
        hr=hr,
        people=_people(inputs.people),
        max_email_words=str(MAX_EMAIL_WORDS),
        max_note_chars=str(MAX_NOTE_CHARS),
        linkedin=inputs.linkedin_url or "not available",
        gap_summary=inputs.gap_summary,
        cv_text=inputs.cv_text,
        facts=render_catalog(inputs.catalog),
        jd_text=inputs.jd_text,
    )


def write_outreach(inputs: OutreachInputs) -> Outreach:
    def check(out: Outreach) -> None:
        problems = outreach_problems(out, inputs)
        if problems:
            raise ValueError("Draft problems:\n- " + "\n- ".join(problems))

    return run_structured("drafts", build_prompt(inputs), Outreach, allowed_tools=(), check=check)


def email_markdown(out: Outreach, to: str | None) -> str:
    header = f"To: {to}" if to else "To: (no verified HR email found; add a recipient)"
    return f"{header}\nSubject: {out.email_subject}\n\n{out.email_body.strip()}\n"


def notes_markdown(out: Outreach, people: Sequence[Recipient]) -> str:
    names = {p.address: p.name or p.address for p in people}
    blocks = []
    for note in out.notes:
        url = normalize_linkedin(note.linkedin_url) or note.linkedin_url
        blocks.append(f"## {names.get(url, url)}\n{url}\n\n{note.text.strip()}\n")
    return "\n".join(blocks) if blocks else "No LinkedIn profiles were found for this job.\n"
