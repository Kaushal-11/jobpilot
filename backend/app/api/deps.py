"""Shared FastAPI dependencies."""

import hmac
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlmodel import Session

from app.config import get_settings
from app.db import SessionFactory, get_session, get_session_factory
from app.filter.run import FilterDeps, run_and_remember
from app.models import Job
from app.services import prefetch
from app.tools.alert_links import TrackingLink
from app.tools.redirects import Resolver, resolve_alert_links
from app.watchlist.targets import DEFAULT_PATH as TARGETS_PATH
from app.watchlist.targets import Targets, load_targets

SessionDep = Annotated[Session, Depends(get_session)]


def get_job_or_404(job_id: int, session: SessionDep) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Job {job_id} not found.")
    return job


JobDep = Annotated[Job, Depends(get_job_or_404)]


def n8n_secret() -> str | None:
    """The shared n8n secret from settings (tests override this dependency)."""
    return get_settings().n8n_secret


def require_n8n_secret(
    expected: Annotated[str | None, Depends(n8n_secret)],
    x_jobpilot_secret: Annotated[str | None, Header()] = None,
) -> None:
    """Accept the call only with the right X-JobPilot-Secret header, when a secret is set."""
    if expected is None:
        return
    if x_jobpilot_secret is None or not hmac.compare_digest(x_jobpilot_secret, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing or wrong X-JobPilot-Secret.")


N8nAuth = Depends(require_n8n_secret)


def _no_resolution(links: list[TrackingLink]) -> dict[str, str]:
    return {}


def link_resolver() -> Resolver:
    """How StepStone and XING click links in alert emails are resolved (tests override)."""
    settings = get_settings()
    if not settings.alert_resolve_stepstone:
        return _no_resolution
    return lambda links: resolve_alert_links(links, timeout_s=settings.http_timeout_s)


ResolverDep = Annotated[Resolver, Depends(link_resolver)]


def target_rules() -> Targets:
    """The target-role rules from data/targets.yaml (tests override this)."""
    return load_targets()


TargetsDep = Annotated[Targets, Depends(target_rules)]


Prefetcher = Callable[[list[int]], None]


def page_prefetcher(
    factory: Annotated[SessionFactory, Depends(get_session_factory)],
) -> Prefetcher:
    """Reads new jobs' pages in the background, without Claude, then filters them
    (tests override this)."""
    filter_deps = FilterDeps(session_factory=factory)
    deps = prefetch.PrefetchDeps(
        session_factory=factory, after=lambda ids: run_and_remember(filter_deps, ids)
    )
    return lambda job_ids: prefetch.enqueue(deps, job_ids)


PrefetchDep = Annotated[Prefetcher, Depends(page_prefetcher)]


def targets_path() -> Path:
    """Where the target rules are saved (tests override this)."""
    return TARGETS_PATH


TargetsPathDep = Annotated[Path, Depends(targets_path)]


def filter_deps(
    factory: Annotated[SessionFactory, Depends(get_session_factory)],
) -> FilterDeps:
    """How the filter runs from the API (tests override this)."""
    return FilterDeps(session_factory=factory)


FilterDepsDep = Annotated[FilterDeps, Depends(filter_deps)]
