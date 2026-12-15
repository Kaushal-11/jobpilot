"""Contacts step: the company's domain (for Hunter) and 2-4 relevant public LinkedIn
profiles, found by Claude with WebSearch only.

Code checks what it can: a domain must look like one, must not be a job board, ATS or
mail provider, and must come with a source URL (hard rule 5); profile URLs must be
public `linkedin.com/in/...` profiles, unique, each with a one-line reason and the
search result it came from.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.agent.schemas import JobExtract
from app.llm.claude import run_structured
from app.llm.prompts import load_prompt

MAX_PEOPLE = 4
_DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")
_LINKEDIN = re.compile(
    r"^https?://(?:[a-z]{2,3}\.)?linkedin\.com/in/([A-Za-z0-9\-_%]{3,100})/?(?:\?.*)?$"
)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,24})")

# Domains that host many companies' jobs or mail; Hunter would return the wrong people.
NOT_COMPANY_DOMAINS: frozenset[str] = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "outlook.com",
        "hotmail.com",
        "yahoo.com",
        "gmx.de",
        "gmx.net",
        "web.de",
        "t-online.de",
        "icloud.com",
        "proton.me",
        "protonmail.com",
        "linkedin.com",
        "indeed.com",
        "stepstone.de",
        "xing.com",
        "glassdoor.com",
        "greenhouse.io",
        "lever.co",
        "personio.de",
        "personio.com",
        "smartrecruiters.com",
        "workday.com",
        "myworkdayjobs.com",
        "join.com",
        "recruitee.com",
        "workable.com",
        "softgarden.io",
        "softgarden.de",
        "successfactors.com",
        "successfactors.eu",
        "ashbyhq.com",
        "teamtailor.com",
        "bamboohr.com",
        "jobs.lever.co",
    }
)

Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Url = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^https?://\S+$")]


def normalize_domain(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"^https?://", "", value).split("/")[0].split(":")[0]
    return value.removeprefix("www.")


def is_company_domain(domain: str) -> bool:
    domain = normalize_domain(domain)
    if not _DOMAIN.match(domain):
        return False
    return not any(domain == d or domain.endswith("." + d) for d in NOT_COMPANY_DOMAINS)


def normalize_linkedin(url: str) -> str | None:
    """`https://www.linkedin.com/in/<slug>` for a public profile URL, else None."""
    match = _LINKEDIN.match(url.strip())
    return f"https://www.linkedin.com/in/{match.group(1)}" if match else None


class Person(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: Line
    title: str | None = Field(default=None, max_length=200)
    linkedin_url: str
    reason: Line
    source_url: Url

    @field_validator("linkedin_url")
    @classmethod
    def _public_profile(cls, value: str) -> str:
        normalized = normalize_linkedin(value)
        if normalized is None:
            raise ValueError(f"not a public linkedin.com/in/ profile URL: {value!r}")
        return normalized

    @field_validator("reason")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if "\n" in value:
            raise ValueError("reason must be one line")
        return value


class ContactSearch(BaseModel):
    """What Claude returns for the contacts step."""

    model_config = ConfigDict(extra="ignore")

    company_domain: str | None = None
    domain_source_url: str | None = None
    people: list[Person] = Field(default=[], max_length=MAX_PEOPLE)

    @field_validator("company_domain")
    @classmethod
    def _domain(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        domain = normalize_domain(value)
        if not is_company_domain(domain):
            raise ValueError(
                f"'{value}' is not the company's own domain (job boards, ATS and mail "
                "providers are not allowed); use null if unsure"
            )
        return domain

    @model_validator(mode="after")
    def _sourced_and_unique(self) -> Self:
        if self.company_domain and not (
            self.domain_source_url and re.match(r"^https?://\S+$", self.domain_source_url)
        ):
            raise ValueError("company_domain needs domain_source_url (the page that shows it)")
        urls = [p.linkedin_url for p in self.people]
        if len(urls) != len(set(urls)):
            raise ValueError("people: the same LinkedIn profile is listed twice")
        return self


def domain_from_jd(extract: JobExtract, jd_text: str) -> str | None:
    """A company domain taken from an email address in the JD itself, if there is one."""
    emails = [h.email for h in extract.contact_hints if h.email]
    emails += [m.group(0) for m in _EMAIL.finditer(jd_text)]
    for email in emails:
        domain = normalize_domain(email.rsplit("@", 1)[-1])
        if is_company_domain(domain):
            return domain
    return None


@dataclass(frozen=True)
class ContactInputs:
    extract: JobExtract
    jd_text: str
    job_url: str | None
    known_domain: str | None  # from the JD; then Claude does not need to look it up


def build_prompt(inputs: ContactInputs) -> str:
    e = inputs.extract
    domain = (
        f"Known from the job description: {inputs.known_domain}. Return it with the job URL "
        "or the JD as source; do not search for it."
        if inputs.known_domain
        else "Find the company's own website domain (e.g. lumora-audio.com) with a source URL."
    )
    return load_prompt(
        "contacts",
        company=e.company,
        role=e.role,
        location=e.location or "not stated",
        job_url=inputs.job_url or "not available",
        domain_task=domain,
        max_people=str(MAX_PEOPLE),
        jd_text=inputs.jd_text,
    )


def find_contacts(inputs: ContactInputs) -> ContactSearch:
    return run_structured(
        "contacts", build_prompt(inputs), ContactSearch, allowed_tools=["WebSearch"]
    )


def split_name(name: str) -> tuple[str, str] | None:
    """('Jana', 'Weber') for 'Jana Weber'; None if there is no first and last name."""
    parts = [p for p in re.split(r"\s+", name.strip()) if p and not p.endswith(".")]
    return (parts[0], parts[-1]) if len(parts) >= 2 else None


def rank_hr_titles(titles: Sequence[str | None]) -> list[int]:
    """Indices ordered recruiters and talent people first, then other HR."""

    def score(title: str | None) -> int:
        t = (title or "").lower()
        if any(k in t for k in ("recruit", "talent", "acquisition")):
            return 0
        if any(k in t for k in ("hr", "people", "personal")):
            return 1
        return 2

    return sorted(range(len(titles)), key=lambda i: score(titles[i]))
