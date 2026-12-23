"""Run the Bundesagentur für Arbeit searches from data/targets.yaml and add the matches.

Only jobs whose title and place pass the target rules are added (as `new`, source
`arbeitsagentur`); the rest are counted and dropped, like watchlist postings. Runs with
the daily watchlist check and from the Watchlist page.
"""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from sqlmodel import Session

from app.models import JobSource
from app.models._common import utcnow
from app.services.jobs import JobHints, ingest_urls
from app.sources import arbeitsagentur as ba
from app.watchlist.targets import Targets, load_targets

log = logging.getLogger("jobpilot.ba_search")


@dataclass(frozen=True)
class BaSearchDeps:
    session_factory: Callable[[], Session]
    search: Callable[[ba.SearchSettings], list[ba.BaJob]] = ba.search
    targets: Callable[[], Targets] = load_targets


@dataclass
class BaSearchSummary:
    ran_at: datetime
    enabled: bool = True
    found: int = 0
    matched: int = 0
    created: list[int] = field(default_factory=list)
    error: str | None = None


_last: BaSearchSummary | None = None
_running = threading.Lock()


def last_summary() -> BaSearchSummary | None:
    return _last


def is_running() -> bool:
    return _running.locked()


def _hints(job: ba.BaJob) -> JobHints:
    return JobHints(
        role=job.title,
        company=job.company,
        location=job.location,
        listing={
            "provider": "arbeitsagentur",
            "details": job.details,
            "title_cut": False,
            **({"dates": job.dates.as_json()} if not job.dates.is_empty() else {}),
        },
    )


def run_search(deps: BaSearchDeps) -> BaSearchSummary:
    """Search, add the matching jobs and remember the summary. Never raises for BA errors."""
    global _last
    summary = BaSearchSummary(ran_at=utcnow())
    with _running:
        targets = deps.targets()
        settings = targets.rules.arbeitsagentur
        if not settings.enabled or not settings.queries:
            summary.enabled = False
        else:
            try:
                found = deps.search(settings)
            except ba.ArbeitsagenturError as exc:
                summary.error = str(exc)
            else:
                summary.found = len(found)
                hints = {j.url: _hints(j) for j in found if targets.job(j.title, j.location).ok}
                summary.matched = len(hints)
                with deps.session_factory() as session:
                    added = ingest_urls(session, list(hints), JobSource.ARBEITSAGENTUR, hints=hints)
                summary.created = added.created
        _last = summary
    log.info(
        "BA search: %d found, %d match the targets, %d new%s",
        summary.found,
        summary.matched,
        len(summary.created),
        f" (error: {summary.error})" if summary.error else "",
    )
    return summary
