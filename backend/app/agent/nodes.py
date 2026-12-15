"""Agent 1 nodes: intake, wait_for_jd, extract, gap_analysis, await_input, tailor and
cover_letter.

Every status change goes through `transition_job`, so it is validated and lands in the
`job_events` timeline. Nodes must be safe to run twice: LangGraph reruns a node after a
pause or failure, and reruns an interrupting node (`wait_for_jd`, `await_input`) from
its start when it is resumed, so nothing before `interrupt()` may have side effects.

Claude failures:
- usage limit: the job keeps its status, a "paused" event is logged and `JobPaused` is
  raised. The checkpoint keeps the graph at this node, so a rerun continues here.
- anything else: the job moves to `error` and `StepFailed` is raised. Same resume rule.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, TypeVar

from langgraph.types import Command, interrupt
from sqlmodel import Session, col, select

from app.agent.contacts import ContactInputs, ContactSearch, find_contacts
from app.agent.cover_letter import CoverInputs, CoverLetter, to_markdown, write_cover_letter
from app.agent.cv_context import (
    ContextLoader,
    FactsNotConfirmedError,
    KnownAnswer,
    cv_plain_text,
    fact_catalog,
    load_cv_context,
)
from app.agent.extract import extract_job
from app.agent.gap import GapInputs, GapReport, StoredGapReport, analyze_gaps, finalize
from app.agent.outreach import Outreach, OutreachInputs, write_outreach
from app.agent.schemas import JobExtract
from app.agent.state import JobState
from app.agent.tailor import TailoredCV, TailorInputs, build_fact_source, tailor_cv
from app.agent.tailor_run import (
    CompileFn,
    TailorResult,
    content_file_for,
    job_folder_name,
    run_tailoring,
)
from app.config import get_settings
from app.llm.claude import ClaudeError, ClaudeUsageLimit
from app.models import Answer, Job, JobStatus, Language
from app.models._common import utcnow
from app.services.jobs import fill_from_page
from app.services.status import record_event, transition_job
from app.tools.fetch import FetchResult, read_job_page
from app.tools.gmail_bridge import (
    DraftResult,
    GmailDraftRequest,
    create_gmail_draft_from_settings,
)
from app.tools.hunter import HunterClient
from app.tools.latex.compile import CompileResult, LatexNotInstalledError, compile_cv
from app.tools.latex.texdoc import TexDocument, TexEditError

S = JobStatus
A = TypeVar("A")
R = TypeVar("R")


class JobPaused(Exception):
    """The Pro usage limit was hit. Rerun the job later; its state is kept."""

    def __init__(self, job_id: int, step: str, resets_at: str | None) -> None:
        self.job_id = job_id
        self.step = step
        self.resets_at = resets_at
        when = f" (resets {resets_at})" if resets_at else ""
        super().__init__(f"Job {job_id} paused at '{step}': Claude usage limit reached{when}.")


class StepFailed(Exception):
    def __init__(self, job_id: int, step: str, message: str) -> None:
        self.job_id = job_id
        self.step = step
        super().__init__(f"Job {job_id} failed at '{step}': {message}")


class NodeFn(Protocol):
    def __call__(self, state: JobState) -> JobState | Command[str]: ...


@dataclass(frozen=True)
class AgentDeps:
    """What the nodes need from outside. Tests pass fakes for the Claude-backed steps."""

    session_factory: Callable[[], Session]
    fetch: Callable[[str], FetchResult] = read_job_page
    extract: Callable[[str], JobExtract] = extract_job
    analyze: Callable[[GapInputs], GapReport] = analyze_gaps
    load_context: ContextLoader = load_cv_context
    tailor: Callable[[TailorInputs], TailoredCV] = tailor_cv
    write_cover: Callable[[CoverInputs], CoverLetter] = write_cover_letter
    compile: CompileFn = field(default_factory=lambda: _compile_with_settings)
    master_dir: Path = field(default_factory=lambda: get_settings().master_cv_dir)
    output_root: Path = field(default_factory=lambda: get_settings().output_dir)
    find_contacts: Callable[[ContactInputs], ContactSearch] = find_contacts
    write_outreach: Callable[[OutreachInputs], Outreach] = write_outreach
    # None when no Hunter key is configured; the HR email search is then skipped.
    hunter: Callable[[], HunterClient | None] = field(default_factory=lambda: _hunter_from_settings)
    create_draft: Callable[[GmailDraftRequest], DraftResult] = field(
        default_factory=lambda: create_gmail_draft_from_settings
    )
    hunter_skip_if_jd_email: bool = field(
        default_factory=lambda: get_settings().hunter_skip_if_jd_email
    )


def _hunter_from_settings() -> HunterClient | None:
    settings = get_settings()
    key = settings.hunter_api_key.get_secret_value().strip() if settings.hunter_api_key else ""
    if not key:
        return None
    return HunterClient(
        key,
        base_url=settings.hunter_base_url,
        timeout_s=settings.http_timeout_s,
        min_confidence=settings.hunter_min_confidence,
    )


def _compile_with_settings(tex_path: Path) -> CompileResult:
    settings = get_settings()
    return compile_cv(
        tex_path, timeout_s=settings.latex_timeout_s, latex_bin_dir=settings.latex_bin_dir
    )


def known_answers(session: Session, job_id: int) -> tuple[KnownAnswer, ...]:
    rows = session.exec(
        select(Answer).where(Answer.job_id == job_id).order_by(col(Answer.id))
    ).all()
    return tuple(
        KnownAnswer(id=a.id, question=a.question, answer=a.answer)
        for a in rows
        if a.id is not None and a.answer
    )


def load_job(session: Session, job_id: int) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise StepFailed(job_id, "load", "job no longer exists")
    return job


def move_to(
    session: Session, job: Job, target: JobStatus, *, step: str, message: str | None = None
) -> None:
    """Transition to `target` unless the job is already there (keeps reruns idempotent)."""
    if job.status != target:
        transition_job(session, job, target, step=step, message=message)


def fail_step(session: Session, job: Job, step: str, message: str) -> StepFailed:
    """Move the job to `error` and return the exception for the caller to raise."""
    assert job.id is not None
    transition_job(session, job, S.ERROR, step=step, message=f"{step} failed: {message}"[:1000])
    return StepFailed(job.id, step, message)


def call_claude(session: Session, job: Job, step: str, fn: Callable[[A], R], arg: A) -> R:
    assert job.id is not None
    try:
        return fn(arg)
    except ClaudeUsageLimit as exc:
        when = f" Resets {exc.resets_at}." if exc.resets_at else ""
        record_event(
            session,
            job,
            job.status,
            step="paused",
            message=f"Claude usage limit reached during {step}. Run again later.{when}",
        )
        session.commit()
        raise JobPaused(job.id, step, exc.resets_at) from exc
    except ClaudeError as exc:
        raise fail_step(session, job, step, str(exc)) from exc


def make_nodes(deps: AgentDeps) -> dict[str, NodeFn]:
    def intake(state: JobState) -> JobState:
        job_id = state["job_id"]
        with deps.session_factory() as session:
            job = load_job(session, job_id)

            if job.status == S.NEEDS_JD and not job.jd_text:
                return {"jd_ready": False}

            if job.jd_text:
                if job.status in (S.NEW, S.ERROR):
                    move_to(session, job, S.FETCHING, step="intake")
                move_to(session, job, S.ANALYZING, step="intake", message="JD text provided.")
                return {"jd_ready": True}

            if not job.url:
                raise fail_step(session, job, "intake", "job has no URL and no JD text")

            move_to(session, job, S.FETCHING, step="intake", message="Fetching the job page.")
            result = call_claude(session, job, "intake", deps.fetch, job.url)

            if not result.ok or result.jd_text is None:
                transition_job(
                    session,
                    job,
                    S.NEEDS_JD,
                    step="intake",
                    message=f"Could not read the job page: {result.reason}. Paste the JD.",
                )
                return {"jd_ready": False}

            job.jd_text = result.jd_text
            fill_from_page(job, result)
            job.updated_at = utcnow()
            session.add(job)
            how = f", {result.method}" if result.method else ""
            transition_job(
                session,
                job,
                S.ANALYZING,
                step="intake",
                message=f"Fetched the job page ({len(result.jd_text)} characters{how}).",
            )
            return {"jd_ready": True}

    def wait_for_jd(state: JobState) -> JobState:
        job_id = state["job_id"]
        # Nothing before interrupt() may have side effects: this line reruns on resume.
        pasted = interrupt({"kind": "needs_jd", "job_id": job_id})
        text = str(pasted).strip()
        with deps.session_factory() as session:
            job = load_job(session, job_id)
            if not text:
                raise StepFailed(job_id, "intake", "pasted JD text is empty")
            job.jd_text = text
            job.updated_at = utcnow()
            session.add(job)
            move_to(session, job, S.ANALYZING, step="intake", message="JD text pasted.")
        return {"jd_ready": True}

    def extract(state: JobState) -> JobState:
        job_id = state["job_id"]
        with deps.session_factory() as session:
            job = load_job(session, job_id)
            if not job.jd_text:
                raise StepFailed(job_id, "extract", "job has no JD text")
            move_to(session, job, S.ANALYZING, step="extract", message="Retrying extract.")

            result = call_claude(session, job, "extract", deps.extract, job.jd_text)

            job.jd_extract = result.model_dump(mode="json")
            job.company = result.company
            job.role = result.role
            job.location = result.location
            job.language = result.language
            job.cover_letter_required = result.cover_letter_required
            job.updated_at = utcnow()
            session.add(job)
            record_event(session, job, job.status, step="extract", message=result.summary())
            session.commit()
        return {}

    def gap_analysis(state: JobState) -> JobState:
        job_id = state["job_id"]
        with deps.session_factory() as session:
            job = load_job(session, job_id)
            move_to(session, job, S.ANALYZING, step="gap_analysis", message="Retrying.")
            if not job.jd_text or not job.jd_extract:
                raise fail_step(session, job, "gap_analysis", "job has no JD text or extract")
            try:
                context = deps.load_context()
            except (FactsNotConfirmedError, OSError, ValueError) as exc:
                raise fail_step(session, job, "gap_analysis", str(exc)) from exc

            existing = session.exec(
                select(Answer).where(Answer.job_id == job_id).order_by(col(Answer.id))
            ).all()
            answered = tuple(a for a in existing if a.answer)
            inputs = GapInputs(
                jd_text=job.jd_text,
                extract=JobExtract.model_validate(job.jd_extract),
                context=context,
                answers=tuple(
                    KnownAnswer(id=a.id, question=a.question, answer=a.answer)
                    for a in answered
                    if a.id is not None and a.answer
                ),
            )
            report = finalize(
                call_claude(session, job, "gap_analysis", deps.analyze, inputs), context
            )

            # A rerun replaces open questions; answered ones stay as facts for this job.
            for old in existing:
                if not old.answer:
                    session.delete(old)
            asked = {a.question.casefold() for a in answered}
            new_questions = [q for q in report.questions if q.question.casefold() not in asked]
            for q in new_questions:
                session.add(Answer(job_id=job_id, question=q.question, why=q.why, skill=q.skill))

            job.gap_report = report.model_dump(mode="json")
            job.match_score = report.match_score
            job.updated_at = utcnow()
            session.add(job)
            transition_job(
                session,
                job,
                S.NEEDS_INPUT,
                step="gap_analysis",
                message=f"Match {report.match_score}%. {len(new_questions)} question(s) for you.",
            )
        return {}

    def await_input(state: JobState) -> JobState:
        job_id = state["job_id"]
        # Nothing before interrupt() may have side effects: this line reruns on resume.
        resumed = interrupt({"kind": "needs_input", "job_id": job_id})
        note = resumed.get("note") if isinstance(resumed, dict) else None
        with deps.session_factory() as session:
            job = load_job(session, job_id)
            message = "Answers confirmed."
            if note:
                message += f" Note: {note}"[:1000]
            move_to(session, job, S.TAILORING, step="gap_analysis", message=message)
        return {}

    def tailor(state: JobState) -> JobState:
        job_id = state["job_id"]
        with deps.session_factory() as session:
            job = load_job(session, job_id)
            move_to(session, job, S.TAILORING, step="tailor", message="Retrying.")
            if not job.jd_text or not job.jd_extract or not job.gap_report:
                raise fail_step(session, job, "tailor", "job has no JD, extract or gap report")
            language = job.language or Language.EN
            try:
                context = deps.load_context()
                master = TexDocument.from_file(deps.master_dir / content_file_for(language))
            except (FactsNotConfirmedError, OSError, ValueError) as exc:
                raise fail_step(session, job, "tailor", str(exc)) from exc

            gap = StoredGapReport.model_validate(job.gap_report)
            slot1 = next((p for p in context.projects if p.id == gap.slot1.project_id), None)
            inputs = TailorInputs(
                language=language,
                jd_text=job.jd_text,
                extract=JobExtract.model_validate(job.jd_extract),
                gap=gap,
                context=context,
                answers=known_answers(session, job_id),
                master=master,
                slot1_project=slot1,
            )
            job_dir = deps.output_root / job_folder_name(job_id, job.company, job.role)

            def run(i: TailorInputs) -> TailorResult:
                return run_tailoring(
                    i,
                    master_dir=deps.master_dir,
                    job_dir=job_dir,
                    tailor=deps.tailor,
                    compile_fn=deps.compile,
                )

            try:
                result = call_claude(session, job, "tailor", run, inputs)
            except (LatexNotInstalledError, TexEditError, OSError) as exc:
                raise fail_step(session, job, "tailor", str(exc)) from exc

            job.output_dir = str(job_dir)
            job.tailor_report = result.report(master, language)
            job.updated_at = utcnow()
            session.add(job)
            n = len(result.attempts)
            if result.passed:
                message = (
                    f"CV tailored in {n} attempt(s): 1 page, all checks and fact check passed."
                )
            else:
                message = (
                    f"CV tailored in {n} attempts with {len(result.problems)} problem(s) left. "
                    "They are listed in the report for your review."
                )
            record_event(session, job, job.status, step="tailor", message=message)
            session.commit()
        return {}

    def cover_letter(state: JobState) -> JobState:
        job_id = state["job_id"]
        with deps.session_factory() as session:
            job = load_job(session, job_id)
            move_to(session, job, S.TAILORING, step="cover_letter", message="Retrying.")
            if not job.cover_letter_required:
                record_event(
                    session,
                    job,
                    job.status,
                    step="cover_letter",
                    message="No cover letter required. Contacts are next.",
                )
                session.commit()
                return {}
            report = job.tailor_report or {}
            if not job.jd_text or not job.jd_extract or not job.gap_report or not report:
                raise fail_step(session, job, "cover_letter", "job has not been tailored yet")
            language = job.language or Language.EN
            try:
                context = deps.load_context()
                master = TexDocument.from_file(deps.master_dir / content_file_for(language))
                tailored = TexDocument.from_file(Path(report["tex_path"]))
            except (FactsNotConfirmedError, OSError, ValueError) as exc:
                raise fail_step(session, job, "cover_letter", str(exc)) from exc

            gap = StoredGapReport.model_validate(job.gap_report)
            answers = known_answers(session, job_id)
            catalog = tuple(fact_catalog(context.facts, answers))
            inputs = CoverInputs(
                language=language,
                jd_text=job.jd_text,
                extract=JobExtract.model_validate(job.jd_extract),
                gap_summary=gap.summary,
                cv_text=cv_plain_text(tailored),
                catalog=catalog,
                source=build_fact_source(catalog, context, master, gap),
            )
            letter = call_claude(session, job, "cover_letter", deps.write_cover, inputs)

            markdown = to_markdown(letter)
            if job.output_dir:
                (Path(job.output_dir) / "cover_letter.md").write_text(markdown, encoding="utf-8")
            job.cover_letter = markdown
            job.updated_at = utcnow()
            session.add(job)
            record_event(
                session,
                job,
                job.status,
                step="cover_letter",
                message=f"Cover letter written ({language.value.upper()}). Contacts are next.",
            )
            session.commit()
        return {}

    return {
        "intake": intake,
        "wait_for_jd": wait_for_jd,
        "extract": extract,
        "gap_analysis": gap_analysis,
        "await_input": await_input,
        "tailor": tailor,
        "cover_letter": cover_letter,
    }
