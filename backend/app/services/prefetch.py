"""Read new jobs' pages in the background, without Claude.

Right after jobs arrive (alert email, BA search, watchlist), their pages are read one at
a time with the cheap readers only: the BA service, schema.org data from a plain request
or from the headless browser. That gives the board full titles and companies, and gives
the filter the job text. Claude is never called here; a page that needs Claude is read
when the user starts the job.

One worker thread runs the queue, so only one browser is open at a time, with a pause
between pages. Jobs that changed status in the meantime are left alone.
"""

import logging
import queue
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from sqlmodel import Session

from app.config import get_settings
from app.models import Job, JobStatus
from app.models._common import utcnow
from app.services.jobs import fill_from_page
from app.services.status import record_event, transition_job
from app.tools.fetch import FetchResult, read_job_page
from app.watchlist.targets import Targets, load_targets

log = logging.getLogger("jobpilot.prefetch")


def _read_without_claude(url: str) -> FetchResult:
    return read_job_page(url, use_claude=False)


@dataclass(frozen=True)
class PrefetchDeps:
    session_factory: Callable[[], Session]
    read: Callable[[str], FetchResult] = _read_without_claude
    targets: Callable[[], Targets] = load_targets
    sleep: Callable[[float], None] = time.sleep
    delay_s: float = field(default_factory=lambda: get_settings().prefetch_delay_s)
    max_jobs: int = field(default_factory=lambda: get_settings().prefetch_max_per_run)
    # Runs after the pages were read, with the same job ids (the filter, in the app).
    after: Callable[[list[int]], object] | None = None


@dataclass
class PrefetchSummary:
    read: list[int] = field(default_factory=list)
    unread: list[int] = field(default_factory=list)
    skipped: list[int] = field(default_factory=list)  # full title is not a target role


def _wants_page(job: Job | None) -> bool:
    return job is not None and job.status == JobStatus.NEW and bool(job.url) and not job.jd_text


def _place_from_page(targets: Targets, job: Job, page: FetchResult) -> None:
    """A listing location without a place ("Remote", "2 Locations") gives way to the
    page's location, keeping the listing's words: "Munich, DE (Remote)"."""
    if not job.location or not page.location or not targets.location(job.location).unknown:
        return
    job.location = f"{page.location} ({job.location})"[:200]


def prefetch_one(deps: PrefetchDeps, session: Session, job: Job, summary: PrefetchSummary) -> None:
    assert job.id is not None and job.url is not None
    was_cut = bool(job.role and job.role.endswith(("...", "…")))
    try:
        result = deps.read(job.url)
    except Exception as exc:  # a reader bug must not stop the queue
        log.exception("Prefetch of job %s failed", job.id)
        result = FetchResult(ok=False, reason=f"{type(exc).__name__}")
    session.refresh(job)
    if not _wants_page(job):  # started, skipped or pasted meanwhile
        return
    listing = dict(job.listing or {})
    if not result.ok or result.jd_text is None:
        listing["page"] = {"read": False, "reason": (result.reason or "")[:300]}
        job.listing = listing
        session.add(job)
        session.commit()
        summary.unread.append(job.id)
        return
    job.jd_text = result.jd_text
    _place_from_page(deps.targets(), job, result)
    fill_from_page(job, result)
    listing["page"] = {"read": True, "method": result.method}
    if result.dates is not None and not result.dates.is_empty():
        listing["dates"] = result.dates.as_json()
    job.listing = listing
    job.updated_at = utcnow()
    session.add(job)
    record_event(
        session,
        job,
        job.status,
        step="prefetch",
        message=f"Read the job page ({len(result.jd_text)} characters, {result.method}).",
    )
    session.commit()
    summary.read.append(job.id)
    if was_cut and job.role and not job.role.endswith(("...", "…")):
        match = deps.targets().job(job.role, job.location)
        if not match.ok:
            transition_job(
                session,
                job,
                JobStatus.SKIPPED,
                step="targets",
                message=f"Not a target role: {match.reason}.",
            )
            summary.skipped.append(job.id)


def prefetch_jobs(deps: PrefetchDeps, job_ids: Iterable[int]) -> PrefetchSummary:
    """Read the pages of these jobs (those still new, with a link and no text)."""
    summary = PrefetchSummary()
    done = 0
    for job_id in job_ids:
        if done >= deps.max_jobs:
            break
        with deps.session_factory() as session:
            job = session.get(Job, job_id)
            if job is None or not _wants_page(job):
                continue
            if done:
                deps.sleep(deps.delay_s)
            prefetch_one(deps, session, job, summary)
            done += 1
    log.info(
        "Prefetch: %d read, %d not readable without Claude, %d skipped by full title",
        len(summary.read),
        len(summary.unread),
        len(summary.skipped),
    )
    return summary


# ---------- background worker ----------

_queue: "queue.Queue[tuple[PrefetchDeps, list[int]]]" = queue.Queue()
_worker: threading.Thread | None = None
_worker_lock = threading.Lock()


def _run_queue() -> None:
    while True:
        deps, job_ids = _queue.get()
        try:
            if get_settings().prefetch_enabled:
                prefetch_jobs(deps, job_ids)
            if deps.after is not None:
                deps.after(job_ids)
        except Exception:
            log.exception("Prefetch run failed")
        finally:
            _queue.task_done()


def enqueue(deps: PrefetchDeps, job_ids: list[int]) -> None:
    """Read these jobs' pages in the background, then run `deps.after` (the filter).
    With prefetch turned off, only `after` runs."""
    global _worker
    if not job_ids:
        return
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run_queue, name="prefetch", daemon=True)
            _worker.start()
    _queue.put((deps, list(job_ids)))
