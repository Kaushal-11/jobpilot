import logging
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Response, status
from sqlmodel import col, select

from app.agent import runner
from app.api.deps import JobDep, N8nAuth, PrefetchDep, ResolverDep, SessionDep, TargetsDep
from app.models import (
    Answer,
    ContinueRequest,
    EmailIngest,
    EmailIngestResult,
    IngestRequest,
    IngestResult,
    JdPaste,
    Job,
    JobCreate,
    JobEvent,
    JobEventRead,
    JobRead,
    JobSource,
    JobStatus,
    JobUpdate,
    RerunRequest,
    RunStarted,
    TransitionRequest,
)
from app.models._common import utcnow
from app.services.jobs import DuplicateJobError, JobHints, create_job, ingest_urls
from app.services.status import InvalidTransitionError, transition_job
from app.tools.alert_cards import AlertCard, Provider, parse_alert_cards
from app.tools.alert_links import TrackingLink, extract_job_links
from app.watchlist.targets import Targets

log = logging.getLogger("jobpilot.api.jobs")
router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.post("", status_code=status.HTTP_201_CREATED)
def add_job(data: JobCreate, session: SessionDep, prefetch: PrefetchDep) -> JobRead:
    """Add one job from a link or pasted text. A link's page is read in the background
    (no Claude), so the board shows its title and company before the job is started."""
    try:
        job = create_job(session, data)
    except DuplicateJobError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if job.url and job.id is not None:
        prefetch([job.id])
    return JobRead.model_validate(job)


@router.post("/ingest", dependencies=[N8nAuth])
def ingest_jobs(data: IngestRequest, session: SessionDep, prefetch: PrefetchDep) -> IngestResult:
    """Bulk add job links. Duplicates and invalid URLs are skipped and listed in the result."""
    result = ingest_urls(session, data.urls, data.source)
    prefetch(result.created)
    return result


_NO_HINT = JobHints()


def _skip_reason(targets: Targets, title: str, location: str | None) -> str | None:
    """Why a job from an alert is added as skipped, or None to keep it."""
    match = targets.job(title, location)
    return None if match.ok else f"Not a target role: {match.reason}."


def _alert_hints(titles: dict[str, str], targets: Targets) -> dict[str, JobHints]:
    """Alert titles become roles; titles that are not target roles add the job skipped.
    A job whose title is unknown is kept: the agent reads it when the user starts it."""
    return {
        url: JobHints(role=title, skip_reason=_skip_reason(targets, title, None))
        for url, title in titles.items()
    }


def _card_hints(card: AlertCard, targets: Targets) -> JobHints:
    listing = {
        "provider": card.provider.value,
        "details": card.details[:8],
        "snippet": card.snippet,
        "title_cut": card.title_truncated,
    }
    return JobHints(
        role=card.title,
        company=card.company,
        location=card.location,
        skip_reason=_skip_reason(targets, card.title, card.location),
        listing=listing,
    )


@router.post("/ingest-email", dependencies=[N8nAuth])
def ingest_email(
    data: EmailIngest,
    session: SessionDep,
    resolve: ResolverDep,
    targets: TargetsDep,
    prefetch: PrefetchDep,
) -> EmailIngestResult:
    """Add the jobs in one Gmail job alert email (n8n calls this every 3 hours).

    StepStone, XING and Indeed alerts are read as job blocks (title, company, place, job
    type) from the email's plain text; their StepStone and XING click links are resolved
    to job addresses (Location header only). Other alerts (LinkedIn, ATS emails) give
    their direct job links. Reading the same email again is harmless: known jobs are
    skipped, also when the same job arrives from another alert. New jobs' pages are then
    read in the background, without Claude.
    """
    cards = parse_alert_cards(data.text)
    links = extract_job_links(data.html, data.text)
    clicks = [TrackingLink(c.link, c.title) for c in cards if c.provider is not Provider.INDEED]
    to_resolve = clicks if cards else links.tracking
    resolved = resolve(to_resolve)

    urls: list[str] = []
    hints: dict[str, JobHints] = {}
    for card in cards:
        job_url = card.link if card.provider is Provider.INDEED else resolved.get(card.link)
        if job_url is None or job_url in hints:
            continue
        urls.append(job_url)
        hints[job_url] = _card_hints(card, targets)
    if not cards:
        for link in links.tracking:
            job_url = resolved.get(link.url)
            if job_url is not None and job_url not in urls:
                urls.append(job_url)
                if link.is_title:
                    links.titles.setdefault(job_url, link.title)
    for url in links.urls:
        if url not in urls:
            urls.append(url)
    for url, hint in _alert_hints(links.titles, targets).items():
        hints.setdefault(url, hint)

    result = ingest_urls(session, urls, JobSource.GMAIL, hints=hints)
    not_target = sum(
        1 for u in urls if u not in result.skipped and hints.get(u, _NO_HINT).skip_reason
    )
    prefetch(result.created)  # skipped jobs are left alone by the prefetch
    log.info(
        "Alert email %s: %d jobs (%d cards, %d of %d click links resolved), %d new",
        data.message_id,
        len(urls),
        len(cards),
        len(resolved),
        len(to_resolve),
        len(result.created),
    )
    return EmailIngestResult(
        message_id=data.message_id,
        found=urls,
        ignored_links=links.ignored,
        resolved_links=len(resolved),
        unresolved_links=len(to_resolve) - len(resolved),
        not_target=not_target,
        created=result.created,
        skipped=result.skipped,
    )


@router.get("")
def list_jobs(
    session: SessionDep,
    status_filter: Annotated[list[JobStatus] | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[JobRead]:
    query = select(Job)
    if status_filter:
        query = query.where(col(Job.status).in_(status_filter))
    query = query.order_by(col(Job.created_at).desc(), col(Job.id).desc())
    jobs = session.exec(query.offset(offset).limit(limit)).all()
    return [JobRead.model_validate(j) for j in jobs]


@router.get("/{job_id}")
def get_job(job: JobDep) -> JobRead:
    return JobRead.model_validate(job)


@router.patch("/{job_id}")
def update_job(job: JobDep, data: JobUpdate, session: SessionDep) -> JobRead:
    job.sqlmodel_update(data.model_dump(exclude_unset=True))
    job.updated_at = utcnow()
    session.add(job)
    session.commit()
    session.refresh(job)
    return JobRead.model_validate(job)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(job: JobDep, session: SessionDep) -> Response:
    session.delete(job)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{job_id}/transition")
def change_status(job: JobDep, data: TransitionRequest, session: SessionDep) -> JobEventRead:
    try:
        event = transition_job(session, job, data.to_status, step=data.step, message=data.message)
    except InvalidTransitionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return JobEventRead.model_validate(event)


@router.get("/{job_id}/events")
def list_events(job: JobDep, session: SessionDep) -> list[JobEventRead]:
    events = session.exec(
        select(JobEvent)
        .where(JobEvent.job_id == job.id)
        .order_by(col(JobEvent.created_at), col(JobEvent.id))
    ).all()
    return [JobEventRead.model_validate(e) for e in events]


# ---------- Agent 1 runs ----------

# Statuses from which "run" starts or resumes Agent 1. `fetching` and `analyzing` cover a
# run that paused at the usage limit. Phase 4+ extends this as more steps exist.
RUNNABLE: frozenset[JobStatus] = frozenset(
    {
        JobStatus.NEW,
        JobStatus.FETCHING,
        JobStatus.ANALYZING,
        JobStatus.TAILORING,
        JobStatus.CONTACTS,
        JobStatus.ERROR,
    }
)


def _claim_or_409(job_id: int) -> None:
    if not runner.try_claim(job_id):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Job {job_id} is already running.")


@router.post("/{job_id}/run", status_code=status.HTTP_202_ACCEPTED)
def run_agent(job: JobDep, background: BackgroundTasks) -> RunStarted:
    """Start Agent 1 for a job, or resume it after a pause or an error."""
    assert job.id is not None
    if job.status not in RUNNABLE:
        hint = " Paste the JD instead." if job.status == JobStatus.NEEDS_JD else ""
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Job {job.id} cannot run from '{job.status}'.{hint}"
        )
    _claim_or_409(job.id)
    background.add_task(runner.run_claimed, job.id)
    return RunStarted(job_id=job.id, status=job.status, message="Agent run started.")


@router.post("/{job_id}/jd", status_code=status.HTTP_202_ACCEPTED)
def paste_jd(job: JobDep, data: JdPaste, background: BackgroundTasks) -> RunStarted:
    """Give a job in `needs_jd` its JD text and continue the run."""
    assert job.id is not None
    if job.status != JobStatus.NEEDS_JD:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Job {job.id} is '{job.status}', not waiting for a JD.",
        )
    _claim_or_409(job.id)
    background.add_task(runner.run_claimed, job.id, data.jd_text.strip())
    return RunStarted(job_id=job.id, status=job.status, message="JD received. Agent resumed.")


@router.post("/{job_id}/continue", status_code=status.HTTP_202_ACCEPTED)
def continue_after_input(
    job: JobDep, data: ContinueRequest, session: SessionDep, background: BackgroundTasks
) -> RunStarted:
    """The user answered every question and reviewed the gap report: resume the run."""
    assert job.id is not None
    if job.status != JobStatus.NEEDS_INPUT:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Job {job.id} is '{job.status}', not waiting for input."
        )
    open_questions = session.exec(
        select(Answer).where(Answer.job_id == job.id, col(Answer.answer).is_(None))
    ).all()
    if open_questions:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{len(open_questions)} question(s) still unanswered. "
            'Answer each one ("I don\'t have this" is a valid answer).',
        )
    _claim_or_409(job.id)
    note = data.note.strip() if data.note and data.note.strip() else None
    background.add_task(runner.run_claimed, job.id, input_done=True, note=note)
    return RunStarted(job_id=job.id, status=job.status, message="Answers confirmed. Agent resumed.")


# ---------- review ----------


def _require_review(job: Job) -> None:
    if job.status != JobStatus.REVIEW:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Job {job.id} is '{job.status}', not waiting for review."
        )


@router.post("/{job_id}/approve", status_code=status.HTTP_202_ACCEPTED)
def approve(job: JobDep, background: BackgroundTasks) -> RunStarted:
    """The user approves the package. Nothing is sent: drafts stay drafts."""
    assert job.id is not None
    _require_review(job)
    _claim_or_409(job.id)
    background.add_task(runner.run_claimed, job.id, review={"action": "approve"})
    return RunStarted(job_id=job.id, status=job.status, message="Approved.")


@router.post("/{job_id}/rerun", status_code=status.HTTP_202_ACCEPTED)
def rerun_step(job: JobDep, data: RerunRequest, background: BackgroundTasks) -> RunStarted:
    """From review, run gap analysis, tailoring or contacts again (and every step after)."""
    assert job.id is not None
    _require_review(job)
    _claim_or_409(job.id)
    background.add_task(
        runner.run_claimed, job.id, review={"action": "rerun", "step": data.step.value}
    )
    return RunStarted(
        job_id=job.id, status=job.status, message=f"Rerunning from {data.step.value}."
    )
