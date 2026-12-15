"""Resolve StepStone and XING tracking links from job alert emails to the job address.

Approved for StepStone and XING, because their alert emails contain nothing
but opaque click links. The rules keep it to "reading where a link points":

- Only links on `click.stepstone.de` are requested: those whose text is a job title, or
  the "Ich bin interessiert" button of a single-job email (chosen by `alert_links`), at
  most 10 per email.
- Redirects are followed by hand, one hop at a time, and only on `click.stepstone.de`.
  A response body is never read: just the `Location` header.
- StepStone's click links redirect to its automatic sign-in page
  (`/v2/magiclink/exchange?magicLink=<token>&returnUrl=<path>`). That page is never
  opened: the job number is read from `returnUrl`, which is either the job page
  (`/stellenangebote--...--<id>-inline.html`, from job-title links) or the apply page
  (`/job/<id>/application/redirection`, from "Ich bin interessiert"). The apply page is
  never opened either; only its number is used.
- The result is always `https://www.stepstone.de/stellenangebote----<id>-inline.html`,
  so the same job from two emails is one link. Tokens never leave this function.
- XING: only `www.xing.com/m/<token>` links are requested, one hop. XING answers with a
  redirect to its sign-in page whose `dest_url` is the job page
  (`www.xing.com/jobs/<place>-<title>-<id>`); that address is read from the header and
  neither page is opened. XING notes that recruiters can see when a recommended job ad is
  visited; reading the redirect may count as such a visit.
- Any other destination or any error ends resolution with no result.
"""

import logging
import re
from collections.abc import Callable
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

from app.tools.alert_links import STEPSTONE_CLICK_HOST, TrackingLink

log = logging.getLogger("jobpilot.redirects")

MAX_HOPS = 4
_FOLLOW_HOSTS = frozenset({STEPSTONE_CLICK_HOST, "www.xing.com"})
_XING_JOB = re.compile(r"^/jobs/[^/]+-\d+$")
_USER_AGENT = "Mozilla/5.0 (compatible; JobPilot/0.1; personal job alert reader)"

Resolver = Callable[[list[TrackingLink]], dict[str, str]]


_JOB_ID = (
    re.compile(r"^/stellenangebote--.*--(\d{6,})-inline\.html$"),
    re.compile(r"^/job/(\d{6,})(?:/|$)"),
)
_RETURN_PARAMS = ("returnUrl", "returnurl", "redirectUrl")


def stepstone_job_url(job_id: str) -> str:
    return f"https://www.stepstone.de/stellenangebote----{job_id}-inline.html"


def _on_stepstone(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host == "stepstone.de" or host.endswith(".stepstone.de")


def stepstone_job_from_location(location: str) -> str | None:
    """The job address a StepStone redirect target stands for, without opening it."""
    if not _on_stepstone(location):
        return None
    parts = urlsplit(location)
    paths = [parts.path]
    for key in _RETURN_PARAMS:
        for value in parse_qs(parts.query).get(key, []):
            inner = urljoin(location, value)
            if _on_stepstone(inner):
                paths.append(urlsplit(inner).path)
    for path in paths:
        for pattern in _JOB_ID:
            match = pattern.match(path)
            if match:
                return stepstone_job_url(match.group(1))
    return None


def xing_job_from_location(location: str) -> str | None:
    """The XING job address a redirect points to, directly or as the sign-in `dest_url`."""
    parts = urlsplit(location)
    host = (parts.hostname or "").lower()
    candidates = [location] if host == "www.xing.com" else []
    if host == "login.xing.com":
        candidates += parse_qs(parts.query).get("dest_url", [])
    for candidate in candidates:
        inner = urlsplit(candidate)
        if (inner.hostname or "").lower() == "www.xing.com" and _XING_JOB.match(inner.path):
            return f"https://www.xing.com{inner.path}"
    return None


def _may_follow(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host == "www.xing.com":
        return parts.path.startswith("/m/")
    return host in _FOLLOW_HOSTS


def resolve_one(client: httpx.Client, url: str) -> str | None:
    """The canonical StepStone or XING job address behind `url`, or None."""
    current = url
    for _ in range(MAX_HOPS):
        if not _may_follow(current):
            return None
        try:
            with client.stream("GET", current, follow_redirects=False) as response:
                location = response.headers.get("location")
                is_redirect = response.is_redirect
        except httpx.HTTPError as exc:
            log.info("StepStone link not resolved: %s", type(exc).__name__)
            return None
        if not is_redirect or not location:
            return None
        current = urljoin(current, location)
        job = stepstone_job_from_location(current) or xing_job_from_location(current)
        if job is not None:
            return job
    return None


def resolve_alert_links(
    links: list[TrackingLink],
    *,
    timeout_s: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, str]:
    """Tracking URL -> canonical job URL for each link that resolved."""
    if not links:
        return {}
    resolved: dict[str, str] = {}
    with httpx.Client(
        timeout=timeout_s, transport=transport, headers={"User-Agent": _USER_AGENT}
    ) as client:
        for link in links:
            job = resolve_one(client, link.url)
            if job is not None:
                resolved[link.url] = job
    log.info("Alert links: %d of %d resolved", len(resolved), len(links))
    return resolved


# The old name, kept for callers and tests written before XING was added.
resolve_stepstone_links = resolve_alert_links
