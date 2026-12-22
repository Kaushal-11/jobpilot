"""Run the filter on new jobs: rules first, then Claude's fit score in batches.

Only jobs that arrived on their own (Gmail alerts, watchlist, BA search) are filtered;
links and texts the user adds are never filtered. A job is filtered once its page
was read (or tried) by the prefetch, so the decision sees the job text.

Every decision is stored on the job (`Job.fit`) with its reason. With `auto_skip`, a job
that does not fit moves to `skipped` with step "filter", which the board shows as the
"Filtered out" lane; the user can restore it, and that correction teaches later runs.
"""

import logging
import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlmodel import Session, col, select

from app.agent.cv_context import load_cv_context
from app.filter.fit import BATCH_SIZE, Correction, FitJob, FitRequest, JobFit, score_batch
from app.filter.job_type import LABEL, JobType, TypeGuess, guess_type
from app.llm.claude import ClaudeError, ClaudeUsageLimit
from app.models import Job, JobEvent, JobSource, JobStatus
from app.models._common import utcnow
from app.services.status import record_event, transition_job
from app.watchlist.targets import FilterSettings, Targets, load_targets

log = logging.getLogger("jobpilot.filter")

FILTERED_SOURCES = frozenset({JobSource.GMAIL, JobSource.WATCHLIST, JobSource.ARBEITSAGENTUR})
# Sources whose jobs must name a target place once their page was read. BA jobs are
# checked against the places when the search adds them, and are all in Germany anyway.
PLACE_CHECKED_SOURCES = frozenset({JobSource.GMAIL, JobSource.WATCHLIST})
PLACE_RULE = "place"
STUDENT_TYPES = frozenset({JobType.WERKSTUDENT, JobType.INTERNSHIP, JobType.THESIS})
MAX_CORRECTIONS = 10
SENIOR_YEARS = 3


def _profile() -> str:
    return load_cv_context().cv_text


@dataclass(frozen=True)
class FilterDeps:
    session_factory: Callable[[], Session]
    score: Callable[[FitRequest], list[JobFit]] = score_batch
    targets: Callable[[], Targets] = load_targets
    profile: Callable[[], str] = _profile


@dataclass
class FilterSummary:
    kept: list[int] = field(default_factory=list)
    filtered: list[int] = field(default_factory=list)
    unscored: list[int] = field(default_factory=list)  # Claude failed for their batch
    paused: str | None = None  # Claude usage limit hit; the rest waits for the next run


# ---------- which jobs ----------


def _page_tried(job: Job) -> bool:
    return bool(job.jd_text) or bool((job.listing or {}).get("page"))


def needs_filter(job: Job) -> bool:
    return (
        job.status == JobStatus.NEW
        and job.source in FILTERED_SOURCES
        and job.fit is None
        and _page_tried(job)
    )


def pending_ids(session: Session) -> list[int]:
    jobs = session.exec(select(Job).where(Job.status == JobStatus.NEW).order_by(col(Job.id))).all()
    return [j.id for j in jobs if j.id is not None and needs_filter(j)]


# ---------- decisions ----------


def _wanted(settings: FilterSettings) -> set[str]:
    return {t.strip().lower() for t in settings.job_types}


def _wanted_label(settings: FilterSettings) -> str:
    names = [
        LABEL.get(JobType(t), t) for t in settings.job_types if t in JobType._value2member_map_
    ]
    return ", ".join(names) or "any type"


def place_reason(targets: Targets, job: Job) -> str | None:
    """Why the job is not in the target places, or None. Strict: once the page was tried,
    a location that still names no place fails as well."""
    if job.source not in PLACE_CHECKED_SOURCES:
        return None
    match = targets.place_after_page(job.location, page_read=bool(job.jd_text))
    return None if match.ok else match.reason


def rule_reason(settings: FilterSettings, guess: TypeGuess) -> str | None:
    """Why the rules alone drop the job, or None to let Claude score it."""
    wanted = _wanted(settings)
    kind = guess.job_type
    if kind is not JobType.UNKNOWN and kind.value not in wanted:
        return (
            f"{LABEL[kind]} role (from the {guess.source}); you look for {_wanted_label(settings)}."
        )
    if (
        guess.years_required is not None
        and guess.years_required >= SENIOR_YEARS
        and kind not in STUDENT_TYPES
    ):
        return f"Asks for {guess.years_required}+ years of experience."
    return None


def claude_reason(settings: FilterSettings, fit: JobFit) -> str | None:
    """Why Claude's verdict drops the job, or None to keep it."""
    if fit.job_type is not JobType.UNKNOWN and fit.job_type.value not in _wanted(settings):
        return f"{LABEL[fit.job_type]} role. {fit.reason}"
    if fit.too_senior:
        return f"Too senior. {fit.reason}"
    if fit.fit < settings.min_fit:
        return f"Fit {fit.fit} (below {settings.min_fit}). {fit.reason}"
    return None


def _record(
    session: Session,
    job: Job,
    settings: FilterSettings,
    *,
    verdict: str,
    by: str,
    reason: str,
    job_type: JobType,
    score: int | None,
    rule: str | None = None,
) -> None:
    job.fit = {
        "verdict": verdict,
        "by": by,
        "score": score,
        "job_type": job_type.value,
        "reason": reason[:300],
        "at": utcnow().isoformat(),
    }
    if rule:
        job.fit["rule"] = rule
    job.updated_at = utcnow()
    session.add(job)
    # A job outside the target places always leaves the board, whatever auto_skip says.
    if verdict == "out" and (settings.auto_skip or rule == PLACE_RULE):
        transition_job(
            session, job, JobStatus.SKIPPED, step="filter", message=f"Filtered out: {reason}"
        )
        return
    label = "Kept" if verdict == "in" else "Low fit"
    shown = f"fit {score}" if score is not None else LABEL[job_type]
    record_event(session, job, job.status, step="filter", message=f"{label} ({shown}): {reason}")
    session.commit()


def _record_place(
    session: Session, job: Job, settings: FilterSettings, reason: str, job_type: JobType
) -> None:
    _record(
        session,
        job,
        settings,
        verdict="out",
        by="rules",
        reason=reason,
        job_type=job_type,
        score=None,
        rule=PLACE_RULE,
    )


def drop_outside_places(deps: FilterDeps, *, dry_run: bool = False) -> list[tuple[int, str]]:
    """Move new jobs that are not in the target places to Filtered out, also those the
    filter kept before the place rule was strict. Jobs whose page was never tried wait
    for it. Jobs the user restored stay (that was his decision). Returns (id, reason)."""
    targets = deps.targets()
    settings = targets.rules.filter
    moved: list[tuple[int, str]] = []
    with deps.session_factory() as session:
        jobs = session.exec(
            select(Job).where(Job.status == JobStatus.NEW).order_by(col(Job.id))
        ).all()
        for job in jobs:
            if job.id is None or job.source not in PLACE_CHECKED_SOURCES:
                continue
            match = targets.location(job.location)
            if not match.ok:
                reason = match.reason
            elif _page_tried(job):
                reason = place_reason(targets, job) or ""
            else:
                continue
            if not reason or was_restored(session, job):
                continue
            moved.append((job.id, reason))
            if not dry_run:
                guess = guess_type(job.role, list((job.listing or {}).get("details") or []), None)
                _record_place(session, job, settings, reason, guess.job_type)
    return moved


# ---------- corrections ----------


def _events(session: Session, job: Job) -> list[JobEvent]:
    return list(
        session.exec(select(JobEvent).where(JobEvent.job_id == job.id).order_by(col(JobEvent.id)))
    )


def was_restored(session: Session, job: Job) -> bool:
    """The user brought the job back after the filter skipped it."""
    return any(
        e.from_status == JobStatus.SKIPPED and e.to_status == JobStatus.NEW and e.step != "filter"
        for e in _events(session, job)
    )


def was_dropped(session: Session, job: Job) -> bool:
    """The user skipped a job the filter kept."""
    events = _events(session, job)
    return (
        bool(events) and events[-1].to_status == JobStatus.SKIPPED and events[-1].step != "filter"
    )


def corrections(session: Session) -> list[Correction]:
    """Filter decisions the user changed, newest first."""
    jobs = session.exec(
        select(Job).where(col(Job.fit).is_not(None)).order_by(col(Job.updated_at).desc()).limit(300)
    ).all()
    found: list[Correction] = []
    for job in jobs:
        fit = job.fit or {}
        if fit.get("rule") == PLACE_RULE:  # a place rule, nothing Claude should learn from
            continue
        if fit.get("verdict") == "out" and was_restored(session, job):
            kept = True
        elif fit.get("verdict") == "in" and was_dropped(session, job):
            kept = False
        else:
            continue
        found.append(Correction(job.role or "?", job.company, fit.get("score"), kept=kept))
        if len(found) >= MAX_CORRECTIONS:
            break
    return found


# ---------- the run ----------


def _fit_job(job: Job, guess: TypeGuess) -> FitJob:
    assert job.id is not None
    return FitJob(
        id=job.id,
        title=job.role or "(untitled)",
        company=job.company,
        location=job.location,
        details=list((job.listing or {}).get("details") or []),
        guessed_type=guess.job_type,
        years_required=guess.years_required,
        jd_text=job.jd_text,
    )


def _batches(items: Sequence[FitJob]) -> Iterable[Sequence[FitJob]]:
    for start in range(0, len(items), BATCH_SIZE):
        yield items[start : start + BATCH_SIZE]


def run_filter(deps: FilterDeps, job_ids: Iterable[int] | None = None) -> FilterSummary:
    """Filter the given jobs (or every pending one). Never raises for Claude errors."""
    summary = FilterSummary()
    targets = deps.targets()
    settings = targets.rules.filter
    to_score: list[FitJob] = []
    with deps.session_factory() as session:
        ids = list(job_ids) if job_ids is not None else pending_ids(session)
        for job_id in ids:
            job = session.get(Job, job_id)
            if job is None or not needs_filter(job):
                continue
            details = list((job.listing or {}).get("details") or [])
            guess = guess_type(job.role, details, job.jd_text)
            outside = place_reason(targets, job)
            if outside:
                _record_place(session, job, settings, outside, guess.job_type)
                summary.filtered.append(job_id)
                continue
            reason = rule_reason(settings, guess)
            if reason:
                _record(
                    session,
                    job,
                    settings,
                    verdict="out",
                    by="rules",
                    reason=reason,
                    job_type=guess.job_type,
                    score=None,
                )
                summary.filtered.append(job_id)
            else:
                to_score.append(_fit_job(job, guess))
        examples = corrections(session) if to_score else []

    profile = deps.profile() if to_score else ""
    for batch in _batches(to_score):
        request = FitRequest(settings.looking_for, settings.job_types, profile, batch, examples)
        try:
            fits = deps.score(request)
        except ClaudeUsageLimit as exc:
            summary.paused = str(exc)
            summary.unscored += [j.id for j in to_score[to_score.index(batch[0]) :]]
            break
        except ClaudeError as exc:
            log.warning("Fit scoring failed for jobs %s: %s", [j.id for j in batch], exc)
            summary.unscored += [j.id for j in batch]
            continue
        with deps.session_factory() as session:
            for fit in fits:
                job = session.get(Job, fit.id)
                if job is None or not needs_filter(job):
                    continue
                reason = claude_reason(settings, fit)
                verdict = "out" if reason else "in"
                _record(
                    session,
                    job,
                    settings,
                    verdict=verdict,
                    by="claude",
                    reason=reason or fit.reason,
                    job_type=fit.job_type,
                    score=fit.fit,
                )
                (summary.filtered if reason else summary.kept).append(fit.id)
    log.info(
        "Filter: %d kept, %d filtered out, %d not scored%s",
        len(summary.kept),
        len(summary.filtered),
        len(summary.unscored),
        " (paused: usage limit)" if summary.paused else "",
    )
    return summary


def reset_for_refilter(session: Session) -> int:
    """Clear filter decisions so the next run decides again with the current settings.

    Jobs the filter skipped go back to `new`. Jobs the user restored or skipped, and
    jobs he already started, keep their decision (they are his corrections)."""
    count = 0
    session.expire_all()  # decisions are written by other sessions (the filter thread)
    for job in session.exec(select(Job).where(col(Job.fit).is_not(None))).all():
        events = _events(session, job)
        last = events[-1] if events else None
        if job.status == JobStatus.SKIPPED and last is not None and last.step == "filter":
            transition_job(session, job, JobStatus.NEW, step="filter", message="Filtering again.")
        elif job.status != JobStatus.NEW or was_restored(session, job):
            continue
        job.fit = None
        session.add(job)
        count += 1
    session.commit()
    return count


# ---------- state for the UI ----------

_last: tuple[datetime, FilterSummary] | None = None
_lock = threading.Lock()


def run_and_remember(deps: FilterDeps, job_ids: Iterable[int] | None = None) -> FilterSummary:
    """One filter run at a time; the summary is kept for the settings page."""
    global _last
    with _lock:
        summary = run_filter(deps, job_ids)
        _last = (utcnow(), summary)
    return summary


def last_run() -> tuple[datetime, FilterSummary] | None:
    return _last


def is_running() -> bool:
    return _lock.locked()
