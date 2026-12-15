"""Start, resume and track Agent 1 runs.

One LangGraph thread per job (`job-<id>`), checkpointed in `data/checkpoints.db`:
- a fresh job starts at intake;
- a job that paused (usage limit) or failed resumes at the node that stopped;
- a job waiting in `needs_jd` resumes with the pasted text;
- a job waiting in `needs_input` resumes when the user confirms their answers;
- a job waiting in `review` resumes with his decision: approve, or rerun a step.

At most one run per job at a time: the API claims the job before scheduling the run.
"""

import logging
import sqlite3
import threading
from collections.abc import Callable
from enum import StrEnum
from functools import lru_cache
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command, StateSnapshot
from sqlmodel import Session

from app.agent.graph import AgentGraph, build_graph, thread_config
from app.agent.nodes import AgentDeps, JobPaused, StepFailed
from app.config import get_settings
from app.db import get_engine
from app.models import Job, JobStatus
from app.models._common import utcnow
from app.services.status import can_transition, transition_job

log = logging.getLogger("jobpilot.agent")

SessionFactory = Callable[[], Session]


class RunOutcome(StrEnum):
    FINISHED = "finished"
    WAITING_FOR_JD = "waiting_for_jd"
    WAITING_FOR_INPUT = "waiting_for_input"
    WAITING_FOR_REVIEW = "waiting_for_review"
    PAUSED = "paused"
    FAILED = "failed"


def _default_session() -> Session:
    return Session(get_engine())


@lru_cache
def get_graph() -> AgentGraph:
    """The app's graph, with the SQLite checkpointer. Built once per process."""
    settings = get_settings()
    settings.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.checkpoint_path, check_same_thread=False)
    checkpointer = SqliteSaver(conn)
    checkpointer.setup()
    deps = AgentDeps(session_factory=_default_session)
    return build_graph(deps, checkpointer)


def _save_pasted_jd(session_factory: SessionFactory, job_id: int, jd_text: str) -> None:
    with session_factory() as session:
        job = session.get(Job, job_id)
        if job is not None:
            job.jd_text = jd_text
            job.updated_at = utcnow()
            session.add(job)
            session.commit()


def _pending_interrupt(snapshot: StateSnapshot) -> str | None:
    """Kind of the interrupt the run is waiting at ('needs_jd', 'needs_input'), if any."""
    for item in snapshot.interrupts:
        value = item.value
        if isinstance(value, dict) and isinstance(value.get("kind"), str):
            return str(value["kind"])
    return None


def _confirm_input_without_run(
    session_factory: SessionFactory, job_id: int, note: str | None
) -> None:
    """`continue` for a job whose run is not waiting (e.g. status set by hand)."""
    with session_factory() as session:
        job = session.get(Job, job_id)
        if job is not None and job.status == JobStatus.NEEDS_INPUT:
            message = "Answers confirmed." + (f" Note: {note}" if note else "")
            transition_job(
                session, job, JobStatus.TAILORING, step="gap_analysis", message=message[:1000]
            )


_RERUN_STATUS = {
    "gap_analysis": JobStatus.ANALYZING,
    "tailor": JobStatus.TAILORING,
    "contacts": JobStatus.CONTACTS,
}


def _apply_review_without_run(
    session_factory: SessionFactory, job_id: int, review: dict[str, str]
) -> bool:
    """Approve or move to the rerun status. True if a fresh run should start."""
    with session_factory() as session:
        job = session.get(Job, job_id)
        if job is None or job.status != JobStatus.REVIEW:
            return False
        if review.get("action") == "approve":
            transition_job(session, job, JobStatus.DONE, step="review", message="Approved.")
            return False
        step = review.get("step", "")
        transition_job(
            session, job, _RERUN_STATUS[step], step="review", message=f"Rerun from {step}."
        )
        return True


def run_job(
    job_id: int,
    jd_text: str | None = None,
    *,
    input_done: bool = False,
    note: str | None = None,
    review: dict[str, str] | None = None,
    graph: AgentGraph | None = None,
    session_factory: SessionFactory | None = None,
) -> RunOutcome:
    """Run (or resume) Agent 1 for one job until it finishes, waits or stops.

    `jd_text` answers a `needs_jd` pause; `input_done` (with an optional `note`) answers a
    `needs_input` pause; `review` ({"action": "approve"} or {"action": "rerun", "step": ...})
    answers the `review` pause. Without any, a stopped run resumes and a finished one
    restarts from the job's current status.
    """
    graph = graph or get_graph()
    session_factory = session_factory or _default_session
    config: Any = thread_config(job_id)
    snapshot = graph.get_state(config)
    pending = _pending_interrupt(snapshot)

    graph_input: Any
    if jd_text is not None and pending == "needs_jd":
        graph_input = Command(resume=jd_text)
    elif jd_text is not None:
        # No run is waiting for this text (e.g. status was set by hand): store it and
        # start over; intake sees the text and goes straight to extract.
        _save_pasted_jd(session_factory, job_id, jd_text)
        graph_input = {"job_id": job_id}
    elif input_done and pending == "needs_input":
        graph_input = Command(resume={"note": note})
    elif input_done:
        # No run is waiting (e.g. status set by hand): confirm, then start a fresh run,
        # which begins at tailoring because of the job's status.
        _confirm_input_without_run(session_factory, job_id, note)
        graph_input = {"job_id": job_id}
    elif review is not None and pending == "review":
        graph_input = Command(resume=review)
    elif review is not None:
        # No run is waiting (e.g. after a restart without checkpoints): apply the decision
        # to the status, and for a rerun start a fresh run from that step.
        if not _apply_review_without_run(session_factory, job_id, review):
            return RunOutcome.FINISHED
        graph_input = {"job_id": job_id}
    elif snapshot.next:
        graph_input = None  # resume where the last run stopped
    else:
        graph_input = {"job_id": job_id}

    try:
        graph.invoke(graph_input, config)
    except JobPaused as exc:
        log.warning("%s", exc)
        return RunOutcome.PAUSED
    except StepFailed as exc:
        log.error("%s", exc)
        return RunOutcome.FAILED

    waiting = _pending_interrupt(graph.get_state(config))
    if waiting == "needs_jd":
        return RunOutcome.WAITING_FOR_JD
    if waiting == "needs_input":
        return RunOutcome.WAITING_FOR_INPUT
    if waiting == "review":
        return RunOutcome.WAITING_FOR_REVIEW
    return RunOutcome.FINISHED


# ---------- one run per job ----------

_running: set[int] = set()
_lock = threading.Lock()


def try_claim(job_id: int) -> bool:
    """Mark the job as running. False if a run for it is already in progress."""
    with _lock:
        if job_id in _running:
            return False
        _running.add(job_id)
        return True


def release(job_id: int) -> None:
    with _lock:
        _running.discard(job_id)


def is_running(job_id: int) -> bool:
    with _lock:
        return job_id in _running


def run_claimed(
    job_id: int,
    jd_text: str | None = None,
    *,
    input_done: bool = False,
    note: str | None = None,
    review: dict[str, str] | None = None,
) -> None:
    """Background-task entry point: run the job, log unexpected errors, always release."""
    try:
        outcome = run_job(job_id, jd_text, input_done=input_done, note=note, review=review)
        log.info("job %s run ended: %s", job_id, outcome)
    except Exception as exc:
        log.exception("job %s run crashed", job_id)
        _mark_crashed(job_id, exc)
    finally:
        release(job_id)


def _mark_crashed(job_id: int, exc: Exception) -> None:
    """Show an unexpected crash on the job instead of leaving it stuck mid-step."""
    try:
        with _default_session() as session:
            job = session.get(Job, job_id)
            if job is not None and can_transition(job.status, JobStatus.ERROR):
                message = f"Unexpected error: {type(exc).__name__}: {exc}"[:1000]
                transition_job(session, job, JobStatus.ERROR, step="agent", message=message)
    except Exception:
        log.exception("could not mark job %s as failed", job_id)
