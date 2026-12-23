"""Intake: read a job posting's text, cheapest reliable way first.

1. Bundesagentur für Arbeit links: the BA's job details service.
2. A plain request and the page's schema.org `JobPosting` data (no browser, no Claude).
3. Headless Chromium for pages that need JavaScript, again reading `JobPosting` data.
4. Claude WebFetch, which copies the job text out of any readable page.
5. The text the browser saw, when Claude could not read the page.

`read_job_page(..., use_claude=False)` stops after step 3: the background prefetch uses
it so that new jobs get their text without spending Claude usage.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Self
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field, model_validator

from app.llm.claude import run_structured
from app.llm.prompts import load_prompt
from app.sources import arbeitsagentur as ba
from app.tools import browser
from app.tools.dates import JobDates
from app.tools.html_text import tidy
from app.tools.jobposting import PostingData, find_job_posting, posting_text

log = logging.getLogger("jobpilot.fetch")

# Shorter than this is a stub page or an error message, not a job description.
MIN_JD_CHARS = 200
# Page text read by the browser without structured data must be at least this long.
MIN_BROWSER_TEXT_CHARS = 800
MAX_JD_CHARS = 30_000
# Sites that refuse plain requests (bot protection): go to the browser straight away.
_BROWSER_FIRST = ("stepstone.", "indeed.")


class FetchResult(BaseModel):
    ok: bool
    jd_text: str | None = None
    reason: str | None = Field(default=None, max_length=500)
    # Filled by readers that know them (schema.org data, the BA); Claude leaves them out.
    title: str | None = Field(default=None, max_length=300)
    company: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=300)
    method: str | None = Field(default=None, max_length=40)
    dates: JobDates | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.jd_text is not None:
            self.jd_text = self.jd_text.strip()[:MAX_JD_CHARS] or None
        if self.ok and (self.jd_text is None or len(self.jd_text) < MIN_JD_CHARS):
            raise ValueError(
                f"ok is true but jd_text is missing or shorter than {MIN_JD_CHARS} characters"
            )
        if not self.ok:
            self.jd_text = None
            self.reason = (self.reason or "").strip() or "The page could not be read."
        return self


def fetch_jd(url: str) -> FetchResult:
    """Claude WebFetch on `url`. `ok=False` means the page could not be read."""
    prompt = load_prompt("intake", url=url)
    result = run_structured("intake", prompt, FetchResult, allowed_tools=["WebFetch"])
    result.method = "claude"
    return result


def http_get_html(url: str, timeout_s: float = 10.0) -> str | None:
    """The page's HTML from a plain request, or None when it is refused or not HTML."""
    try:
        with httpx.Client(
            timeout=timeout_s,
            follow_redirects=True,
            headers={
                "User-Agent": browser.USER_AGENT,
                "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
            },
        ) as client:
            response = client.get(url)
    except httpx.HTTPError as exc:
        log.info("Plain request to %s failed: %s", urlsplit(url).hostname, type(exc).__name__)
        return None
    content_type = response.headers.get("content-type", "")
    if response.status_code != 200 or "html" not in content_type:
        return None
    return response.text


@dataclass(frozen=True)
class PageReaders:
    """How each step reads; tests replace them."""

    # Looked up on each call, so a replaced module function (tests) is used.
    http_get: Callable[[str], str | None] = field(default=lambda url: http_get_html(url))
    render: Callable[[str], browser.RenderedPage] = field(default=lambda url: browser.render(url))
    ba_detail: Callable[[str], ba.BaDetail] = field(default=lambda ref: ba.read_detail(ref))
    claude: Callable[[str], FetchResult] = field(default=lambda url: fetch_jd(url))


def _from_posting(posting: PostingData, method: str) -> FetchResult | None:
    text = posting_text(posting)
    if len(text) < MIN_JD_CHARS:
        return None
    return FetchResult(
        ok=True,
        jd_text=text,
        title=(posting.title or "")[:300] or None,
        company=(posting.company or "")[:200] or None,
        location=(posting.location or "")[:300] or None,
        method=method,
        dates=None if posting.dates.is_empty() else posting.dates,
    )


def _browser_first(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(marker in host for marker in _BROWSER_FIRST)


def _read_ba(url: str, readers: PageReaders) -> FetchResult | None:
    ref = ba.ref_from_url(url)
    if ref is None:
        return None
    try:
        detail = readers.ba_detail(ref)
    except ba.ArbeitsagenturError as exc:
        log.info("BA job %s not read: %s", ref, exc)
        return None
    text = ba.detail_text(detail)
    if len(detail.description) < MIN_JD_CHARS:
        return None
    return FetchResult(
        ok=True,
        jd_text=text,
        title=detail.title,
        company=detail.company,
        location=(detail.location or "")[:300] or None,
        method="arbeitsagentur",
        dates=None if detail.dates.is_empty() else detail.dates,
    )


def read_job_page(
    url: str, readers: PageReaders | None = None, *, use_claude: bool = True
) -> FetchResult:
    """The job text behind `url`, read the cheapest reliable way (see module docstring).

    Claude errors (including the usage limit) propagate to the caller."""
    readers = readers or PageReaders()
    reasons: list[str] = []

    result = _read_ba(url, readers)
    if result is not None:
        return result

    if not _browser_first(url):
        page_html = readers.http_get(url)
        posting = find_job_posting(page_html) if page_html else None
        result = _from_posting(posting, "page data") if posting else None
        if result is not None:
            return result

    rendered: browser.RenderedPage | None = None
    try:
        rendered = readers.render(url)
    except browser.BrowserError as exc:
        reasons.append(str(exc))
    else:
        posting = find_job_posting(rendered.html)
        result = _from_posting(posting, "browser page data") if posting else None
        if result is not None:
            return result

    if use_claude:
        result = readers.claude(url)
        if result.ok:
            result.method = result.method or "claude"
            return result
        reasons.append(result.reason or "Claude could not read the page")

    if use_claude and rendered is not None:
        text = tidy(rendered.text)
        if len(text) >= MIN_BROWSER_TEXT_CHARS:
            return FetchResult(ok=True, jd_text=text, method="browser text")
        reasons.append("the page shows too little text")

    return FetchResult(ok=False, reason="; ".join(reasons)[:500] or "no job data found")
