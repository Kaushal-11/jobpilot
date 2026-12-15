"""Pull job links out of job alert emails (LinkedIn, Indeed, StepStone, XING, Glassdoor
and common applicant-tracking systems).

Hard rule 3: this only reads emails that are already in the user's Gmail; it never
searches a job board. Tracking links are unwrapped when the real link is written inside
them (a `url=` style query parameter). StepStone alerts only contain opaque click links,
so the ones whose text is a job title are returned as `tracking` for
`app.tools.redirects` to resolve (approved for StepStone only). An email
about a single job has no title link, so its "Ich bin interessiert" button is used
instead: the resolver reads only the job number from where it points and never opens
the apply page. Other buttons ("Diesen Job melden", settings, unsubscribe) are ignored.

Every link is reduced to one canonical form, so the same job from two alert emails is
found as a duplicate by the normal URL check.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlsplit

MAX_LINKS_PER_EMAIL = 50
MAX_TRACKING_PER_EMAIL = 10
STEPSTONE_CLICK_HOST = "click.stepstone.de"
# Link texts in StepStone emails that are buttons or footer links, never job titles.
_NOT_A_TITLE = re.compile(
    r"interessiert|melden|einstellungen|abbestellen|abmelden|nutzungsbedingungen"
    r"|datenschutz|impressum|kontakt|bewerben|alle jobs|^mehr$|^hier$|^ansehen$",
    re.IGNORECASE,
)
_MIN_TITLE_CHARS = 6
# StepStone writes it with non-breaking spaces, so any whitespace counts.
_INTEREST_BUTTON = re.compile(r"ich\s+bin\s+interessiert", re.IGNORECASE)
_MAX_UNWRAP = 3
# Query parameters that tracking links use to carry the real destination.
_REDIRECT_PARAMS = ("url", "u", "dest", "destination", "redirect", "redirect_url", "target")
_TEXT_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.IGNORECASE)


@dataclass(frozen=True)
class TrackingLink:
    """An opaque tracking link whose text is a job title, to be resolved."""

    url: str
    title: str
    is_title: bool = True  # False for an "Ich bin interessiert" button


@dataclass(frozen=True)
class ExtractedLinks:
    urls: list[str]
    ignored: int  # links that are not job postings (unsubscribe, settings, images, ...)
    tracking: list[TrackingLink]
    # Link text of direct job links, when it looks like a job title.
    titles: dict[str, str] = field(default_factory=dict)


@dataclass
class _Anchor:
    href: str
    text: str = ""


class _AnchorCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: list[_Anchor] = []
        self._open: _Anchor | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        href = next((v for k, v in attrs if k.lower() == "href" and v), None)
        self._open = _Anchor(href.strip()) if href else None
        if self._open is not None:
            self.anchors.append(self._open)

    def handle_data(self, data: str) -> None:
        if self._open is not None:
            self._open.text += data

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a":
            self._open = None


def _anchors(html: str) -> list[_Anchor]:
    collector = _AnchorCollector()
    collector.feed(html)
    collector.close()
    return collector.anchors


def _title(text: str) -> str | None:
    """The anchor text when it looks like a job title, else None."""
    title = re.sub(r"\s+", " ", text).strip()
    if len(title) < _MIN_TITLE_CHARS or _NOT_A_TITLE.search(title):
        return None
    return title


def unwrap(url: str) -> str:
    """Follow `?url=https://...` style redirects written inside the link itself."""
    for _ in range(_MAX_UNWRAP):
        query = parse_qs(urlsplit(url).query)
        inner = next(
            (
                value
                for key in _REDIRECT_PARAMS
                for value in query.get(key, [])
                if unquote(value).lower().startswith(("http://", "https://"))
            ),
            None,
        )
        if inner is None:
            return url
        url = unquote(inner)
    return url


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _on(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def _strip(url: str) -> str:
    """Scheme, host and path only: drops tracking queries and fragments."""
    parts = urlsplit(url)
    return f"https://{(parts.hostname or '').lower()}{parts.path}"


def _linkedin(url: str) -> str | None:
    match = re.search(r"/jobs/view/(?:[^/?#]*-)?(\d{6,})", urlsplit(url).path)
    if match:
        return f"https://www.linkedin.com/jobs/view/{match.group(1)}/"
    job_id = parse_qs(urlsplit(url).query).get("currentJobId", [""])[0]
    return f"https://www.linkedin.com/jobs/view/{job_id}/" if job_id.isdigit() else None


def _indeed(url: str) -> str | None:
    parts = urlsplit(url)
    job_key = parse_qs(parts.query).get("jk", [""])[0]
    if re.fullmatch(r"[0-9a-f]{16}", job_key):
        return f"https://{(parts.hostname or '').lower()}/viewjob?jk={job_key}"
    return None


def _glassdoor(url: str) -> str | None:
    parts = urlsplit(url)
    listing = parse_qs(parts.query).get("jobListingId", [""])[0]
    if listing.isdigit():
        return f"https://{(parts.hostname or '').lower()}/job-listing/?jl={listing}"
    if "/job-listing/" in parts.path:
        return _strip(url)
    return None


def _stepstone(url: str) -> str | None:
    """One form per StepStone job: the number decides, the title slug does not."""
    parts = urlsplit(url)
    match = re.search(r"^/stellenangebote--.*--(\d{6,})-inline\.html$", parts.path)
    if match is None:
        return None
    host = (parts.hostname or "").lower()
    return f"https://{host}/stellenangebote----{match.group(1)}-inline.html"


def _path_match(pattern: str) -> Callable[[str], str | None]:
    regex = re.compile(pattern, re.IGNORECASE)

    def match(url: str) -> str | None:
        return _strip(url) if regex.search(urlsplit(url).path) else None

    return match


# (domain, canonicaliser). The first domain that matches the host decides.
_RULES: tuple[tuple[str, Callable[[str], str | None]], ...] = (
    ("linkedin.com", _linkedin),
    ("glassdoor.com", _glassdoor),
    ("glassdoor.de", _glassdoor),
    ("stepstone.de", _stepstone),
    ("stepstone.at", _stepstone),
    ("xing.com", _path_match(r"^/jobs/[^/]+-\d+$")),
    ("greenhouse.io", _path_match(r"/jobs/\d+")),
    ("lever.co", _path_match(r"^/[^/]+/[0-9a-f-]{36}")),
    ("ashbyhq.com", _path_match(r"^/[^/]+/[0-9a-f-]{36}")),
    ("personio.de", _path_match(r"^/job/\d+")),
    ("personio.com", _path_match(r"^/job/\d+")),
    ("smartrecruiters.com", _path_match(r"^/[^/]+/\d+")),
    ("myworkdayjobs.com", _path_match(r"/job/")),
)


def canonical_job_url(raw: str) -> str | None:
    """The canonical job link for `raw`, or None when it is not a job posting."""
    url = unwrap(raw.strip())
    if not url.lower().startswith(("http://", "https://")):
        return None
    host = _host(url)
    if "indeed." in host:
        return _indeed(url)
    for domain, rule in _RULES:
        if _on(host, domain):
            return rule(url)
    return None


def _candidates(html: str | None, text: str | None) -> Iterable[_Anchor]:
    if html:
        yield from _anchors(html)
    if text:
        yield from (_Anchor(url) for url in _TEXT_URL.findall(text))


def extract_job_links(html: str | None, text: str | None) -> ExtractedLinks:
    """Job links from one email, canonical, de-duplicated, in the order they appear."""
    urls: list[str] = []
    ignored: set[str] = set()
    tracking: dict[str, TrackingLink] = {}  # by title: one link per job
    interest: list[TrackingLink] = []
    titles: dict[str, str] = {}
    for anchor in _candidates(html, text):
        url = canonical_job_url(anchor.href)
        if url is not None:
            if url not in urls:
                urls.append(url)
            link_title = _title(anchor.text)
            if link_title:
                titles.setdefault(url, link_title)
            continue
        on_click_host = _host(anchor.href) == STEPSTONE_CLICK_HOST
        title = _title(anchor.text)
        if on_click_host and title is not None:
            tracking.setdefault(title, TrackingLink(anchor.href, title))
        elif on_click_host and _INTEREST_BUTTON.search(anchor.text):
            interest.append(TrackingLink(anchor.href, "Ich bin interessiert", is_title=False))
        else:
            ignored.add(anchor.href)
    # A single-job email has no title link: its interest button points at the job.
    chosen = list(tracking.values()) or interest[:1]
    return ExtractedLinks(
        urls=urls[:MAX_LINKS_PER_EMAIL],
        ignored=len(ignored),
        tracking=chosen[:MAX_TRACKING_PER_EMAIL],
        titles=titles,
    )
