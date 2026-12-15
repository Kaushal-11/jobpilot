"""Check now: look for new jobs at once, instead of waiting for n8n's next hourly run.

Starts the watchlist check and the Bundesagentur searches (even if today's check already
ran) and asks n8n to read the Gmail job alerts through its `check-alerts` webhook. New
jobs reach the board through the live stream as they arrive.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlmodel import SQLModel

from app.api.deps import PrefetchDep
from app.api.sources import BaDepsDep
from app.api.watchlist import DailyPathDep, DepsDep, RunRequest, RunState, start_check
from app.config import get_settings
from app.tools.n8n import trigger_webhook, webhook_url

router = APIRouter(prefix="/checks", tags=["checks"])

AlertTrigger = Callable[[], str | None]


def alert_trigger() -> AlertTrigger:
    """Asks n8n to read the Gmail alerts now; returns why not, or None (tests override)."""
    settings = get_settings()
    return lambda: trigger_webhook(
        webhook_url(settings.n8n_base_url, settings.n8n_check_alerts_path),
        secret=settings.n8n_secret,
        timeout_s=settings.http_timeout_s,
    )


class CheckNowResult(SQLModel):
    watchlist: RunState
    alerts_started: bool
    alerts_error: str | None = None


@router.post("/now")
def check_now(
    deps: DepsDep,
    ba: BaDepsDep,
    prefetch: PrefetchDep,
    marker: DailyPathDep,
    trigger: Annotated[AlertTrigger, Depends(alert_trigger)],
) -> CheckNowResult:
    watchlist = start_check(deps, ba, prefetch, RunRequest(manual=True), daily_path=marker)
    error = trigger()
    return CheckNowResult(watchlist=watchlist, alerts_started=error is None, alerts_error=error)
