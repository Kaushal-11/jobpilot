"""Agent 1 graph: intake -> (wait_for_jd) -> extract -> gap_analysis -> await_input
-> tailor -> cover_letter -> contacts -> drafts -> review.

All Claude-backed steps are fakes; the conftest guard fails any real CLI call.
"""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import Engine
from sqlmodel import Session, col, select

from app.agent.contacts import ContactInputs, ContactSearch
from app.agent.cover_letter import CoverInputs, CoverLetter
from app.agent.cv_context import CvContext, FactsNotConfirmedError
from app.agent.gap import GapInputs, GapReport
from app.agent.graph import AgentGraph, build_graph
from app.agent.nodes import AgentDeps
from app.agent.outreach import Outreach, OutreachInputs
from app.agent.runner import RunOutcome, run_job
from app.agent.schemas import JobExtract
from app.agent.tailor import TailoredCV, TailorInputs
from app.config import get_settings
from app.llm.claude import ClaudeOutputInvalid, ClaudeUsageLimit
from app.models import (
    Answer,
    Contact,
    ContactKind,
    Draft,
    DraftKind,
    DraftStatus,
    Job,
    JobCreate,
    JobEvent,
    JobStatus,
    Language,
)
from app.services.jobs import create_job
from app.tools.facts import load_facts
from app.tools.fetch import FetchResult
from app.tools.gmail_bridge import DraftOutcome, DraftResult, GmailDraftRequest
from app.tools.hunter import HunterEmail, HunterError, HunterQuotaReached, HunterResult
from app.tools.latex.compile import CompileResult
from tests.jd_samples import EXTRACT_DE, EXTRACT_EN, GAP_EN, JD_DE, JD_EN, TAILORED_EN

S = JobStatus


class Steps:
    """Fake Claude-backed steps with scripted results and call logs.

    Gap analysis answers GAP_EN by default, so tests about earlier steps need no setup.
    """

    def __init__(self) -> None:
        self.fetch_results: list[FetchResult | Exception] = []
        self.extract_results: list[JobExtract | Exception] = []
        self.gap_results: list[GapReport | Exception] = []
        self.fetched: list[str] = []
        self.extracted: list[str] = []
        self.gap_inputs: list[GapInputs] = []
        self.context_error: Exception | None = None
        self.tailor_results = []
        self.tailor_inputs = []
        self.cover_inputs = []
        self.contact_results = []
        self.contact_inputs = []
        self.outreach_inputs = []
        self.gmail_requests = []
        self.hunter_client = FakeHunterClient()
        self.context = CvContext(
            facts=load_facts(get_settings().facts_path), cv_text="(master CV text)"
        )

    def analyze(self, inputs: GapInputs) -> GapReport:
        self.gap_inputs.append(inputs)
        out = self.gap_results.pop(0) if self.gap_results else GapReport.model_validate(GAP_EN)
        if isinstance(out, Exception):
            raise out
        return out

    def load_context(self) -> CvContext:
        if self.context_error is not None:
            raise self.context_error
        return self.context

    # Tailoring answers TAILORED_EN; compile pretends to make a one-page PDF.
    tailor_results: list[TailoredCV | Exception]
    tailor_inputs: list[TailorInputs]
    cover_inputs: list[CoverInputs]
    pages: int = 1

    def tailor(self, inputs: TailorInputs) -> TailoredCV:
        self.tailor_inputs.append(inputs)
        out = (
            self.tailor_results.pop(0)
            if self.tailor_results
            else TailoredCV.model_validate(TAILORED_EN)
        )
        if isinstance(out, Exception):
            raise out
        return out

    def write_cover(self, inputs: CoverInputs) -> CoverLetter:
        self.cover_inputs.append(inputs)
        return CoverLetter(subject="Application", text="Sehr geehrte Damen und Herren, " * 10)

    def compile(self, tex_path: Path) -> CompileResult:
        pdf = tex_path.with_suffix(".pdf")
        pdf.write_bytes(b"%PDF-fake")
        return CompileResult(ok=True, pdf_path=pdf, pages=self.pages, log_path=None, duration_s=0.1)

    def fetch(self, url: str) -> FetchResult:
        self.fetched.append(url)
        out = self.fetch_results.pop(0)
        if isinstance(out, Exception):
            raise out
        return out

    # Contacts and drafts: one LinkedIn profile, Hunter finds Jana, n8n creates the draft.
    contact_results: list[ContactSearch | Exception]
    contact_inputs: list[ContactInputs]
    outreach_inputs: list[OutreachInputs]
    gmail_requests: list[GmailDraftRequest]
    hunter_client: "FakeHunterClient | None"
    gmail_outcome: DraftOutcome = DraftOutcome.CREATED

    def find_contacts(self, inputs: ContactInputs) -> ContactSearch:
        self.contact_inputs.append(inputs)
        out = (
            self.contact_results.pop(0)
            if self.contact_results
            else ContactSearch.model_validate(
                {
                    "company_domain": inputs.known_domain or "lumora-audio.example",
                    "domain_source_url": "https://example.com/jobs/ml-engineer",
                    "people": [
                        {
                            "name": "Tobias Brandt",
                            "title": "Speech Team Lead",
                            "linkedin_url": "https://de.linkedin.com/in/tobias-brandt-x/",
                            "reason": "Leads the speech team in Munich",
                            "source_url": "https://search.example/1",
                        }
                    ],
                }
            )
        )
        if isinstance(out, Exception):
            raise out
        return out

    def write_outreach(self, inputs: OutreachInputs) -> Outreach:
        self.outreach_inputs.append(inputs)
        return Outreach(
            email_subject="Application: Machine Learning Engineer, Speech",
            email_body="Dear Ms Weber, please find my CV attached.",
            notes=[{"linkedin_url": p.address, "text": "Hi, I applied."} for p in inputs.people],
        )

    def hunter(self) -> "FakeHunterClient | None":
        return self.hunter_client

    def create_draft(self, request: GmailDraftRequest) -> DraftResult:
        self.gmail_requests.append(request)
        if self.gmail_outcome == DraftOutcome.CREATED:
            return DraftResult(DraftOutcome.CREATED, draft_id="r-1")
        return DraftResult(self.gmail_outcome, message="n8n is not reachable.")

    def extract(self, jd_text: str) -> JobExtract:
        self.extracted.append(jd_text)
        out = self.extract_results.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


class FakeHunterClient:
    """Stands in for HunterClient: verified Jana, or a scripted error."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.domains: list[str] = []

    def __enter__(self) -> "FakeHunterClient":
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def hr_emails(self, domain: str) -> HunterResult:
        self.domains.append(domain)
        if self.error:
            raise self.error
        jana = HunterEmail(
            "jana.weber@lumora-audio.example",
            "Jana",
            "Weber",
            "Talent Acquisition",
            "hr",
            96,
            "valid",
            "https://lumora-audio.example/team",
        )
        office = HunterEmail(
            "office@lumora-audio.example",
            None,
            None,
            "Office Manager",
            "hr",
            92,
            "valid",
            None,
        )
        return HunterResult(emails=[office, jana], dropped=2, searches_left=20)


@pytest.fixture
def steps() -> Steps:
    return Steps()


@pytest.fixture
def session_factory(engine: Engine) -> Callable[[], Session]:
    return lambda: Session(engine)


def _deps(steps: Steps, session_factory: Callable[[], Session], output: Path) -> AgentDeps:
    return AgentDeps(
        session_factory=session_factory,
        fetch=steps.fetch,
        extract=steps.extract,
        analyze=steps.analyze,
        load_context=steps.load_context,
        tailor=steps.tailor,
        write_cover=steps.write_cover,
        compile=steps.compile,
        find_contacts=steps.find_contacts,
        write_outreach=steps.write_outreach,
        hunter=steps.hunter,  # type: ignore[arg-type]
        create_draft=steps.create_draft,
        master_dir=get_settings().master_cv_dir,
        output_root=output,
    )


@pytest.fixture
def graph(steps: Steps, session_factory: Callable[[], Session], tmp_path: Path) -> AgentGraph:
    return build_graph(_deps(steps, session_factory, tmp_path / "output"), InMemorySaver())


def _run(
    graph: AgentGraph,
    session_factory: Callable[[], Session],
    job_id: int,
    jd_text: str | None = None,
    *,
    input_done: bool = False,
    note: str | None = None,
    review: dict[str, str] | None = None,
) -> RunOutcome:
    return run_job(
        job_id,
        jd_text,
        input_done=input_done,
        note=note,
        review=review,
        graph=graph,
        session_factory=session_factory,
    )


def _job(engine: Engine, job_id: int) -> Job:
    with Session(engine) as s:
        job = s.get(Job, job_id)
        assert job is not None
        return job


def _statuses(engine: Engine, job_id: int) -> list[JobStatus]:
    with Session(engine) as s:
        events = s.exec(
            select(JobEvent).where(JobEvent.job_id == job_id).order_by(col(JobEvent.id))
        ).all()
        return [e.to_status for e in events]


def _messages(engine: Engine, job_id: int) -> list[str | None]:
    with Session(engine) as s:
        events = s.exec(
            select(JobEvent).where(JobEvent.job_id == job_id).order_by(col(JobEvent.id))
        ).all()
        return [e.message for e in events]


def _steps_logged(engine: Engine, job_id: int) -> list[str | None]:
    with Session(engine) as s:
        events = s.exec(
            select(JobEvent).where(JobEvent.job_id == job_id).order_by(col(JobEvent.id))
        ).all()
        return [e.step for e in events]


def _link_job(engine: Engine) -> int:
    with Session(engine) as s:
        job = create_job(s, JobCreate(url="https://jobs.example/ml-speech"))
        assert job.id is not None
        return job.id


SF = Callable[[], Session]
WAIT = RunOutcome.WAITING_FOR_INPUT


def _answers(engine: Engine, job_id: int) -> list[Answer]:
    with Session(engine) as s:
        return list(
            s.exec(select(Answer).where(Answer.job_id == job_id).order_by(col(Answer.id))).all()
        )


def _answer_all(engine: Engine, job_id: int, text: str = "I don't have this.") -> None:
    with Session(engine) as s:
        for a in s.exec(select(Answer).where(Answer.job_id == job_id)).all():
            a.answer = text
            s.add(a)
        s.commit()


def _set_status(engine: Engine, job_id: int, status: JobStatus) -> None:
    with Session(engine) as s:
        job = s.get(Job, job_id)
        assert job is not None
        job.status = status
        s.add(job)
        s.commit()


# ---------- intake and extract ----------


def test_link_happy_path_stops_for_input(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _link_job(engine)
    steps.fetch_results.append(FetchResult(ok=True, jd_text=JD_EN))
    steps.extract_results.append(JobExtract.model_validate(EXTRACT_EN))

    assert _run(graph, session_factory, job_id) == WAIT

    job = _job(engine, job_id)
    assert job.status == S.NEEDS_INPUT
    assert job.jd_text == JD_EN.strip()
    assert job.company == "Lumora Audio GmbH"
    assert job.role == "Machine Learning Engineer, Speech"
    assert job.language == Language.EN
    assert job.cover_letter_required is False
    assert job.jd_extract is not None
    assert job.jd_extract["contact_hints"][0]["name"] == "Jana Weber"
    assert _statuses(engine, job_id) == [
        S.NEW,
        S.FETCHING,
        S.ANALYZING,
        S.ANALYZING,
        S.NEEDS_INPUT,
    ]
    assert _steps_logged(engine, job_id)[-2:] == ["extract", "gap_analysis"]
    assert steps.fetched == ["https://jobs.example/ml-speech"]


def test_pasted_jd_skips_fetch(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    with Session(engine) as s:
        job = create_job(s, JobCreate(jd_text=JD_DE))
        job_id = job.id
    assert job_id is not None
    steps.extract_results.append(JobExtract.model_validate(EXTRACT_DE))
    steps.gap_results.append(ClaudeUsageLimit("gap_analysis", "limit"))  # stop after extract

    assert _run(graph, session_factory, job_id) == RunOutcome.PAUSED

    job = _job(engine, job_id)
    assert job.language == Language.DE
    assert job.cover_letter_required is True
    assert steps.fetched == []
    assert steps.extracted == [JD_DE.strip()]


def test_needs_jd_then_paste_resumes(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _link_job(engine)
    steps.fetch_results.append(FetchResult(ok=False, reason="login required"))

    assert _run(graph, session_factory, job_id) == RunOutcome.WAITING_FOR_JD
    assert _job(engine, job_id).status == S.NEEDS_JD
    assert steps.extracted == []

    steps.extract_results.append(JobExtract.model_validate(EXTRACT_EN))
    assert _run(graph, session_factory, job_id, jd_text=JD_EN) == WAIT

    job = _job(engine, job_id)
    assert job.jd_text == JD_EN.strip()
    assert job.company == "Lumora Audio GmbH"
    assert steps.fetched == ["https://jobs.example/ml-speech"]  # not fetched again
    assert _statuses(engine, job_id)[:4] == [S.NEW, S.FETCHING, S.NEEDS_JD, S.ANALYZING]


def test_paste_without_pending_interrupt_starts_over(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _link_job(engine)
    _set_status(engine, job_id, S.NEEDS_JD)  # set by hand, no run waiting
    steps.extract_results.append(JobExtract.model_validate(EXTRACT_EN))

    assert _run(graph, session_factory, job_id, jd_text=JD_EN) == WAIT
    assert _job(engine, job_id).company == "Lumora Audio GmbH"
    assert steps.fetched == []


def test_usage_limit_pauses_and_resumes(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _link_job(engine)
    steps.fetch_results.append(FetchResult(ok=True, jd_text=JD_EN))
    steps.extract_results.append(ClaudeUsageLimit("extract", "limit reached", "3pm"))

    assert _run(graph, session_factory, job_id) == RunOutcome.PAUSED
    job = _job(engine, job_id)
    assert job.status == S.ANALYZING  # kept, not failed
    assert job.jd_text == JD_EN.strip()  # fetched work kept
    assert _steps_logged(engine, job_id)[-1] == "paused"

    steps.extract_results.append(JobExtract.model_validate(EXTRACT_EN))
    assert _run(graph, session_factory, job_id) == WAIT
    assert _job(engine, job_id).company == "Lumora Audio GmbH"
    assert len(steps.fetched) == 1  # resumed at extract, no second fetch


def test_failure_sets_error_and_rerun_resumes(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _link_job(engine)
    steps.fetch_results.append(FetchResult(ok=True, jd_text=JD_EN))
    steps.extract_results.append(ClaudeOutputInvalid("extract", "bad JSON twice"))

    assert _run(graph, session_factory, job_id) == RunOutcome.FAILED
    job = _job(engine, job_id)
    assert job.status == S.ERROR
    assert job.error_message is not None and "bad JSON twice" in job.error_message

    steps.extract_results.append(JobExtract.model_validate(EXTRACT_EN))
    assert _run(graph, session_factory, job_id) == WAIT
    job = _job(engine, job_id)
    assert job.status == S.NEEDS_INPUT
    assert job.error_message is None
    assert len(steps.fetched) == 1


def test_fetch_failure_sets_error(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _link_job(engine)
    steps.fetch_results.append(ClaudeOutputInvalid("intake", "nonsense"))
    assert _run(graph, session_factory, job_id) == RunOutcome.FAILED
    assert _job(engine, job_id).status == S.ERROR

    steps.fetch_results.append(FetchResult(ok=True, jd_text=JD_EN))
    steps.extract_results.append(JobExtract.model_validate(EXTRACT_EN))
    assert _run(graph, session_factory, job_id) == WAIT
    assert _statuses(engine, job_id)[:4] == [S.NEW, S.FETCHING, S.ERROR, S.FETCHING]


# ---------- gap analysis and the needs_input pause ----------


def _to_needs_input(engine: Engine, graph: AgentGraph, steps: Steps, sf: SF) -> int:
    job_id = _link_job(engine)
    steps.fetch_results.append(FetchResult(ok=True, jd_text=JD_EN))
    steps.extract_results.append(JobExtract.model_validate(EXTRACT_EN))
    assert _run(graph, sf, job_id) == WAIT
    return job_id


def test_gap_report_score_and_questions_are_saved(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _to_needs_input(engine, graph, steps, session_factory)

    job = _job(engine, job_id)
    assert job.gap_report is not None
    # required 3.5/4 * 80 + preferred 1/3 * 20 = 76.7
    assert job.match_score == 77
    assert job.gap_report["match_score"] == 77
    assert [p["project_id"] for p in job.gap_report["projects"]] == ["interviewkit", "medibot"]
    assert any("Only 2 project(s) fit" in w for w in job.gap_report["warnings"])

    answers = _answers(engine, job_id)
    assert [a.skill for a in answers] == ["ONNX", "TensorRT"]
    assert all(a.why and a.answer is None for a in answers)

    gap_in = steps.gap_inputs[0]
    assert gap_in.extract.company == "Lumora Audio GmbH"
    assert gap_in.answers == ()


def test_continue_runs_tailoring(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _to_needs_input(engine, graph, steps, session_factory)
    _answer_all(engine, job_id)

    outcome = _run(graph, session_factory, job_id, input_done=True, note="Prefer speech roles")
    assert outcome == RunOutcome.WAITING_FOR_REVIEW

    job = _job(engine, job_id)
    assert job.status == S.REVIEW
    report = job.tailor_report
    assert report is not None
    assert report["passed"] is True, report["problems"]
    assert report["pages"] == 1
    assert report["language"] == "en"
    assert report["cvrole"] == "Machine Learning Engineer"
    assert len(report["attempts"]) == 1
    assert any(d["location"].startswith("Role") for d in report["diff"])
    assert all(c["ok"] for c in report["fact_check"])

    out = Path(job.output_dir or "")
    assert out.name == f"{job_id}_lumora-audio-gmbh_machine-learning-engineer-speech"
    tex = (out / "Alex_Example_CV.tex").read_text(encoding="utf-8")
    assert "AgentOps" not in tex
    assert r"\highlight{0.23 WER}" in tex
    assert (out / "cv-format.tex").is_file() and (out / "photo.png").is_file()
    assert job.cover_letter is None  # the English sample JD does not ask for one
    assert steps.cover_inputs == []

    messages = [m for m in _messages(engine, job_id) if m]
    assert any("Prefer speech roles" in m for m in messages)
    assert any("1 attempt(s)" in m for m in messages)
    assert any(m.startswith("No cover letter required") for m in messages)
    assert messages[-1].endswith("Waiting for your review.")
    assert len(steps.gap_inputs) == 1  # resuming did not rerun gap analysis


def _analyzed_job(engine: Engine, status: JobStatus, extract: dict[str, object]) -> int:
    """A job that went through gap analysis, with its status set by hand (no run waiting)."""
    job_id = _link_job(engine)
    with Session(engine) as s:
        job = s.get(Job, job_id)
        assert job is not None
        job.jd_text = JD_EN
        job.jd_extract = extract
        job.company = str(extract["company"])
        job.role = str(extract["role"])
        job.language = Language(str(extract["language"]))
        job.cover_letter_required = bool(extract["cover_letter_required"])
        job.gap_report = {**GAP_EN, "match_score": 77, "warnings": []}
        job.status = status
        s.add(job)
        s.commit()
    return job_id


def test_continue_without_pending_run_starts_tailoring(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _analyzed_job(engine, S.NEEDS_INPUT, EXTRACT_EN)
    assert _run(graph, session_factory, job_id, input_done=True) == RunOutcome.WAITING_FOR_REVIEW
    job = _job(engine, job_id)
    assert job.status == S.REVIEW
    assert job.tailor_report is not None and job.tailor_report["passed"]
    assert steps.fetched == []  # a fresh run in tailoring skips intake


def test_tailoring_without_gap_report_fails(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _link_job(engine)
    _set_status(engine, job_id, S.NEEDS_INPUT)
    assert _run(graph, session_factory, job_id, input_done=True) == RunOutcome.FAILED
    job = _job(engine, job_id)
    assert job.status == S.ERROR
    assert job.error_message is not None and "gap report" in job.error_message


def test_retries_with_problems_then_passes(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _analyzed_job(engine, S.TAILORING, EXTRACT_EN)
    invented = TailoredCV.model_validate(TAILORED_EN).model_copy(deep=True)
    invented.experiences[0].bullets[1].text = "Fine-tuned Whisper-Small to 0.11 WER on 50 hours."
    steps.tailor_results += [invented, invented]  # third attempt: the default, valid CV

    assert _run(graph, session_factory, job_id) == RunOutcome.WAITING_FOR_REVIEW
    report = _job(engine, job_id).tailor_report
    assert report is not None
    assert report["passed"] is True
    assert [len(a["problems"]) > 0 for a in report["attempts"]] == [True, True, False]
    # The retry prompt got the exact problems and the previous attempt.
    retry = steps.tailor_inputs[1]
    assert any("['0.11', '50']" in p for p in retry.feedback)
    assert retry.previous is not None


def test_problems_left_after_two_retries_are_reported(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _analyzed_job(engine, S.TAILORING, EXTRACT_EN)
    steps.pages = 2
    assert _run(graph, session_factory, job_id) == RunOutcome.WAITING_FOR_REVIEW

    job = _job(engine, job_id)
    assert job.status == S.REVIEW  # reported, not failed
    report = job.tailor_report
    assert report is not None
    assert report["passed"] is False
    assert len(report["attempts"]) == 3  # 1 + 2 retries
    assert any("2 pages" in p for p in report["problems"])
    assert len(steps.tailor_inputs) == 3


def test_cover_letter_written_when_required(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    extract = {**EXTRACT_EN, "cover_letter_required": True}
    job_id = _analyzed_job(engine, S.TAILORING, extract)
    assert _run(graph, session_factory, job_id) == RunOutcome.WAITING_FOR_REVIEW

    job = _job(engine, job_id)
    assert job.cover_letter is not None and job.cover_letter.startswith("**Application**")
    assert (Path(job.output_dir or "") / "cover_letter.md").is_file()
    cover_in = steps.cover_inputs[0]
    assert "Machine Learning Engineer" in cover_in.cv_text  # the tailored CV, not the master
    assert "AgentOps" not in cover_in.cv_text


def test_tailor_usage_limit_pauses(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _analyzed_job(engine, S.TAILORING, EXTRACT_EN)
    steps.tailor_results.append(ClaudeUsageLimit("tailor", "limit reached"))
    assert _run(graph, session_factory, job_id) == RunOutcome.PAUSED
    assert _job(engine, job_id).status == S.TAILORING
    assert _run(graph, session_factory, job_id) == RunOutcome.WAITING_FOR_REVIEW
    assert _job(engine, job_id).tailor_report is not None


def test_rerun_keeps_answered_questions(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _to_needs_input(engine, graph, steps, session_factory)
    first, _second = _answers(engine, job_id)
    with Session(engine) as s:
        a = s.get(Answer, first.id)
        assert a is not None
        a.answer = "Yes: exported the RoBERTa classifier to ONNX for CPU serving."
        s.add(a)
        s.commit()

    # Gap analysis runs again (e.g. a rerun from error): status back to analyzing.
    _set_status(engine, job_id, S.ERROR)
    rerun = build_graph(_deps(steps, session_factory, Path("unused")), InMemorySaver())
    # Start the fresh graph right after extract, so only gap analysis runs.
    rerun.update_state(
        {"configurable": {"thread_id": f"job-{job_id}"}}, {"job_id": job_id}, as_node="extract"
    )
    assert _run(rerun, session_factory, job_id) == WAIT

    answers = _answers(engine, job_id)
    # The answered ONNX question stays; the open TensorRT one is replaced by the new
    # report's question (same text, so only one copy); the ONNX repeat is not re-asked.
    assert [(a.skill, bool(a.answer)) for a in answers] == [("ONNX", True), ("TensorRT", False)]
    refs = {f.ref for f in steps.gap_inputs[-1].catalog()}
    assert f"answer:{first.id}" in refs


def test_unconfirmed_facts_fail_the_step(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _link_job(engine)
    steps.fetch_results.append(FetchResult(ok=True, jd_text=JD_EN))
    steps.extract_results.append(JobExtract.model_validate(EXTRACT_EN))
    steps.context_error = FactsNotConfirmedError("facts.yaml is not confirmed.")

    assert _run(graph, session_factory, job_id) == RunOutcome.FAILED
    job = _job(engine, job_id)
    assert job.status == S.ERROR
    assert job.error_message is not None and "not confirmed" in job.error_message
    assert steps.gap_inputs == []


def test_gap_usage_limit_keeps_extract(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _link_job(engine)
    steps.fetch_results.append(FetchResult(ok=True, jd_text=JD_EN))
    steps.extract_results.append(JobExtract.model_validate(EXTRACT_EN))
    steps.gap_results.append(ClaudeUsageLimit("gap_analysis", "limit reached"))

    assert _run(graph, session_factory, job_id) == RunOutcome.PAUSED
    assert _job(engine, job_id).status == S.ANALYZING
    assert _answers(engine, job_id) == []

    assert _run(graph, session_factory, job_id) == WAIT
    assert len(steps.extracted) == 1  # resumed at gap analysis


# ---------- contacts, drafts, review ----------


# The same job, but the JD gives no application email, so Hunter is worth a search.
JD_NO_EMAIL = JD_EN.split("How to apply")[0] + "How to apply\nThrough our careers portal.\n"
EXTRACT_NO_EMAIL = {**EXTRACT_EN, "contact_hints": []}


def _to_review(
    engine: Engine,
    graph: AgentGraph,
    session_factory: SF,
    extract: dict[str, object] = EXTRACT_NO_EMAIL,
) -> int:
    job_id = _analyzed_job(engine, S.TAILORING, extract)
    if extract is EXTRACT_NO_EMAIL:
        with Session(engine) as s:
            job = s.get(Job, job_id)
            assert job is not None
            job.jd_text = JD_NO_EMAIL
            s.add(job)
            s.commit()
    assert _run(graph, session_factory, job_id) == RunOutcome.WAITING_FOR_REVIEW
    return job_id


def _contacts(engine: Engine, job_id: int) -> list[Contact]:
    with Session(engine) as s:
        return list(
            s.exec(select(Contact).where(Contact.job_id == job_id).order_by(col(Contact.id)))
        )


def _drafts(engine: Engine, job_id: int) -> list[Draft]:
    with Session(engine) as s:
        return list(s.exec(select(Draft).where(Draft.job_id == job_id).order_by(col(Draft.id))))


def test_contacts_and_drafts_reach_review(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _to_review(engine, graph, session_factory)
    job = _job(engine, job_id)
    assert job.status == S.REVIEW
    assert S.CONTACTS in _statuses(engine, job_id)

    assert steps.contact_inputs[0].known_domain is None  # Claude looked the domain up
    hunter = steps.hunter_client
    assert hunter is not None and hunter.domains == ["lumora-audio.example"]  # one search
    report = job.contacts_report or {}
    assert report["domain"] == "lumora-audio.example"
    assert report["hunter"]["status"] == "ok"
    assert report["hunter"]["kept"] == 2 and report["hunter"]["searches_left"] == 20

    contacts = _contacts(engine, job_id)
    hr = [c for c in contacts if c.kind == ContactKind.HR_EMAIL]
    assert [c.email for c in hr] == [  # recruiter ranked before the office manager
        "jana.weber@lumora-audio.example",
        "office@lumora-audio.example",
    ]
    assert all(c.verified for c in hr)
    people = [c for c in contacts if c.kind == ContactKind.LINKEDIN]
    assert [p.linkedin_url for p in people] == ["https://www.linkedin.com/in/tobias-brandt-x"]

    drafts = _drafts(engine, job_id)
    email = drafts[0]
    assert email.kind == DraftKind.EMAIL
    assert email.recipient == "jana.weber@lumora-audio.example"
    assert email.status == DraftStatus.CREATED and email.gmail_draft_id == "r-1"
    assert [d.kind for d in drafts[1:]] == [DraftKind.LINKEDIN_NOTE]
    assert drafts[1].contact_id == people[0].id

    request = steps.gmail_requests[0]
    assert request.to == "jana.weber@lumora-audio.example"
    assert request.attachment_path is not None and request.attachment_path.suffix == ".pdf"
    out = Path(job.output_dir or "")
    assert (
        (out / "email.md")
        .read_text(encoding="utf-8")
        .startswith("To: jana.weber@lumora-audio.example")
    )
    assert "Tobias Brandt" in (out / "linkedin_notes.md").read_text(encoding="utf-8")
    inputs = steps.outreach_inputs[0]
    assert inputs.hr is not None and inputs.hr.name == "Jana Weber"
    assert "AgentOps" not in inputs.cv_text


def test_jd_email_is_the_recipient_and_hunter_adds_people(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    extract = {
        **EXTRACT_EN,
        "contact_hints": [
            {"name": None, "title": None, "email": "careers@lumora-audio.example", "note": None}
        ],
    }
    job_id = _to_review(engine, graph, session_factory, extract)
    hunter = steps.hunter_client
    assert hunter is not None and hunter.domains == ["lumora-audio.example"]
    report = _job(engine, job_id).contacts_report or {}
    assert report["hunter"]["status"] == "ok"
    hr = [c for c in _contacts(engine, job_id) if c.kind == ContactKind.HR_EMAIL]
    assert [(c.email, c.verified) for c in hr] == [
        ("jana.weber@lumora-audio.example", True),
        ("office@lumora-audio.example", True),
        ("careers@lumora-audio.example", False),
    ]
    # The company asked for applications at the JD address, so the draft goes there.
    assert _drafts(engine, job_id)[0].recipient == "careers@lumora-audio.example"


def test_jd_email_found_by_hunter_too_is_listed_once(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _to_review(engine, graph, session_factory, EXTRACT_EN)
    hr = [c for c in _contacts(engine, job_id) if c.kind == ContactKind.HR_EMAIL]
    assert [c.email for c in hr].count("jana.weber@lumora-audio.example") == 1
    assert _drafts(engine, job_id)[0].recipient == "jana.weber@lumora-audio.example"


def test_hunter_can_be_skipped_when_the_jd_gives_an_email(
    engine: Engine, steps: Steps, session_factory: SF, tmp_path: Path
) -> None:
    deps = replace(_deps(steps, session_factory, tmp_path / "output"), hunter_skip_if_jd_email=True)
    graph = build_graph(deps, InMemorySaver())
    job_id = _to_review(engine, graph, session_factory, EXTRACT_EN)
    hunter = steps.hunter_client
    assert hunter is not None and hunter.domains == []
    report = _job(engine, job_id).contacts_report or {}
    assert report["hunter"]["status"] == "skipped"
    assert _drafts(engine, job_id)[0].recipient == "jana.weber@lumora-audio.example"


def test_rerun_contacts_reuses_the_hunter_search(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _to_review(engine, graph, session_factory)
    review = {"action": "rerun", "step": "contacts"}
    assert _run(graph, session_factory, job_id, review=review) == RunOutcome.WAITING_FOR_REVIEW
    hunter = steps.hunter_client
    assert hunter is not None and hunter.domains == ["lumora-audio.example"]  # still one
    report = _job(engine, job_id).contacts_report or {}
    assert report["hunter"]["status"] == "reused" and report["hunter"]["kept"] == 2
    hr = [c for c in _contacts(engine, job_id) if c.kind == ContactKind.HR_EMAIL]
    assert hr[0].email == "jana.weber@lumora-audio.example"
    assert all(c.verified for c in hr)


def test_old_hunter_search_is_not_reused(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _to_review(engine, graph, session_factory)
    with Session(engine) as s:
        job = s.get(Job, job_id)
        assert job is not None and job.contacts_report is not None
        old = {**job.contacts_report}
        old["hunter"] = {**old["hunter"], "searched_at": "2020-01-01T00:00:00+00:00"}
        job.contacts_report = old
        s.add(job)
        s.commit()
    review = {"action": "rerun", "step": "contacts"}
    _run(graph, session_factory, job_id, review=review)
    hunter = steps.hunter_client
    assert hunter is not None and len(hunter.domains) == 2


@pytest.mark.parametrize(
    ("client", "status", "words"),
    [
        (None, "skipped", "No Hunter API key"),
        (FakeHunterClient(HunterQuotaReached(50, 50)), "quota_reached", "50/50"),
        (FakeHunterClient(HunterError("Hunter error 500")), "error", "500"),
    ],
)
def test_hunter_problems_never_fail_the_job(
    engine: Engine,
    graph: AgentGraph,
    steps: Steps,
    session_factory: SF,
    client: FakeHunterClient | None,
    status: str,
    words: str,
) -> None:
    steps.hunter_client = client
    job_id = _to_review(engine, graph, session_factory)
    job = _job(engine, job_id)
    assert job.status == S.REVIEW
    hunter = (job.contacts_report or {})["hunter"]
    assert hunter["status"] == status and words in hunter["message"]
    assert any(words in (m or "") for m in _messages(engine, job_id))
    # No HR email at all: the email draft is text only, for the user to address.
    email = _drafts(engine, job_id)[0]
    assert email.recipient is None and email.status == DraftStatus.TEXT


def test_no_hr_email_means_text_only_draft(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    steps.hunter_client = None
    job_id = _analyzed_job(engine, S.TAILORING, {**EXTRACT_EN, "contact_hints": []})
    assert _run(graph, session_factory, job_id) == RunOutcome.WAITING_FOR_REVIEW
    email = _drafts(engine, job_id)[0]
    assert email.recipient is None and email.status == DraftStatus.TEXT
    assert email.status_message is not None and "No HR email" in email.status_message
    assert steps.gmail_requests == []
    assert steps.outreach_inputs[0].hr is None


def test_n8n_down_leaves_draft_pending(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    steps.gmail_outcome = DraftOutcome.PENDING
    job_id = _to_review(engine, graph, session_factory)
    email = _drafts(engine, job_id)[0]
    assert email.status == DraftStatus.PENDING
    assert _job(engine, job_id).status == S.REVIEW  # never fails the job


def test_contacts_usage_limit_pauses_and_resumes(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _analyzed_job(engine, S.TAILORING, EXTRACT_EN)
    steps.contact_results.append(ClaudeUsageLimit("contacts", "limit reached"))
    assert _run(graph, session_factory, job_id) == RunOutcome.PAUSED
    assert _job(engine, job_id).status == S.CONTACTS
    assert _run(graph, session_factory, job_id) == RunOutcome.WAITING_FOR_REVIEW
    assert len(steps.tailor_inputs) == 1  # tailoring was not redone


def test_approve_moves_to_done(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _to_review(engine, graph, session_factory)
    assert _run(graph, session_factory, job_id, review={"action": "approve"}) == RunOutcome.FINISHED
    assert _job(engine, job_id).status == S.DONE
    assert len(steps.gmail_requests) == 1  # approving sends nothing and makes no new draft


@pytest.mark.parametrize(
    ("step", "tailors", "searches"),
    [("tailor", 2, 2), ("contacts", 1, 2)],
)
def test_rerun_from_review(
    engine: Engine,
    graph: AgentGraph,
    steps: Steps,
    session_factory: SF,
    step: str,
    tailors: int,
    searches: int,
) -> None:
    job_id = _to_review(engine, graph, session_factory)
    outcome = _run(graph, session_factory, job_id, review={"action": "rerun", "step": step})
    assert outcome == RunOutcome.WAITING_FOR_REVIEW
    assert _job(engine, job_id).status == S.REVIEW
    assert len(steps.tailor_inputs) == tailors
    assert len(steps.contact_inputs) == searches
    # The rerun replaced the contacts and drafts instead of adding to them.
    assert len([c for c in _contacts(engine, job_id) if c.kind == ContactKind.LINKEDIN]) == 1
    assert len(_drafts(engine, job_id)) == 2


def test_rerun_gap_analysis_waits_for_input_again(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _to_review(engine, graph, session_factory)
    review = {"action": "rerun", "step": "gap_analysis"}
    assert _run(graph, session_factory, job_id, review=review) == RunOutcome.WAITING_FOR_INPUT
    assert _job(engine, job_id).status == S.NEEDS_INPUT
    assert len(steps.gap_inputs) == 1


def test_approve_without_pending_run(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    """After a restart without checkpoints, the decision still applies."""
    job_id = _analyzed_job(engine, S.REVIEW, EXTRACT_EN)
    outcome = _run(graph, session_factory, job_id, review={"action": "approve"})
    assert outcome == RunOutcome.FINISHED
    assert _job(engine, job_id).status == S.DONE


def test_rerun_without_pending_run(
    engine: Engine, graph: AgentGraph, steps: Steps, session_factory: SF
) -> None:
    job_id = _analyzed_job(engine, S.REVIEW, EXTRACT_EN)
    review = {"action": "rerun", "step": "tailor"}
    assert _run(graph, session_factory, job_id, review=review) == RunOutcome.WAITING_FOR_REVIEW
    assert len(steps.tailor_inputs) == 1
    assert steps.fetched == []
