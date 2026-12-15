"""Live updates: every new job event as a Server-Sent Event.

Background runs write to `job_events` from other threads, so the stream polls that
table (cheap: one indexed query a second) instead of relying on in-process signals.
The browser's EventSource reconnects on its own and sends `Last-Event-ID`, so no event
is missed across reconnects. A stream ends after `STREAM_LIFETIME_S` to free the worker.
"""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlmodel import col, func, select

from app.db import SessionFactory, get_session_factory
from app.models import JobEvent, JobEventRead

router = APIRouter(tags=["stream"])

POLL_S = 1.0
HEARTBEAT_S = 15.0
STREAM_LIFETIME_S = 300.0
BATCH = 200


def latest_event_id(factory: SessionFactory) -> int:
    with factory() as session:
        return int(session.exec(select(func.max(JobEvent.id))).one() or 0)


def events_after(
    factory: SessionFactory, after_id: int, job_id: int | None = None
) -> list[JobEventRead]:
    with factory() as session:
        query = select(JobEvent).where(col(JobEvent.id) > after_id)
        if job_id is not None:
            query = query.where(JobEvent.job_id == job_id)
        rows = session.exec(query.order_by(col(JobEvent.id)).limit(BATCH)).all()
        return [JobEventRead.model_validate(r) for r in rows]


def format_event(event: JobEventRead) -> str:
    return (
        f"id: {event.id}\nevent: job_event\ndata: {json.dumps(event.model_dump(mode='json'))}\n\n"
    )


async def event_stream(
    factory: SessionFactory,
    after_id: int,
    job_id: int | None,
    *,
    request: Request | None = None,
    lifetime_s: float | None = None,
) -> AsyncIterator[str]:
    lifetime = STREAM_LIFETIME_S if lifetime_s is None else lifetime_s
    started = last_sent = time.monotonic()
    yield "retry: 2000\n\n"
    while True:
        events = await asyncio.to_thread(events_after, factory, after_id, job_id)
        for event in events:
            after_id = event.id
            yield format_event(event)
            last_sent = time.monotonic()
        now = time.monotonic()
        if now - last_sent >= HEARTBEAT_S:
            yield ": keep-alive\n\n"
            last_sent = now
        if now - started >= lifetime or (request is not None and await request.is_disconnected()):
            return
        await asyncio.sleep(POLL_S)


@router.get("/stream")
async def stream(
    request: Request,
    factory: Annotated[SessionFactory, Depends(get_session_factory)],
    job_id: Annotated[int | None, Query()] = None,
    after: Annotated[int | None, Query(ge=0)] = None,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    """`after` or `Last-Event-ID` resumes; without either, only events from now on."""
    start = after
    if start is None and last_event_id and last_event_id.isdigit():
        start = int(last_event_id)
    if start is None:
        start = await asyncio.to_thread(latest_event_id, factory)
    return StreamingResponse(
        event_stream(factory, start, job_id, request=request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
