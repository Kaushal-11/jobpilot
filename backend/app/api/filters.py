"""The job filter: its settings (saved to data/targets.yaml), state and runs."""

import threading
from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import Field
from sqlmodel import SQLModel, col, select

from app.api.deps import FilterDepsDep, SessionDep, TargetsPathDep
from app.filter import run as filter_run
from app.filter.job_type import LABEL, JobType
from app.models import Job, JobStatus
from app.watchlist.targets import (
    FilterSettings,
    LocationRules,
    TargetRules,
    load_targets,
    save_targets,
)

router = APIRouter(prefix="/filter", tags=["filter"])


class FilterConfig(SQLModel):
    """Everything the Filters page edits."""

    filter: FilterSettings
    ai: list[str] = Field(min_length=1)
    software: list[str]
    entry_level: list[str]
    exclude: list[str]
    locations: LocationRules
    ba_enabled: bool
    ba_queries: list[str]
    ba_locations: list[str]


class FilterState(SQLModel):
    config: FilterConfig
    job_types: dict[str, str]  # value -> label, for the page
    running: bool
    pending: int  # new jobs waiting for a decision
    kept: int
    filtered_out: int
    last_run_at: datetime | None = None
    last_kept: int | None = None
    last_filtered: int | None = None
    last_unscored: int | None = None
    last_paused: str | None = None


class RunRequest(SQLModel):
    # Decide again for every job the filter already decided (not the user's corrections).
    refilter: bool = False


def _clean(items: list[str]) -> list[str]:
    return list(dict.fromkeys(i.strip() for i in items if i.strip()))


def _config(rules: TargetRules) -> FilterConfig:
    return FilterConfig(
        filter=rules.filter,
        ai=rules.ai,
        software=rules.software,
        entry_level=rules.entry_level,
        exclude=rules.exclude,
        locations=rules.locations,
        ba_enabled=rules.arbeitsagentur.enabled,
        ba_queries=rules.arbeitsagentur.queries,
        ba_locations=rules.arbeitsagentur.locations,
    )


def _state(session: SessionDep, path_rules: TargetRules) -> FilterState:
    jobs = session.exec(select(Job).where(col(Job.fit).is_not(None))).all()
    kept = sum(1 for j in jobs if (j.fit or {}).get("verdict") == "in")
    out = sum(
        1 for j in jobs if (j.fit or {}).get("verdict") == "out" and j.status == JobStatus.SKIPPED
    )
    last = filter_run.last_run()
    return FilterState(
        config=_config(path_rules),
        job_types={t.value: LABEL[t] for t in JobType if t is not JobType.UNKNOWN},
        running=filter_run.is_running(),
        pending=len(filter_run.pending_ids(session)),
        kept=kept,
        filtered_out=out,
        last_run_at=last[0] if last else None,
        last_kept=len(last[1].kept) if last else None,
        last_filtered=len(last[1].filtered) if last else None,
        last_unscored=len(last[1].unscored) if last else None,
        last_paused=last[1].paused if last else None,
    )


@router.get("")
def get_filter(session: SessionDep, path: TargetsPathDep) -> FilterState:
    return _state(session, load_targets(path).rules)


@router.put("/settings")
def save_filter(config: FilterConfig, session: SessionDep, path: TargetsPathDep) -> FilterState:
    """Save the settings to data/targets.yaml. Run the filter again to apply them."""
    unknown = [t for t in config.filter.job_types if t not in JobType._value2member_map_]
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unknown job types: {unknown}")
    rules = load_targets(path).rules
    ba = rules.arbeitsagentur.model_copy(
        update={
            "enabled": config.ba_enabled,
            "queries": _clean(config.ba_queries),
            "locations": _clean(config.ba_locations),
        }
    )
    updated = rules.model_copy(
        update={
            "filter": config.filter,
            "ai": _clean(config.ai),
            "software": _clean(config.software),
            "entry_level": _clean(config.entry_level),
            "exclude": _clean(config.exclude),
            "locations": LocationRules(
                countries=_clean(config.locations.countries),
                cities=_clean(config.locations.cities),
                remote_ok=config.locations.remote_ok,
            ),
            "arbeitsagentur": ba,
        }
    )
    TargetRules.model_validate(updated.model_dump())  # still a valid file
    save_targets(updated, path)
    return _state(session, load_targets(path).rules)


@router.post("/run", status_code=status.HTTP_202_ACCEPTED)
def run_filter(
    deps: FilterDepsDep, session: SessionDep, path: TargetsPathDep, data: RunRequest | None = None
) -> FilterState:
    """Filter the waiting jobs in the background (with `refilter`, decide all again)."""
    if filter_run.is_running():
        raise HTTPException(status.HTTP_409_CONFLICT, "The filter is already running.")
    if data and data.refilter:
        with deps.session_factory() as s:
            filter_run.reset_for_refilter(s)

    threading.Thread(
        target=filter_run.run_and_remember, args=(deps,), name="jobpilot-filter", daemon=True
    ).start()
    state = _state(session, load_targets(path).rules)
    state.running = True
    return state
