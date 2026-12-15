"""Cover letter: written only when the JD asks for one, in the JD's language.

Claude writes plain text. Code checks the Writing rules that can be checked (word
limit, no dashes, no stock AI words, formal "Sie" in German) and that every number
comes from the user's facts. One retry with the problems, then the step fails.
"""

from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.agent.cv_context import Fact, render_catalog
from app.agent.factcheck import FactSource
from app.agent.schemas import JobExtract
from app.agent.writing import writing_problems
from app.llm.claude import run_structured
from app.llm.prompts import load_prompt
from app.models import Language

MAX_WORDS = 300

Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=200, max_length=4000)]


class CoverLetter(BaseModel):
    model_config = ConfigDict(extra="ignore")

    subject: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    text: Body  # salutation, paragraphs and sign-off, separated by blank lines


def letter_problems(
    letter: CoverLetter, source: FactSource, language: Language, jd_text: str = ""
) -> list[str]:
    """Problems with the letter. Numbers may come from the facts or from the JD itself."""
    return writing_problems(
        letter.subject, source=source, language=language, jd_text=jd_text, label="subject"
    ) + writing_problems(
        letter.text,
        source=source,
        language=language,
        jd_text=jd_text,
        max_words=MAX_WORDS,
        label="letter",
    )


@dataclass(frozen=True)
class CoverInputs:
    language: Language
    jd_text: str
    extract: JobExtract
    gap_summary: str
    cv_text: str  # the tailored CV as plain text
    catalog: tuple[Fact, ...]
    source: FactSource


def build_prompt(inputs: CoverInputs) -> str:
    language = "German, formal 'Sie' throughout" if inputs.language == Language.DE else "English"
    return load_prompt(
        "cover_letter",
        language=language,
        role=inputs.extract.role,
        company=inputs.extract.company,
        jd_text=inputs.jd_text,
        gap_summary=inputs.gap_summary,
        cv_text=inputs.cv_text,
        facts=render_catalog(inputs.catalog),
        max_words=str(MAX_WORDS),
    )


def write_cover_letter(inputs: CoverInputs) -> CoverLetter:
    def check(letter: CoverLetter) -> None:
        problems = letter_problems(letter, inputs.source, inputs.language, inputs.jd_text)
        if problems:
            raise ValueError("Cover letter problems:\n- " + "\n- ".join(problems))

    return run_structured(
        "cover_letter", build_prompt(inputs), CoverLetter, allowed_tools=(), check=check
    )


def to_markdown(letter: CoverLetter) -> str:
    return f"**{letter.subject}**\n\n{letter.text.strip()}\n"
