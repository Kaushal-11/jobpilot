import pytest
from sqlmodel import Session, select

from app.models import Job, JobEvent, JobStatus
from app.services.status import (
    ALLOWED_TRANSITIONS,
    InvalidTransitionError,
    can_transition,
    transition_job,
)

S = JobStatus

ALL_PAIRS = [(a, b) for a in JobStatus for b in JobStatus]
ALLOWED_PAIRS = [(a, b) for a, b in ALL_PAIRS if b in ALLOWED_TRANSITIONS[a]]
FORBIDDEN_PAIRS = [(a, b) for a, b in ALL_PAIRS if b not in ALLOWED_TRANSITIONS[a]]


def _set_status(session: Session, job: Job, status: JobStatus) -> None:
    job.status = status
    session.add(job)
    session.commit()


def test_every_status_has_rules() -> None:
    assert set(ALLOWED_TRANSITIONS) == set(JobStatus)


def test_happy_path_is_allowed(session: Session, job: Job) -> None:
    path = [S.FETCHING, S.ANALYZING, S.NEEDS_INPUT, S.TAILORING, S.CONTACTS, S.REVIEW, S.DONE]
    for status in path:
        transition_job(session, job, status, step="test")
    assert job.status == S.DONE


def test_needs_jd_path(session: Session, job: Job) -> None:
    for status in (S.FETCHING, S.NEEDS_JD, S.ANALYZING):
        transition_job(session, job, status)
    assert job.status == S.ANALYZING


@pytest.mark.parametrize(("from_status", "to_status"), ALLOWED_PAIRS)
def test_allowed_transitions(
    session: Session, job: Job, from_status: JobStatus, to_status: JobStatus
) -> None:
    _set_status(session, job, from_status)
    event = transition_job(session, job, to_status, step="unit", message="ok")
    assert job.status == to_status
    assert event.from_status == from_status
    assert event.to_status == to_status
    assert event.step == "unit"


@pytest.mark.parametrize(("from_status", "to_status"), FORBIDDEN_PAIRS)
def test_forbidden_transitions(
    session: Session, job: Job, from_status: JobStatus, to_status: JobStatus
) -> None:
    _set_status(session, job, from_status)
    with pytest.raises(InvalidTransitionError):
        transition_job(session, job, to_status)
    assert job.status == from_status


@pytest.mark.parametrize(
    ("from_status", "to_status"),
    [
        (S.NEW, S.DONE),
        (S.NEW, S.ANALYZING),
        (S.NEEDS_INPUT, S.REVIEW),
        (S.DONE, S.ERROR),
        (S.DONE, S.NEW),
        (S.SKIPPED, S.ANALYZING),
        (S.ANALYZING, S.ANALYZING),
    ],
)
def test_key_forbidden_examples(from_status: JobStatus, to_status: JobStatus) -> None:
    assert not can_transition(from_status, to_status)


def test_review_can_rerun_steps() -> None:
    for target in (S.ANALYZING, S.TAILORING, S.CONTACTS):
        assert can_transition(S.REVIEW, target)


def test_error_sets_and_retry_clears_message(session: Session, job: Job) -> None:
    transition_job(session, job, S.FETCHING)
    transition_job(session, job, S.ERROR, message="Page returned 500")
    assert job.error_message == "Page returned 500"
    transition_job(session, job, S.FETCHING, message="Retry")
    assert job.error_message is None


def test_transitions_are_logged_in_order(session: Session, job: Job) -> None:
    transition_job(session, job, S.FETCHING, step="intake")
    transition_job(session, job, S.NEEDS_JD, step="intake", message="Login wall")
    events = session.exec(
        select(JobEvent).where(JobEvent.job_id == job.id).order_by(JobEvent.id)  # type: ignore[arg-type]
    ).all()
    assert [(e.from_status, e.to_status) for e in events] == [
        (None, S.NEW),
        (S.NEW, S.FETCHING),
        (S.FETCHING, S.NEEDS_JD),
    ]
    assert events[-1].message == "Login wall"


def test_failed_transition_writes_no_event(session: Session, job: Job) -> None:
    with pytest.raises(InvalidTransitionError):
        transition_job(session, job, S.DONE)
    events = session.exec(select(JobEvent).where(JobEvent.job_id == job.id)).all()
    assert len(events) == 1


def test_error_message_lists_allowed_targets() -> None:
    err = InvalidTransitionError(S.NEW, S.DONE)
    assert "fetching" in str(err)
