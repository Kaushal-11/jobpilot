"""Job sources JobPilot searches itself: the Bundesagentur für Arbeit job search."""

import threading
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import SQLModel

from app.api.deps import PrefetchDep
from app.db import SessionFactory, get_session_factory
from app.services import ba_search
from app.watchlist.targets import load_targets

router = APIRouter(prefix="/sources", tags=["sources"])


def ba_deps(
    factory: Annotated[SessionFactory, Depends(get_session_factory)],
) -> ba_search.BaSearchDeps:
    """How the BA search runs (tests override this)."""
    return ba_search.BaSearchDeps(session_factory=factory)


BaDepsDep = Annotated[ba_search.BaSearchDeps, Depends(ba_deps)]


class BaSearchState(SQLModel):
    enabled: bool
    running: bool
    queries: list[str]
    locations: list[str]
    radius_km: int
    days: int
    last_run_at: datetime | None = None
    last_found: int | None = None
    last_matched: int | None = None
    last_new_job_ids: list[int] = []
    last_error: str | None = None


def _state() -> BaSearchState:
    settings = load_targets().rules.arbeitsagentur
    last = ba_search.last_summary()
    return BaSearchState(
        enabled=settings.enabled,
        running=ba_search.is_running(),
        queries=settings.queries,
        locations=settings.locations,
        radius_km=settings.radius_km,
        days=settings.days,
        last_run_at=last.ran_at if last else None,
        last_found=last.found if last else None,
        last_matched=last.matched if last else None,
        last_new_job_ids=last.created if last else [],
        last_error=last.error if last else None,
    )


@router.get("/arbeitsagentur")
def ba_state() -> BaSearchState:
    return _state()


@router.post("/arbeitsagentur/search", status_code=status.HTTP_202_ACCEPTED)
def ba_run(deps: BaDepsDep, prefetch: PrefetchDep) -> BaSearchState:
    """Run the BA searches now in the background; new jobs' pages are read afterwards."""
    if ba_search.is_running():
        raise HTTPException(status.HTTP_409_CONFLICT, "A BA search is already running.")

    def work() -> None:
        summary = ba_search.run_search(deps)
        prefetch(summary.created)

    threading.Thread(target=work, name="jobpilot-ba-search", daemon=True).start()
    state = _state()
    state.running = True
    return state
