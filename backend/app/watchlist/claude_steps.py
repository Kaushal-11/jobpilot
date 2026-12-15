"""The two watchlist steps that need Claude: reading a careers page without a feed, and
finding careers links for companies that have none yet."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Self
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator

from app.llm.claude import run_structured
from app.llm.prompts import load_prompt
from app.models import AtsKind
from app.watchlist.feeds import Posting, detect_ats

MAX_PAGE_POSTINGS = 100
DISCOVER_BATCH = 6
_JOB_BOARDS = ("linkedin.", "indeed.", "stepstone.", "glassdoor.", "xing.", "monster.")


def _http_url(value: str) -> str:
    parts = urlsplit(value.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"not an http(s) link: {value[:80]}")
    return value.strip()


class PagePosting(BaseModel):
    title: str = Field(min_length=2, max_length=300)
    url: str
    location: str | None = Field(default=None, max_length=300)

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        return _http_url(value)


class CareersPage(BaseModel):
    postings: list[PagePosting] = Field(default=[], max_length=MAX_PAGE_POSTINGS)
    note: str | None = None
    feed_url: str | None = None

    @field_validator("feed_url")
    @classmethod
    def _feed_or_none(cls, value: str | None) -> str | None:
        """Keep only links to a job feed JobPilot can read without Claude."""
        if value is None or not value.strip():
            return None
        url = _http_url(value)
        return url if detect_ats(url) != AtsKind.HTML else None


@dataclass(frozen=True)
class PageRead:
    """What Claude read from one careers page."""

    postings: list[Posting] = field(default_factory=list)
    note: str | None = None
    feed_url: str | None = None  # a public job feed the page links to or embeds


def read_careers_page(company: str, careers_url: str) -> PageRead:
    """Postings Claude read from the page (WebFetch only), its note and any feed link."""
    prompt = load_prompt(
        "watchlist_page",
        company=company,
        careers_url=careers_url,
        max_postings=str(MAX_PAGE_POSTINGS),
    )
    page = run_structured("watchlist_page", prompt, CareersPage, allowed_tools=["WebFetch"])
    postings = [Posting(p.title.strip(), p.url, p.location) for p in page.postings]
    return PageRead(postings, page.note, page.feed_url)


class FoundCareers(BaseModel):
    company: str
    careers_url: str | None = None
    source_url: str | None = None
    note: str | None = None

    @field_validator("careers_url", "source_url")
    @classmethod
    def _url_or_none(cls, value: str | None) -> str | None:
        return None if value is None or not value.strip() else _http_url(value)

    @model_validator(mode="after")
    def _sourced_and_not_a_job_board(self) -> Self:
        if self.careers_url is None:
            return self
        if self.source_url is None:
            raise ValueError(f"{self.company}: careers_url needs a source_url")
        host = (urlsplit(self.careers_url).hostname or "").lower()
        if any(board in host for board in _JOB_BOARDS):
            raise ValueError(f"{self.company}: {host} is a job board, not the company's site")
        return self


class Discovery(BaseModel):
    companies: list[FoundCareers]


def _company_line(name: str, avoid: Mapping[str, str]) -> str:
    if name not in avoid:
        return f"- {name}"
    return (
        f"- {name} (its current link {avoid[name]} shows no postings without a browser: "
        "find a different page, best a job feed host from the list below)"
    )


def discover_careers(
    companies: Sequence[str], avoid: Mapping[str, str] | None = None
) -> list[FoundCareers]:
    """Careers links for up to DISCOVER_BATCH companies in one Claude call.

    `avoid` maps a company to a link that did not work, so Claude looks for another one."""
    if not companies:
        return []
    names = list(companies)[:DISCOVER_BATCH]

    def same_companies(found: Discovery) -> None:
        if [c.company.casefold() for c in found.companies] != [n.casefold() for n in names]:
            raise ValueError(
                "answer must list exactly these companies, in this order: " + ", ".join(names)
            )

    lines = "\n".join(_company_line(n, avoid or {}) for n in names)
    prompt = load_prompt("watchlist_discover", companies=lines)
    found = run_structured(
        "watchlist_discover",
        prompt,
        Discovery,
        allowed_tools=["WebSearch", "WebFetch"],
        check=same_companies,
    )
    return found.companies
