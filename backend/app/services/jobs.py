"""Job creation helpers shared by the API, the n8n Gmail ingest and (later) Agent 2."""

import threading
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.models import IngestResult, Job, JobCreate, JobSource, JobStatus
from app.services.status import record_event, transition_job
from app.tools.alert_cards import normalise_company, normalise_title
from app.tools.fetch import FetchResult

# How many recent jobs are compared by title and company to find the same job again.
_SAME_JOB_WINDOW = 1000


class DuplicateJobError(Exception):
    def __init__(self, url: str, existing_id: int) -> None:
        self.url = url
        self.existing_id = existing_id
        super().__init__(f"A job for this URL already exists (id {existing_id}).")


def find_job_by_url(session: Session, url: str) -> Job | None:
    return session.exec(select(Job).where(Job.url == url)).first()


def create_job(session: Session, data: JobCreate) -> Job:
    """Insert a new job with status `new` and its first timeline event, then commit."""
    if data.url is not None:
        existing = find_job_by_url(session, data.url)
        if existing is not None and existing.id is not None:
            raise DuplicateJobError(data.url, existing.id)

    source = data.source or (JobSource.LINK if data.url else JobSource.TEXT)
    job = Job(url=data.url, jd_text=data.jd_text, source=source)
    session.add(job)
    session.flush()
    record_event(session, job, None, step="intake", message=f"Job added ({source}).")
    session.commit()
    session.refresh(job)
    return job


@dataclass(frozen=True)
class JobHints:
    """What the source already says about a job, kept until the extract step reads the
    posting itself. `skip_reason` adds the job as skipped (not a target role)."""

    role: str | None = None
    company: str | None = None
    location: str | None = None
    skip_reason: str | None = None
    listing: dict[str, Any] | None = field(default=None, hash=False, compare=False)

    @property
    def title_cut(self) -> bool:
        return bool(self.role and self.role.rstrip().endswith(("...", "…")))


def find_same_job(session: Session, hints: JobHints | None) -> Job | None:
    """A recent job with the same title and company (the same posting from another alert
    or source). Needs a full title and a company; cut-off titles never match."""
    if hints is None or not hints.role or not hints.company or hints.title_cut:
        return None
    title, company = normalise_title(hints.role), normalise_company(hints.company)
    if not title or not company:
        return None
    recent = session.exec(
        select(Job)
        .where(col(Job.company).is_not(None))
        .order_by(col(Job.id).desc())
        .limit(_SAME_JOB_WINDOW)
    ).all()
    for job in recent:
        if (
            job.role
            and job.company
            and normalise_company(job.company) == company
            and normalise_title(job.role) == title
        ):
            return job
    return None


def _label_untitled(session: Session, job: Job, hints: JobHints | None) -> None:
    """Fill in what a known job lacks from the source: its title (also a full title for one
    that was cut off), company, place and listing details. The extract step's values win."""
    if hints is None or job.jd_extract is not None:
        return
    cut = bool(job.role and job.role.endswith(("...", "…")))
    changed = False
    if hints.role and (job.role is None or (cut and not hints.title_cut)):
        job.role, changed = hints.role[:200], True
    if hints.company and job.company is None:
        job.company, changed = hints.company[:200], True
    if hints.location and job.location is None:
        job.location, changed = hints.location[:200], True
    if hints.listing and job.listing is None:
        job.listing, changed = hints.listing, True
    if changed:
        session.add(job)
        session.commit()


def _apply_hints(session: Session, job: Job, hints: JobHints | None) -> None:
    if hints is None:
        return
    job.role = hints.role[:200] if hints.role else job.role
    job.company = hints.company[:200] if hints.company else job.company
    job.location = hints.location[:200] if hints.location else job.location
    job.listing = hints.listing or job.listing
    session.add(job)
    session.commit()
    if hints.skip_reason:
        transition_job(session, job, JobStatus.SKIPPED, step="targets", message=hints.skip_reason)


# Ingest calls can arrive together (n8n may send several emails at once). Each one adds
# its jobs under this lock, so two emails with the same job never race on the unique URL.
_ingest_lock = threading.Lock()


def ingest_urls(
    session: Session,
    urls: list[str],
    source: JobSource,
    *,
    hints: dict[str, JobHints] | None = None,
) -> IngestResult:
    """Add each new link as a job. Duplicates and invalid links are listed as skipped.

    `hints` maps a URL to what the alert email or careers feed says about the job.
    """
    hints = hints or {}
    result = IngestResult(created=[], skipped=[])
    seen: set[str] = set()
    with _ingest_lock:
        for raw_url in urls:
            url = raw_url.strip()
            existing = None if url in seen else find_job_by_url(session, url)
            if existing is None and url not in seen:
                existing = find_same_job(session, hints.get(raw_url))
            if url in seen or existing is not None:
                if existing is not None:
                    _label_untitled(session, existing, hints.get(raw_url))
                result.skipped.append(raw_url)
                continue
            seen.add(url)
            try:
                job = create_job(session, JobCreate(url=url, source=source))
            except (ValidationError, DuplicateJobError):
                result.skipped.append(raw_url)
                continue
            except IntegrityError:  # added by another process in the meantime
                session.rollback()
                result.skipped.append(raw_url)
                continue
            _apply_hints(session, job, hints.get(raw_url))
            assert job.id is not None
            result.created.append(job.id)
    return result


def fill_from_page(job: Job, page: FetchResult) -> None:
    """Take title, company and place from the page when the job lacks them, or when the
    alert email cut the title short ("..."). The extract step refines them later."""
    if page.title and (not job.role or job.role.endswith(("...", "…"))):
        job.role = page.title[:200]
    if page.company and not job.company:
        job.company = page.company[:200]
    if page.location and not job.location:
        job.location = page.location[:200]
