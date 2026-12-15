"""Read the job blocks in the plain-text part of StepStone, XING and Indeed alert emails.

Each alert lists its jobs as small blocks with the title, the link, the employer, the
place and a few details ("Teilzeit", "For students", a salary). Reading those blocks gives
JobPilot the company and place before any page is opened, and the job type the filter
needs. Links are returned as they are; `app.tools.redirects` turns StepStone and XING
click links into job addresses. Indeed links cannot be resolved (Indeed refuses automated
requests), so an Indeed job keeps its email link and is matched by title and company.

Layouts (as seen in real alert emails, December 2026):

StepStone            XING                              Indeed
---------            ----                              ------
Title                [Be an early applicant]           Title
https://click...     Title                             Company - Place
Company              => https://www.xing.com/m/...     [salary, badges]
Place                                                  [snippet]
[details, salary]    Company
                     Place                             https://de.indeed.com/...
                     [details]
"""

import html
import re
from dataclasses import dataclass, field
from enum import StrEnum
from urllib.parse import urlsplit

MAX_CARDS_PER_EMAIL = 40
_URL_LINE = re.compile(r"^(?:=>\s*)?(https?://\S+)$")
_NOT_A_TITLE = re.compile(
    r"interessiert|melden|einstellungen|abbestellen|abmelden|nutzungsbedingungen|datenschutz"
    r"|impressum|kontakt|alle jobs|show all|view message|unsubscribe|privacy|looking|open to"
    r"|^xing$|youtube|tiktok|instagram|facebook|twitter|^blog$",
    re.IGNORECASE,
)
_TRUNCATED = re.compile(r"(\.\.\.|…)$")
_XING_NOISE = re.compile(r"Preferred (discipline|industry)", re.IGNORECASE)
_XING_BADGES = frozenset({"be an early applicant", "apply with profile", "top match"})
_INDEED_BADGES = frozenset({"responsive employer", "easily apply", "urgently hiring", "new"})
_STEPSTONE_FIT = re.compile(r"^passt\b", re.IGNORECASE)


class Provider(StrEnum):
    STEPSTONE = "stepstone"
    XING = "xing"
    INDEED = "indeed"


@dataclass(frozen=True)
class AlertCard:
    provider: Provider
    title: str
    link: str
    company: str | None = None
    location: str | None = None
    details: list[str] = field(default_factory=list)  # job type, home office, salary
    snippet: str | None = None

    @property
    def title_truncated(self) -> bool:
        return bool(_TRUNCATED.search(self.title))


def _clean(line: str) -> str:
    text = html.unescape(html.unescape(line))
    return re.sub(r"[\s͏­​]+", " ", text).strip()


def _provider(url: str) -> Provider | None:
    host = (urlsplit(url).hostname or "").lower()
    path = urlsplit(url).path
    if host == "click.stepstone.de":
        return Provider.STEPSTONE
    if host == "www.xing.com" and path.startswith("/m/"):
        return Provider.XING
    if "indeed." in host and ("/clk" in path or "/viewjob" in path or "/rc/" in path):
        return Provider.INDEED
    return None


def _is_title(text: str) -> bool:
    return 4 <= len(text) <= 300 and not _NOT_A_TITLE.search(text) and not text.endswith(":")


def _block_after(lines: list[str], start: int) -> list[str]:
    """Non-empty lines from `start` up to the next empty or separator line."""
    out: list[str] = []
    for line in lines[start:]:
        if not line or re.fullmatch(r"[-=~_]{3,}", line):
            break
        out.append(line)
    return out


def _previous_line(lines: list[str], index: int) -> str | None:
    for line in reversed(lines[:index]):
        if line:
            return line
    return None


def _stepstone(lines: list[str], i: int, url: str) -> AlertCard | None:
    title = _previous_line(lines, i)
    after = _block_after(lines, i + 1)
    if not title or not _is_title(title) or len(after) < 2:
        return None
    details = [d for d in after[2:] if not _STEPSTONE_FIT.match(d)]
    return AlertCard(Provider.STEPSTONE, title, url, after[0], after[1], details)


def _xing(lines: list[str], i: int, url: str) -> AlertCard | None:
    title = _previous_line(lines, i)
    if not title or not _is_title(title) or title.casefold() in _XING_BADGES:
        return None
    j = i + 1
    while j < len(lines) and not lines[j]:
        j += 1
    head = _block_after(lines, j)
    if len(head) < 2:
        return None
    k = j + len(head)
    while k < len(lines) and not lines[k]:
        k += 1
    details = []
    for line in _block_after(lines, k):
        cleaned = _XING_NOISE.sub(" ", line).strip()
        if cleaned:
            details.append(cleaned)
    return AlertCard(Provider.XING, title, url, head[0], head[1], details)


def _indeed(lines: list[str], i: int, url: str) -> AlertCard | None:
    j = i - 1
    while j >= 0 and not lines[j]:
        j -= 1
    end = j + 1
    while j >= 0 and lines[j] and not _URL_LINE.match(lines[j]):
        j -= 1
    para = lines[j + 1 : end]
    if len(para) < 2 or not _is_title(para[0]) or " - " not in para[1]:
        return None
    company, _, place = para[1].rpartition(" - ")
    rest = para[2:]
    snippet = rest[-1] if rest and len(rest[-1]) > 60 else None
    details = [
        line
        for line in rest
        if line is not snippet and line.casefold() not in _INDEED_BADGES and len(line) <= 60
    ]
    return AlertCard(
        Provider.INDEED, para[0], url, company.strip(), place.strip(), details, snippet
    )


_PARSERS = {Provider.STEPSTONE: _stepstone, Provider.XING: _xing, Provider.INDEED: _indeed}


def parse_alert_cards(text: str | None) -> list[AlertCard]:
    """Job blocks in an alert email's plain text, each link once, in email order."""
    if not text:
        return []
    lines = [_clean(line) for line in text.splitlines()]
    cards: list[AlertCard] = []
    seen: set[str] = set()
    for i, line in enumerate(lines):
        match = _URL_LINE.match(line)
        if match is None:
            continue
        url = match.group(1)
        provider = _provider(url)
        if provider is None or url in seen:
            continue
        card = _PARSERS[provider](lines, i, url)
        if card is not None:
            seen.add(url)
            cards.append(card)
    return cards[:MAX_CARDS_PER_EMAIL]


def normalise_title(title: str) -> str:
    """Title without gender tags, punctuation and case, to find the same job twice."""
    text = re.sub(
        r"\((?:[mwfdx]\s*[/|,]\s*)+[mwfdx]\)|\(all genders?\)|\(d/m/w\)",
        " ",
        title,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"[*:/|]in\b", "", text)  # Werkstudent*in, Werkstudent:in
    words = re.sub(r"[^\w]+", " ", text.casefold()).split()
    return " ".join(w for w in words if w not in ("und", "and"))  # "&" is dropped as well


def normalise_company(company: str) -> str:
    text = re.sub(
        r"\b(gmbh|ag|se|kg|co|inc|ltd|eg|mbh|group|deutschland)\b", " ", company.casefold()
    )
    return re.sub(r"[^\w]+", " ", text).strip()
