"""Bundesagentur für Arbeit job search (Germany's largest list of open jobs).

The BA's Jobsuche app reads a public REST service with a fixed public client key
(documented by the open-source bundesAPI project). It is free and has no quota, but it is
not an official, supported API, so failures are reported and never retried in a loop.
The user approved this source. Requests are few: one search per query and place, and one
detail call per job when its text is read.
"""

import base64
import logging
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import httpx
from pydantic import BaseModel, Field

from app.tools.dates import JobDates, lenient_dates, parse_date

log = logging.getLogger("jobpilot.arbeitsagentur")

BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
SEARCH_PATH = "/pc/v6/jobs"
DETAIL_PATH = "/pc/v4/jobdetails/{ref}"
API_KEY = "jobboerse-jobsuche"  # the public client key of the BA's own Jobsuche app
JOB_URL = "https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}"
_HEADERS = {"X-API-Key": API_KEY, "User-Agent": "JobPilot/0.1 (personal job search)"}
_PAUSE_S = 1.0  # between search requests
_JOB_PATH = re.compile(r"^/jobsuche/jobdetail/([^/?#]+)$")


class ArbeitsagenturError(Exception):
    """The BA service could not be read."""


class SearchSettings(BaseModel):
    """The `arbeitsagentur` section of data/targets.yaml."""

    enabled: bool = True
    queries: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    radius_km: int = Field(default=50, ge=0, le=200)
    days: int = Field(default=7, ge=1, le=100)  # published within the last N days
    remote_germany: bool = True  # also search all of Germany for home-office jobs
    max_per_query: int = Field(default=50, ge=1, le=100)


@dataclass(frozen=True)
class BaJob:
    ref: str
    title: str
    company: str | None
    location: str | None
    details: list[str] = field(default_factory=list)  # job type, part time, home office
    dates: JobDates = field(default_factory=JobDates)

    @property
    def url(self) -> str:
        return job_url(self.ref)


@dataclass(frozen=True)
class BaDetail:
    title: str | None
    company: str | None
    location: str | None
    description: str
    details: list[str] = field(default_factory=list)
    dates: JobDates = field(default_factory=JobDates)


def job_url(ref: str) -> str:
    return JOB_URL.format(ref=quote(ref, safe="-_."))


def ref_from_url(url: str) -> str | None:
    """The reference number in an arbeitsagentur.de job link, or None."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host not in ("www.arbeitsagentur.de", "arbeitsagentur.de"):
        return None
    match = _JOB_PATH.match(parts.path)
    return unquote(match.group(1)) if match else None


_KINDS = {
    "PRAKTIKUM_TRAINEE": "Praktikum/Trainee",
    "AUSBILDUNG": "Ausbildung/Duales Studium",
    "ARBEIT": "Arbeit",
    "SELBSTAENDIGKEIT": "Selbständigkeit",
}


def _details(item: dict[str, Any]) -> list[str]:
    out: list[str] = []
    kind = _KINDS.get(str(item.get("stellenangebotsart") or ""))
    if kind:
        out.append(kind)
    part_time = any(
        item.get(k)
        for k in (
            "arbeitszeitTeilzeitVormittag",
            "arbeitszeitTeilzeitNachmittag",
            "arbeitszeitTeilzeitAbend",
            "arbeitszeitTeilzeitFlexibel",
        )
    )
    if part_time:
        out.append("Teilzeit")
    if item.get("arbeitszeitVollzeit"):
        out.append("Vollzeit")
    if item.get("istGeringfuegigeBeschaeftigung"):
        out.append("Minijob")
    if item.get("homeofficemoeglich"):
        out.append("Homeoffice möglich")
    return out


def _place(item: dict[str, Any]) -> str | None:
    places = item.get("stellenlokationen") or []
    if not places and item.get("arbeitsort"):
        places = [{"adresse": item["arbeitsort"]}]
    names = []
    for place in places:
        address = place.get("adresse") if isinstance(place, dict) else None
        if isinstance(address, dict) and address.get("ort"):
            names.append(str(address["ort"]))
    unique = list(dict.fromkeys(names))
    return ", ".join(unique[:3]) or None


def _dates(item: dict[str, Any]) -> JobDates:
    """Publication date and start date ("Eintrittsdatum"); the BA gives no deadline."""
    start = item.get("eintrittsdatum")
    start_date = parse_date(start)
    if start_date is not None:
        start = start_date.isoformat()
    return lenient_dates(
        item.get("aktuelleVeroeffentlichungsdatum") or item.get("veroeffentlichungsdatum"),
        None,
        start,
    )


def parse_search(data: dict[str, Any]) -> list[BaJob]:
    jobs = []
    for item in data.get("ergebnisliste") or data.get("stellenangebote") or []:
        ref = item.get("referenznummer") or item.get("refnr")
        title = item.get("stellenangebotsTitel") or item.get("titel")
        if not ref or not title:
            continue
        jobs.append(
            BaJob(
                ref=str(ref),
                title=str(title).strip(),
                company=(str(item.get("firma") or item.get("arbeitgeber") or "").strip() or None),
                location=_place(item),
                details=_details(item),
                dates=_dates(item),
            )
        )
    return jobs


def parse_detail(data: dict[str, Any]) -> BaDetail:
    description = str(data.get("stellenangebotsBeschreibung") or "").strip()
    return BaDetail(
        title=(str(data.get("stellenangebotsTitel") or "").strip() or None),
        company=(str(data.get("firma") or "").strip() or None),
        location=_place(data),
        description=description,
        details=_details(data),
        dates=_dates(data),
    )


def _client(timeout_s: float, transport: httpx.BaseTransport | None) -> httpx.Client:
    return httpx.Client(base_url=BASE, headers=_HEADERS, timeout=timeout_s, transport=transport)


def _get(client: httpx.Client, path: str, params: dict[str, Any] | None = None) -> Any:
    try:
        response = client.get(path, params=params)
    except httpx.HTTPError as exc:
        raise ArbeitsagenturError(f"BA job search not reachable: {type(exc).__name__}") from exc
    if response.status_code != 200:
        raise ArbeitsagenturError(f"BA job search answered {response.status_code}.")
    try:
        return response.json()
    except ValueError as exc:
        raise ArbeitsagenturError("BA job search sent no JSON.") from exc


def _searches(settings: SearchSettings) -> Iterable[dict[str, Any]]:
    base = {"veroeffentlichtseit": settings.days, "size": settings.max_per_query, "page": 1}
    for query in settings.queries:
        for place in settings.locations:
            yield {**base, "was": query, "wo": place, "umkreis": settings.radius_km}
        if settings.remote_germany:
            yield {**base, "was": query, "arbeitszeit": "ho"}


def search(
    settings: SearchSettings,
    *,
    timeout_s: float = 20.0,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[BaJob]:
    """Every job the configured searches find, each reference once, in search order.

    A failing search is logged and skipped; if every search fails, raises."""
    found: dict[str, BaJob] = {}
    failures = 0
    params_list = list(_searches(settings))
    with _client(timeout_s, transport) as client:
        for i, params in enumerate(params_list):
            if i:
                sleep(_PAUSE_S)
            try:
                data = _get(client, SEARCH_PATH, params)
            except ArbeitsagenturError as exc:
                failures += 1
                log.info("BA search %s failed: %s", params.get("was"), exc)
                continue
            for job in parse_search(data if isinstance(data, dict) else {}):
                found.setdefault(job.ref, job)
    if params_list and failures == len(params_list):
        raise ArbeitsagenturError("Every BA search failed; the service may be down.")
    return list(found.values())


def read_detail(
    ref: str, *, timeout_s: float = 20.0, transport: httpx.BaseTransport | None = None
) -> BaDetail:
    encoded = base64.b64encode(ref.encode("utf-8")).decode("ascii")
    with _client(timeout_s, transport) as client:
        data = _get(client, DETAIL_PATH.format(ref=encoded))
    if not isinstance(data, dict):
        raise ArbeitsagenturError("BA job details have an unexpected shape.")
    return parse_detail(data)


def detail_text(detail: BaDetail) -> str:
    header = [
        line
        for line in (
            detail.title,
            detail.company,
            f"Location: {detail.location}" if detail.location else None,
            ", ".join(detail.details) or None,
            *detail.dates.header_lines(),
        )
        if line
    ]
    return "\n".join([*header, "", detail.description]).strip()
