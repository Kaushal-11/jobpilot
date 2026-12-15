"""Job status state machine.

`transition_job` is the only function that changes `Job.status`. Every change is
validated against `ALLOWED_TRANSITIONS` and recorded as a `JobEvent` in the same
transaction, so the timeline in the UI always matches the job's real state.

Listeners (the n8n notifier) are told about each committed change. A failing listener
is logged and never undoes or blocks the change.
"""

import logging
from collections.abc import Callable

from sqlmodel import Session

from app.models import Job, JobEvent, JobStatus
from app.models._common import utcnow

S = JobStatus
log = logging.getLogger("jobpilot.status")

TransitionListener = Callable[[Job, JobEvent], None]
_listeners: list[TransitionListener] = []


def add_transition_listener(listener: TransitionListener) -> None:
    if listener not in _listeners:
        _listeners.append(listener)


def remove_transition_listener(listener: TransitionListener) -> None:
    if listener in _listeners:
        _listeners.remove(listener)


def _tell_listeners(job: Job, event: JobEvent) -> None:
    for listener in list(_listeners):
        try:
            listener(job, event)
        except Exception:
            log.exception("Transition listener failed for job %s", job.id)


# Statuses from which a job can still fail or be skipped.
_ACTIVE: frozenset[JobStatus] = frozenset(
    {
        S.NEW,
        S.FETCHING,
        S.NEEDS_JD,
        S.ANALYZING,
        S.NEEDS_INPUT,
        S.TAILORING,
        S.CONTACTS,
        S.REVIEW,
    }
)

_FORWARD: dict[JobStatus, frozenset[JobStatus]] = {
    S.NEW: frozenset({S.FETCHING}),
    # A fetch either succeeds (go straight to analysis) or needs pasted text.
    S.FETCHING: frozenset({S.ANALYZING, S.NEEDS_JD}),
    S.NEEDS_JD: frozenset({S.ANALYZING}),
    S.ANALYZING: frozenset({S.NEEDS_INPUT}),
    S.NEEDS_INPUT: frozenset({S.TAILORING}),
    S.TAILORING: frozenset({S.CONTACTS}),
    S.CONTACTS: frozenset({S.REVIEW}),
    # From review the user approves, or reruns an earlier step.
    S.REVIEW: frozenset({S.DONE, S.ANALYZING, S.TAILORING, S.CONTACTS}),
    S.DONE: frozenset(),
    S.SKIPPED: frozenset({S.NEW}),
    S.ERROR: frozenset({S.NEW, S.FETCHING, S.ANALYZING, S.TAILORING, S.CONTACTS}),
}

ALLOWED_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    status: targets | ({S.ERROR, S.SKIPPED} if status in _ACTIVE else frozenset())
    for status, targets in _FORWARD.items()
}


class InvalidTransitionError(Exception):
    def __init__(self, from_status: JobStatus, to_status: JobStatus) -> None:
        self.from_status = from_status
        self.to_status = to_status
        allowed = ", ".join(sorted(ALLOWED_TRANSITIONS[from_status])) or "none"
        super().__init__(
            f"Cannot move a job from '{from_status}' to '{to_status}'. Allowed: {allowed}."
        )


def can_transition(from_status: JobStatus, to_status: JobStatus) -> bool:
    return to_status in ALLOWED_TRANSITIONS[from_status]


def record_event(
    session: Session,
    job: Job,
    from_status: JobStatus | None,
    *,
    step: str | None = None,
    message: str | None = None,
) -> JobEvent:
    """Add a JobEvent for the job's current status. The caller commits."""
    assert job.id is not None, "Job must be flushed before recording events"
    event = JobEvent(
        job_id=job.id,
        from_status=from_status,
        to_status=job.status,
        step=step,
        message=message,
    )
    session.add(event)
    return event


def transition_job(
    session: Session,
    job: Job,
    to_status: JobStatus,
    *,
    step: str | None = None,
    message: str | None = None,
) -> JobEvent:
    """Validate and apply a status change, log it, and commit.

    Raises InvalidTransitionError if the change is not allowed.
    """
    from_status = job.status
    if not can_transition(from_status, to_status):
        raise InvalidTransitionError(from_status, to_status)

    job.status = to_status
    job.updated_at = utcnow()
    if to_status == S.ERROR:
        job.error_message = message
    elif from_status == S.ERROR:
        job.error_message = None
    session.add(job)
    event = record_event(session, job, from_status, step=step, message=message)
    session.commit()
    session.refresh(event)
    _tell_listeners(job, event)
    return event
