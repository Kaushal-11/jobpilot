from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import SQLModel, col, select

from app.api.deps import PrefetchDep, Prefetcher, SessionDep
from app.api.sources import BaDepsDep
from app.db import SessionFactory, get_session_factory
from app.llm.claude import ClaudeUsageLimit
from app.models import (
    CheckStatus,
    Job,
    JobStatus,
    WatchlistCompany,
    WatchlistCreate,
    WatchlistRead,
    WatchlistUpdate,
)
from app.services import ba_search, daily
from app.services.ba_search import BaSearchDeps
from app.watchlist import check as agent
from app.watchlist.feeds import detect_ats

router = APIRouter(prefix="/watchlist", tags=["watchlist"])


def _get_or_404(session: SessionDep, company_id: int) -> WatchlistCompany:
    company = session.get(WatchlistCompany, company_id)
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Watchlist entry {company_id} not found.")
    return company


def _commit_or_409(session: SessionDep) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This careers URL is already on the watchlist."
        ) from exc


def _skipped_ids(session: SessionDep, ids: set[int]) -> set[int]:
    if not ids:
        return set()
    query = select(Job.id).where(col(Job.id).in_(ids), Job.status == JobStatus.SKIPPED)
    return {i for i in session.exec(query).all() if i is not None}


@router.get("")
def list_watchlist(session: SessionDep) -> list[WatchlistRead]:
    """The companies. Their last new matches leave out jobs that were filtered out or
    skipped since the check, so a card only links to jobs that are still on the board."""
    rows = session.exec(select(WatchlistCompany).order_by(col(WatchlistCompany.company))).all()
    gone = _skipped_ids(session, {i for r in rows for i in (r.last_new_job_ids or [])})
    out = []
    for row in rows:
        read = WatchlistRead.model_validate(row)
        read.last_new_job_ids = [i for i in read.last_new_job_ids if i not in gone]
        out.append(read)
    return out


@router.post("", status_code=status.HTTP_201_CREATED)
def add_company(data: WatchlistCreate, session: SessionDep) -> WatchlistRead:
    company = WatchlistCompany.model_validate(data)
    if company.careers_url and "ats" not in data.model_fields_set:
        company.ats = detect_ats(company.careers_url)
    session.add(company)
    _commit_or_409(session)
    session.refresh(company)
    return WatchlistRead.model_validate(company)


@router.patch("/{company_id}")
def update_company(company_id: int, data: WatchlistUpdate, session: SessionDep) -> WatchlistRead:
    company = _get_or_404(session, company_id)
    changes = data.model_dump(exclude_unset=True)
    company.sqlmodel_update(changes)
    if "careers_url" in changes:
        company.careers_source_url = "added by you"
        company.last_status = None  # a new link starts fresh
        company.last_error = None
        company.last_checked_at = None
        if "ats" not in changes and company.careers_url:
            company.ats = detect_ats(company.careers_url)
    session.add(company)
    _commit_or_409(session)
    session.refresh(company)
    return WatchlistRead.model_validate(company)


def watchlist_yaml() -> Path:
    """The watchlist file companies are added from (tests use a temp file)."""
    return agent.WATCHLIST_YAML


@router.delete("/{company_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_company(
    company_id: int, session: SessionDep, yaml_path: Annotated[Path, Depends(watchlist_yaml)]
) -> Response:
    """Remove the company from the database and from data/watchlist.yaml (otherwise the
    next check would add it again). Jobs already found for it stay on the board."""
    company = _get_or_404(session, company_id)
    session.delete(company)
    session.commit()
    agent.remove_from_yaml(company.company, yaml_path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Agent 2 ----------


def watchlist_deps(
    factory: Annotated[SessionFactory, Depends(get_session_factory)],
) -> agent.WatchlistDeps:
    """How the agent reads feeds, pages and targets (tests override this)."""
    return agent.WatchlistDeps(session_factory=factory)


DepsDep = Annotated[agent.WatchlistDeps, Depends(watchlist_deps)]


class RunRequest(SQLModel):
    # Check pages read by Claude even if they were read in the last 3 days.
    force: bool = False
    # A person asked (Watchlist page, Check now): run even if today's check already ran.
    # n8n's hourly call leaves this false, so the check runs at most once a day.
    manual: bool = False


class RunState(SQLModel):
    started: bool
    running: bool
    skipped: str | None = None  # why nothing started (already checked today)


DAILY_NAME = "watchlist"


class CheckResult(SQLModel):
    status: CheckStatus | None
    found: int
    matched: int
    created: list[int]
    error: str | None
    company: WatchlistRead


@router.get("/run")
def run_state() -> RunState:
    running = agent.is_running()
    return RunState(started=running, running=running)


def start_check(
    deps: agent.WatchlistDeps,
    ba: BaSearchDeps,
    prefetch: Prefetcher,
    data: RunRequest,
    *,
    daily_path: Path | None = None,
) -> RunState:
    """Start the watchlist check and the BA searches in the background.

    Scheduled calls (`manual` false) run at most once per day; a run already going is
    reported as running, never started twice.
    """
    if agent.is_running():
        return RunState(started=False, running=True, skipped="A watchlist run is already going.")
    if not data.manual and not daily.claim_today(DAILY_NAME, daily_path):
        return RunState(started=False, running=False, skipped="Already checked today.")

    def work() -> None:
        with deps.session_factory() as session:
            agent.sync_yaml(session)
        summary = agent.check_all(deps, force=data.force)
        found = ba_search.run_search(ba)
        prefetch([i for r in summary.results for i in r.created] + found.created)

    if not agent.start_in_background(work):
        return RunState(started=False, running=True, skipped="A watchlist run is already going.")
    if data.manual:
        daily.mark_today(DAILY_NAME, daily_path)
    return RunState(started=True, running=True)


def daily_path() -> Path | None:
    """Where the once-a-day marker lives; None means data/daily_runs.json (tests override)."""
    return None


DailyPathDep = Annotated[Path | None, Depends(daily_path)]


@router.post("/check", status_code=status.HTTP_202_ACCEPTED)
def check_all(
    deps: DepsDep,
    ba: BaDepsDep,
    prefetch: PrefetchDep,
    marker: DailyPathDep,
    data: RunRequest | None = None,
) -> RunState:
    """Check all active companies in the background, then run the Bundesagentur für Arbeit
    searches and read the new jobs' pages. n8n calls this every hour; without `manual` it
    runs at most once a day."""
    state = start_check(deps, ba, prefetch, data or RunRequest(), daily_path=marker)
    if data and data.manual and not state.started:
        raise HTTPException(status.HTTP_409_CONFLICT, state.skipped or "Not started.")
    return state


@router.post("/discover", status_code=status.HTTP_202_ACCEPTED)
def discover_all(deps: DepsDep) -> RunState:
    """Find careers links for companies without one, in the background."""

    def work() -> None:
        with deps.session_factory() as session:
            agent.sync_yaml(session)
        agent.discover(deps)

    if not agent.start_in_background(work):
        raise HTTPException(status.HTTP_409_CONFLICT, "A watchlist run is already going.")
    return RunState(started=True, running=True)


@router.post("/{company_id}/check")
def check_one(company_id: int, session: SessionDep, deps: DepsDep) -> CheckResult:
    """Check one company now, also a page read by Claude in the last 3 days."""
    company = _get_or_404(session, company_id)
    try:
        result = agent.check_company(deps, session, company, force=True)
    except ClaudeUsageLimit as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    session.refresh(company)
    return CheckResult(
        status=result.status,
        found=result.found,
        matched=result.matched,
        created=result.created,
        error=result.error,
        company=WatchlistRead.model_validate(company),
    )


@router.post("/{company_id}/discover")
def discover_one(company_id: int, session: SessionDep, deps: DepsDep) -> WatchlistRead:
    """Find (or find again) the careers link of one company now."""
    _get_or_404(session, company_id)
    summary = agent.discover(deps, [company_id])
    if summary.paused:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, summary.paused)
    session.expire_all()
    company = _get_or_404(session, company_id)
    if summary.missing:
        why = next(iter(summary.missing.values()))
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No careers link found: {why}")
    return WatchlistRead.model_validate(company)
