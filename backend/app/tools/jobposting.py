"""Read the schema.org `JobPosting` data that most job pages embed for search engines.

StepStone, LinkedIn's public job view, the Bundesagentur für Arbeit, Greenhouse, Lever,
Ashby, Personio, SmartRecruiters and Workday pages all carry a
`<script type="application/ld+json">` block with the title, employer, place and the full
description. Reading it needs no Claude call and gives the exact text the employer wrote.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.tools.dates import JobDates, lenient_dates
from app.tools.html_text import html_to_text

_LD_JSON = re.compile(
    r"<script[^>]*type\s*=\s*[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True)
class PostingData:
    title: str | None
    company: str | None
    location: str | None
    description: str  # plain text
    employment_type: str | None = None
    dates: JobDates = field(default_factory=JobDates)


def _is_posting(node: Any) -> bool:
    kind = node.get("@type") if isinstance(node, dict) else None
    kinds = kind if isinstance(kind, list) else [kind]
    return "JobPosting" in kinds


def _nodes(data: Any) -> list[Any]:
    """Every object in a JSON-LD block, also those inside lists and `@graph`."""
    if isinstance(data, list):
        return [n for item in data for n in _nodes(item)]
    if isinstance(data, dict):
        graph = data.get("@graph")
        return [data, *(_nodes(graph) if graph else [])]
    return []


def _text(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = html_to_text(value).strip()
        return cleaned or None
    return None


def _company(node: dict[str, Any]) -> str | None:
    org = node.get("hiringOrganization")
    if isinstance(org, list):
        org = org[0] if org else None
    if isinstance(org, dict):
        return _text(org.get("name"))
    return _text(org)


def _place(location: Any) -> str | None:
    if isinstance(location, list):
        places = [p for p in (_place(item) for item in location) if p]
        unique = list(dict.fromkeys(places))
        return ", ".join(unique[:3]) or None
    if not isinstance(location, dict):
        return _text(location)
    address = location.get("address", location)
    if isinstance(address, str):
        return _text(address)
    if not isinstance(address, dict):
        return None
    city = _text(address.get("addressLocality"))
    country = address.get("addressCountry")
    if isinstance(country, dict):
        country = country.get("name")
    return city or _text(country)


def _employment(value: Any) -> str | None:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value if v) or None
    return str(value) if value else None


def find_job_posting(page_html: str) -> PostingData | None:
    """The first JobPosting with a description in the page, or None."""
    for match in _LD_JSON.finditer(page_html):
        raw = match.group(1).strip()
        try:
            data = json.loads(raw, strict=False)
        except ValueError:
            continue
        for node in _nodes(data):
            if not _is_posting(node):
                continue
            description = html_to_text(str(node.get("description") or ""))
            if not description:
                continue
            return PostingData(
                title=_text(node.get("title")),
                company=_company(node),
                location=_place(node.get("jobLocation")),
                description=description,
                employment_type=_employment(node.get("employmentType")),
                dates=lenient_dates(
                    node.get("datePosted"), node.get("validThrough"), node.get("jobStartDate")
                ),
            )
    return None


def posting_text(posting: PostingData) -> str:
    """The JD text JobPilot stores: a short header, then the employer's description."""
    header = [
        line
        for line in (
            posting.title,
            posting.company,
            f"Location: {posting.location}" if posting.location else None,
            f"Employment type: {posting.employment_type}" if posting.employment_type else None,
            *posting.dates.header_lines(),
        )
        if line
    ]
    return "\n".join([*header, "", posting.description]).strip()
