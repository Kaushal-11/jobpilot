"""Read a careers page in headless Chromium, for pages that load their jobs with JavaScript.

First, look for a job feed: many careers pages call Greenhouse, Lever, SmartRecruiters,
Personio or Workday from the browser, or link to their job pages. A feed found that way
is read without Claude, and the company is switched to it for good (see `check.py`).
Without a feed, the page's links are given to Claude (no tools) to pick the postings,
which avoids a WebFetch that would not see the JavaScript-loaded jobs anyway.
"""

import re
from collections import Counter
from collections.abc import Callable
from urllib.parse import urlsplit

from app.llm.claude import run_structured
from app.llm.prompts import load_prompt
from app.tools import browser
from app.watchlist.claude_steps import MAX_PAGE_POSTINGS, CareersPage, PageRead
from app.watchlist.feeds import Posting

MAX_LINKS_FOR_CLAUDE = 300
_NAV = re.compile(
    r"^(home|login|log in|sign in|anmelden|registrieren|impressum|datenschutz|privacy|cookie"
    r"|kontakt|contact|über uns|about( us)?|presse|press|news|blog|karriere|careers|jobs"
    r"|deutsch|english|de|en|menu|menü|search|suche|zurück|back|weiter|next)$",
    re.IGNORECASE,
)


def _segments(url: str) -> list[str]:
    return [s for s in urlsplit(url).path.split("/") if s]


def feed_from_url(url: str) -> str | None:
    """The job feed link a request or a job link belongs to, or None."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    seg = _segments(url)
    if host == "boards-api.greenhouse.io" and len(seg) >= 3 and seg[:2] == ["v1", "boards"]:
        return f"https://boards-api.greenhouse.io/v1/boards/{seg[2]}"
    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io") and seg and seg[0] != "embed":
        return f"https://{host}/{seg[0]}"
    if host == "api.lever.co" and len(seg) >= 3 and seg[:2] == ["v0", "postings"]:
        return f"https://jobs.lever.co/{seg[2]}"
    if host == "jobs.lever.co" and seg:
        return f"https://jobs.lever.co/{seg[0]}"
    if host == "api.smartrecruiters.com" and len(seg) >= 3 and seg[:2] == ["v1", "companies"]:
        return f"https://jobs.smartrecruiters.com/{seg[2]}"
    if host in ("jobs.smartrecruiters.com", "careers.smartrecruiters.com") and seg:
        return f"https://jobs.smartrecruiters.com/{seg[0]}"
    if host.endswith(".jobs.personio.de") or host.endswith(".jobs.personio.com"):
        return f"https://{host}"
    workday = re.fullmatch(r"([a-z0-9-]+)\.wd\d+\.myworkdayjobs\.com", host)
    if workday:
        if len(seg) >= 4 and seg[:2] == ["wday", "cxs"]:
            return f"https://{host}/{seg[3]}"
        sites = [s for s in seg if not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", s)]
        if sites and sites[0] not in ("wday", "job"):
            return f"https://{host}/{sites[0]}"
    if host == "jobs.ashbyhq.com" and seg and seg[0] != "api":
        return f"https://jobs.ashbyhq.com/{seg[0]}"
    return None


def find_feed(page: browser.RenderedPage) -> str | None:
    """The feed the page's own requests or most of its job links point to."""
    for request in page.requests:
        feed = feed_from_url(request)
        if feed:
            return feed
    counts = Counter(f for f in (feed_from_url(href) for _, href in page.links) if f)
    if counts:
        feed, n = counts.most_common(1)[0]
        if n >= 2:
            return feed
    return None


def candidate_links(page: browser.RenderedPage) -> list[tuple[str, str]]:
    """Links that could be postings: with text, not navigation, http(s), each once."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for text, href in page.links:
        label = re.sub(r"\s+", " ", text).strip()
        if not href.startswith(("http://", "https://")) or href in seen:
            continue
        if len(label) < 4 or len(label) > 200 or _NAV.match(label):
            continue
        seen.add(href)
        out.append((label, href))
    return out[:MAX_LINKS_FOR_CLAUDE]


def _pick_postings(company: str, url: str, links: list[tuple[str, str]]) -> CareersPage:
    listing = "\n".join(f"{i}. {text} | {href}" for i, (text, href) in enumerate(links, 1))
    allowed = {href for _, href in links}

    def only_listed_links(page: CareersPage) -> None:
        unknown = [p.url for p in page.postings if p.url not in allowed]
        if unknown:
            raise ValueError(f"these links are not in the list: {unknown[:3]}")

    prompt = load_prompt(
        "watchlist_links",
        company=company,
        careers_url=url,
        links=listing,
        max_postings=str(MAX_PAGE_POSTINGS),
    )
    return run_structured(
        "watchlist_links", prompt, CareersPage, allowed_tools=[], check=only_listed_links
    )


def read_rendered_careers_page(
    company: str,
    careers_url: str,
    *,
    render: Callable[[str], browser.RenderedPage] | None = None,
    pick: Callable[[str, str, list[tuple[str, str]]], CareersPage] = _pick_postings,
) -> PageRead:
    """Postings (or a feed link) from the page as the browser shows it.

    Raises browser.BrowserError when the page cannot be opened."""
    page = (render or browser.render)(careers_url)
    feed = find_feed(page)
    if feed:
        return PageRead([], "The page loads its jobs from a job feed.", feed)
    links = candidate_links(page)
    if not links:
        return PageRead([], "The page shows no links in the browser either.")
    picked = pick(company, careers_url, links)
    postings = [Posting(p.title.strip(), p.url, p.location) for p in picked.postings]
    return PageRead(postings, picked.note)
