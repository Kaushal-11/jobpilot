"""Read job postings from public applicant-tracking-system feeds (free, no Claude).

Each reader takes the company's careers link and returns its postings. These are the
companies' own public job feeds, the same data their careers pages show (CLAUDE.md:
"Uses public JSON feeds when the site runs on Greenhouse, Lever, Personio or
SmartRecruiters"). Ashby and Workday are read the same way.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

import httpx

from app.models import AtsKind

MAX_POSTINGS = 2000
_WORKDAY_QUERIES = ("AI", "Machine Learning", "Werkstudent", "Intern", "Junior", "Graduate")
_WORKDAY_PAGES = 3
_WORKDAY_DELAY_S = 2.0  # Workday answers 429 to quick bursts
_WORKDAY_BACKOFF_S = 20.0
_sleep = time.sleep  # replaced in tests
_WORKDAY_PAGE = 20
_SMARTRECRUITERS_PAGES = 10


@dataclass(frozen=True)
class Posting:
    title: str
    url: str
    location: str | None = None


class FeedError(Exception):
    """The feed could not be read; the message is shown on the watchlist page."""


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _segments(url: str) -> list[str]:
    return [s for s in urlsplit(url).path.split("/") if s]


def _first_segment(url: str, what: str) -> str:
    parts = _segments(url)
    if not parts:
        raise FeedError(f"The careers link has no {what} in its path.")
    return parts[0]


def _get_json(client: httpx.Client, url: str, **kwargs: object) -> object:
    try:
        response = client.get(url, **kwargs)  # type: ignore[arg-type]
    except httpx.HTTPError as exc:
        raise FeedError(f"Feed not reachable ({type(exc).__name__}).") from exc
    if response.status_code == 404:
        raise FeedError("Feed not found (404). Check the careers link.")
    if response.status_code >= 400:
        raise FeedError(f"Feed answered {response.status_code}.")
    try:
        return response.json()
    except ValueError as exc:
        raise FeedError("Feed did not return JSON.") from exc


def _dict(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def _list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _str(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _postings(items: list[Posting]) -> list[Posting]:
    seen: set[str] = set()
    unique = []
    for p in items:
        if p.url not in seen and p.title:
            seen.add(p.url)
            unique.append(p)
    return unique[:MAX_POSTINGS]


def _greenhouse_board(careers_url: str) -> str:
    """The board name from a board link, an embed link or an API link."""
    parts = _segments(careers_url)
    if _host(careers_url).startswith("boards-api.") and len(parts) >= 3 and parts[1] == "boards":
        return parts[2]
    if parts[:1] == ["embed"]:
        board = parse_qs(urlsplit(careers_url).query).get("for", [""])[0]
        if board:
            return board
    return _first_segment(careers_url, "board name")


def read_greenhouse(client: httpx.Client, careers_url: str) -> list[Posting]:
    token = _greenhouse_board(careers_url)
    api = (
        "boards-api.eu.greenhouse.io"
        if ".eu." in _host(careers_url)
        else "boards-api.greenhouse.io"
    )
    data = _dict(_get_json(client, f"https://{api}/v1/boards/{token}/jobs"))
    return _postings(
        [
            Posting(title, url, _str(_dict(job.get("location")).get("name")))
            for job in map(_dict, _list(data.get("jobs")))
            if (title := _str(job.get("title"))) and (url := _str(job.get("absolute_url")))
        ]
    )


def read_lever(client: httpx.Client, careers_url: str) -> list[Posting]:
    company = _first_segment(careers_url, "company name")
    api = "api.eu.lever.co" if ".eu." in _host(careers_url) else "api.lever.co"
    data = _get_json(client, f"https://{api}/v0/postings/{company}", params={"mode": "json"})
    return _postings(
        [
            Posting(title, url, _str(_dict(job.get("categories")).get("location")))
            for job in map(_dict, _list(data))
            if (title := _str(job.get("text"))) and (url := _str(job.get("hostedUrl")))
        ]
    )


def read_ashby(client: httpx.Client, careers_url: str) -> list[Posting]:
    board = _first_segment(careers_url, "board name")
    data = _dict(_get_json(client, f"https://api.ashbyhq.com/posting-api/job-board/{board}"))
    postings = []
    for job in map(_dict, _list(data.get("jobs"))):
        title, url = _str(job.get("title")), _str(job.get("jobUrl"))
        if title and url:
            location = _str(job.get("location"))
            if job.get("isRemote") is True:
                location = f"{location or ''} (remote)".strip()
            postings.append(Posting(title, url, location))
    return _postings(postings)


def read_personio(client: httpx.Client, careers_url: str) -> list[Posting]:
    host = _host(careers_url)
    if not re.fullmatch(r"[a-z0-9-]+\.jobs\.personio\.(de|com)", host):
        raise FeedError("A Personio careers link looks like https://<company>.jobs.personio.de.")
    try:
        response = client.get(f"https://{host}/xml", params={"language": "en"})
    except httpx.HTTPError as exc:
        raise FeedError(f"Feed not reachable ({type(exc).__name__}).") from exc
    if response.status_code >= 400:
        raise FeedError(f"Feed answered {response.status_code}.")
    if "<!DOCTYPE" in response.text[:2000].upper() or "<!ENTITY" in response.text.upper():
        raise FeedError("The Personio feed contains a DOCTYPE; not read for safety.")
    try:
        root = ElementTree.fromstring(response.text)
    except ElementTree.ParseError as exc:
        raise FeedError("The Personio feed is not valid XML.") from exc
    postings = []
    for position in root.iter("position"):
        job_id = (position.findtext("id") or "").strip()
        title = (position.findtext("name") or "").strip()
        if job_id and title:
            office = (position.findtext("office") or "").strip() or None
            postings.append(Posting(title, f"https://{host}/job/{job_id}", office))
    return _postings(postings)


def read_smartrecruiters(client: httpx.Client, careers_url: str) -> list[Posting]:
    company = _first_segment(careers_url, "company id")
    postings: list[Posting] = []
    offset = 0
    for _ in range(_SMARTRECRUITERS_PAGES):
        data = _dict(
            _get_json(
                client,
                f"https://api.smartrecruiters.com/v1/companies/{company}/postings",
                params={"limit": 100, "offset": offset, "country": "de"},
            )
        )
        content = [_dict(item) for item in _list(data.get("content"))]
        for job in content:
            title, job_id = _str(job.get("name")), _str(job.get("id"))
            if title and job_id:
                place = _dict(job.get("location"))
                location = ", ".join(
                    x for x in (_str(place.get("city")), _str(place.get("country"))) if x
                )
                if place.get("remote") is True:
                    location = f"{location} (remote)".strip()
                postings.append(
                    Posting(
                        title,
                        f"https://jobs.smartrecruiters.com/{company}/{job_id}",
                        location or None,
                    )
                )
        offset += len(content)
        total = data.get("totalFound")
        if not content or not isinstance(total, int) or offset >= total:
            break
    return _postings(postings)


def _workday_site(careers_url: str) -> tuple[str, str, str]:
    host = _host(careers_url)
    match = re.fullmatch(r"([a-z0-9-]+)\.wd\d+\.myworkdayjobs\.com", host)
    if match is None:
        raise FeedError(
            "A Workday careers link looks like https://<company>.wd3.myworkdayjobs.com/<site>."
        )
    parts = [p for p in _segments(careers_url) if not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", p)]
    if not parts:
        raise FeedError("The Workday careers link has no site name in its path.")
    return host, match.group(1), parts[0]


def read_workday(client: httpx.Client, careers_url: str) -> list[Posting]:
    """Workday sites hold thousands of jobs, so only searches for target words are read."""
    host, tenant, site = _workday_site(careers_url)
    api = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    postings: list[Posting] = []
    sent = 0

    def post(body: dict[str, object]) -> httpx.Response:
        nonlocal sent
        for attempt in range(2):
            if sent:
                _sleep(_WORKDAY_DELAY_S if attempt == 0 else _WORKDAY_BACKOFF_S)
            sent += 1
            try:
                response = client.post(api, json=body, headers={"Accept": "application/json"})
            except httpx.HTTPError as exc:
                raise FeedError(f"Feed not reachable ({type(exc).__name__}).") from exc
            if response.status_code != 429:
                return response
        return response

    for query in _WORKDAY_QUERIES:
        for page in range(_WORKDAY_PAGES):
            body: dict[str, object] = {
                "appliedFacets": {},
                "limit": _WORKDAY_PAGE,
                "offset": page * _WORKDAY_PAGE,
                "searchText": query,
            }
            response = post(body)
            if response.status_code == 429:
                if postings:  # keep what was read; the next run reads the rest
                    return _postings(postings)
                raise FeedError("Workday is limiting requests (429). The next run tries again.")
            if response.status_code >= 400:
                raise FeedError(f"Feed answered {response.status_code}.")
            try:
                data = _dict(response.json())
            except ValueError as exc:
                raise FeedError("Feed did not return JSON.") from exc
            jobs = [_dict(j) for j in _list(data.get("jobPostings"))]
            for job in jobs:
                title, path = _str(job.get("title")), _str(job.get("externalPath"))
                if title and path:
                    postings.append(
                        Posting(
                            title, f"https://{host}/{site}{path}", _str(job.get("locationsText"))
                        )
                    )
            if len(jobs) < _WORKDAY_PAGE:
                break
    return _postings(postings)


Reader = Callable[[httpx.Client, str], list[Posting]]

READERS: dict[AtsKind, Reader] = {
    AtsKind.GREENHOUSE: read_greenhouse,
    AtsKind.LEVER: read_lever,
    AtsKind.ASHBY: read_ashby,
    AtsKind.PERSONIO: read_personio,
    AtsKind.SMARTRECRUITERS: read_smartrecruiters,
    AtsKind.WORKDAY: read_workday,
}


def detect_ats(url: str) -> AtsKind:
    """The feed type a careers link belongs to; `html` when none is known."""
    host = _host(url)
    for domain, kind in (
        ("greenhouse.io", AtsKind.GREENHOUSE),
        ("lever.co", AtsKind.LEVER),
        ("ashbyhq.com", AtsKind.ASHBY),
        ("personio.de", AtsKind.PERSONIO),
        ("personio.com", AtsKind.PERSONIO),
        ("smartrecruiters.com", AtsKind.SMARTRECRUITERS),
        ("myworkdayjobs.com", AtsKind.WORKDAY),
    ):
        if host == domain or host.endswith("." + domain):
            return kind
    return AtsKind.HTML
