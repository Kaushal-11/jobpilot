"""Agent endpoints (run, jd, continue, approve, rerun) and drafts. The runner is a recorder."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session

from app.agent import runner
from app.api import drafts as drafts_api
from app.models import Answer, Draft, DraftKind, DraftStatus, Job, JobStatus
from app.tools.gmail_bridge import DraftOutcome, DraftResult, GmailDraftRequest
from tests.jd_samples import JD_EN

S = JobStatus


continued: list[tuple[int, str | None]] = []
reviewed: list[tuple[int, dict[str, str]]] = []


@pytest.fixture
def runs(monkeypatch: pytest.MonkeyPatch, engine: Engine) -> Iterator[list[tuple[int, str | None]]]:
    """Record runs instead of starting the agent; release claims like the real one."""
    calls: list[tuple[int, str | None]] = []

    def fake_run(
        job_id: int,
        jd_text: str | None = None,
        *,
        input_done: bool = False,
        note: str | None = None,
        review: dict[str, str] | None = None,
    ) -> runner.RunOutcome:
        calls.append((job_id, jd_text))
        if input_done:
            continued.append((job_id, note))
        if review is not None:
            reviewed.append((job_id, review))
        return runner.RunOutcome.FINISHED

    monkeypatch.setattr(runner, "run_job", fake_run)
    # Even the crash handler must never reach data/jobpilot.db.
    monkeypatch.setattr(runner, "_default_session", lambda: Session(engine))
    continued.clear()
    reviewed.clear()
    yield calls
    runner._running.clear()
    continued.clear()
    reviewed.clear()


def _set_status(session: Session, job: Job, status: JobStatus) -> None:
    job.status = status
    session.add(job)
    session.commit()


@pytest.mark.parametrize(
    "status", [S.NEW, S.FETCHING, S.ANALYZING, S.TAILORING, S.CONTACTS, S.ERROR]
)
def test_run_starts_agent(
    client: TestClient,
    session: Session,
    job: Job,
    runs: list[tuple[int, str | None]],
    status: JobStatus,
) -> None:
    _set_status(session, job, status)
    res = client.post(f"/api/jobs/{job.id}/run")
    assert res.status_code == 202
    assert res.json()["job_id"] == job.id
    assert runs == [(job.id, None)]
    assert not runner.is_running(job.id or 0)  # released after the background task


@pytest.mark.parametrize("status", [S.NEEDS_JD, S.NEEDS_INPUT, S.REVIEW, S.DONE, S.SKIPPED])
def test_run_refused_from_other_statuses(
    client: TestClient,
    session: Session,
    job: Job,
    runs: list[tuple[int, str | None]],
    status: JobStatus,
) -> None:
    _set_status(session, job, status)
    res = client.post(f"/api/jobs/{job.id}/run")
    assert res.status_code == 409
    assert runs == []
    if status == S.NEEDS_JD:
        assert "Paste the JD" in res.json()["detail"]


def test_run_refused_while_running(
    client: TestClient, job: Job, runs: list[tuple[int, str | None]]
) -> None:
    assert job.id is not None
    assert runner.try_claim(job.id)
    res = client.post(f"/api/jobs/{job.id}/run")
    assert res.status_code == 409
    assert "already running" in res.json()["detail"]
    assert runs == []


def test_run_unknown_job_is_404(client: TestClient, runs: list[tuple[int, str | None]]) -> None:
    assert client.post("/api/jobs/9999/run").status_code == 404


def test_paste_jd_resumes_with_text(
    client: TestClient, session: Session, job: Job, runs: list[tuple[int, str | None]]
) -> None:
    _set_status(session, job, S.NEEDS_JD)
    res = client.post(f"/api/jobs/{job.id}/jd", json={"jd_text": f"  {JD_EN}  "})
    assert res.status_code == 202
    assert runs == [(job.id, JD_EN.strip())]


def test_paste_jd_only_in_needs_jd(
    client: TestClient, job: Job, runs: list[tuple[int, str | None]]
) -> None:
    res = client.post(f"/api/jobs/{job.id}/jd", json={"jd_text": JD_EN})
    assert res.status_code == 409
    assert runs == []


def test_paste_jd_too_short_is_422(
    client: TestClient, session: Session, job: Job, runs: list[tuple[int, str | None]]
) -> None:
    _set_status(session, job, S.NEEDS_JD)
    res = client.post(f"/api/jobs/{job.id}/jd", json={"jd_text": "hiring"})
    assert res.status_code == 422
    assert runs == []


def test_job_read_includes_extract(client: TestClient, session: Session, job: Job) -> None:
    job.jd_extract = {"company": "Lumora Audio GmbH", "required_skills": ["Python"]}
    session.add(job)
    session.commit()
    body = client.get(f"/api/jobs/{job.id}").json()
    assert body["jd_extract"]["company"] == "Lumora Audio GmbH"


def test_crash_marks_job_as_error(
    session: Session, job: Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import Engine

    engine = session.get_bind()
    assert isinstance(engine, Engine)
    monkeypatch.setattr(runner, "_default_session", lambda: Session(engine))

    def boom(job_id: int, jd_text: str | None = None, **_: object) -> runner.RunOutcome:
        raise RuntimeError("kaboom")

    monkeypatch.setattr(runner, "run_job", boom)
    assert job.id is not None
    assert runner.try_claim(job.id)
    runner.run_claimed(job.id)

    session.refresh(job)
    assert job.status == S.ERROR
    assert job.error_message is not None and "kaboom" in job.error_message
    assert not runner.is_running(job.id)


# ---------- continue after needs_input ----------


def _question(session: Session, job: Job, answer: str | None) -> None:
    assert job.id is not None
    session.add(
        Answer(job_id=job.id, question="Used ONNX?", why="preferred", skill="ONNX", answer=answer)
    )
    session.commit()


def test_continue_resumes_when_all_answered(
    client: TestClient, session: Session, job: Job, runs: list[tuple[int, str | None]]
) -> None:
    _set_status(session, job, S.NEEDS_INPUT)
    _question(session, job, "No, never used it.")
    res = client.post(f"/api/jobs/{job.id}/continue", json={"note": "  speech roles first "})
    assert res.status_code == 202
    assert continued == [(job.id, "speech roles first")]


def test_continue_blocked_by_open_question(
    client: TestClient, session: Session, job: Job, runs: list[tuple[int, str | None]]
) -> None:
    _set_status(session, job, S.NEEDS_INPUT)
    _question(session, job, None)
    res = client.post(f"/api/jobs/{job.id}/continue", json={})
    assert res.status_code == 409
    assert "1 question(s) still unanswered" in res.json()["detail"]
    assert runs == []


def test_continue_with_no_questions_is_allowed(
    client: TestClient, session: Session, job: Job, runs: list[tuple[int, str | None]]
) -> None:
    _set_status(session, job, S.NEEDS_INPUT)
    assert client.post(f"/api/jobs/{job.id}/continue", json={}).status_code == 202
    assert continued == [(job.id, None)]


def test_continue_only_from_needs_input(
    client: TestClient, job: Job, runs: list[tuple[int, str | None]]
) -> None:
    res = client.post(f"/api/jobs/{job.id}/continue", json={})
    assert res.status_code == 409
    assert runs == []


def test_question_cards_show_why_and_skill(client: TestClient, session: Session, job: Job) -> None:
    _question(session, job, None)
    body = client.get(f"/api/jobs/{job.id}/answers").json()
    assert body[0]["why"] == "preferred"
    assert body[0]["skill"] == "ONNX"


# ---------- review: approve and rerun ----------


def test_approve_from_review(
    client: TestClient, session: Session, job: Job, runs: list[tuple[int, str | None]]
) -> None:
    _set_status(session, job, S.REVIEW)
    res = client.post(f"/api/jobs/{job.id}/approve")
    assert res.status_code == 202
    assert reviewed == [(job.id, {"action": "approve"})]


@pytest.mark.parametrize("step", ["gap_analysis", "tailor", "contacts"])
def test_rerun_from_review(
    client: TestClient,
    session: Session,
    job: Job,
    runs: list[tuple[int, str | None]],
    step: str,
) -> None:
    _set_status(session, job, S.REVIEW)
    res = client.post(f"/api/jobs/{job.id}/rerun", json={"step": step})
    assert res.status_code == 202
    assert reviewed == [(job.id, {"action": "rerun", "step": step})]


def test_rerun_unknown_step_is_422(
    client: TestClient, session: Session, job: Job, runs: list[tuple[int, str | None]]
) -> None:
    _set_status(session, job, S.REVIEW)
    res = client.post(f"/api/jobs/{job.id}/rerun", json={"step": "intake"})
    assert res.status_code == 422
    assert reviewed == []


@pytest.mark.parametrize("path", ["approve", "rerun"])
def test_review_actions_only_in_review(
    client: TestClient, job: Job, runs: list[tuple[int, str | None]], path: str
) -> None:
    res = client.post(f"/api/jobs/{job.id}/{path}", json={"step": "tailor"})
    assert res.status_code == 409
    assert reviewed == []


# ---------- drafts ----------


def _add_drafts(session: Session, job: Job, pdf: Path | None) -> tuple[int, int]:
    assert job.id is not None
    job.tailor_report = {"pdf_path": str(pdf)} if pdf else {}
    email = Draft(
        job_id=job.id,
        kind=DraftKind.EMAIL,
        recipient="jana@lumora-audio.example",
        subject="Application",
        body="Dear Ms Weber",
        status=DraftStatus.PENDING,
    )
    note = Draft(
        job_id=job.id,
        kind=DraftKind.LINKEDIN_NOTE,
        recipient="https://www.linkedin.com/in/x",
        body="Hi",
    )
    session.add_all([job, email, note])
    session.commit()
    assert email.id is not None and note.id is not None
    return email.id, note.id


def test_list_and_edit_drafts(client: TestClient, session: Session, job: Job) -> None:
    email_id, _ = _add_drafts(session, job, None)
    body = client.get(f"/api/jobs/{job.id}/drafts").json()
    assert [d["kind"] for d in body] == ["email", "linkedin_note"]

    res = client.patch(f"/api/drafts/{email_id}", json={"body": "Dear Ms Weber, edited."})
    assert res.status_code == 200
    assert res.json()["body"] == "Dear Ms Weber, edited."
    assert client.patch("/api/drafts/999", json={"body": "x"}).status_code == 404


def test_create_gmail_draft_again(
    client: TestClient,
    session: Session,
    job: Job,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pdf = tmp_path / "cv.pdf"
    pdf.write_bytes(b"%PDF-fake")
    email_id, note_id = _add_drafts(session, job, pdf)
    sent: list[GmailDraftRequest] = []

    def fake_create(request: GmailDraftRequest, **_: object) -> DraftResult:
        sent.append(request)
        return DraftResult(DraftOutcome.CREATED, draft_id="r-9")

    monkeypatch.setattr(drafts_api, "create_gmail_draft_from_settings", fake_create)
    res = client.post(f"/api/drafts/{email_id}/gmail")
    assert res.status_code == 200
    assert res.json()["status"] == "created" and res.json()["gmail_draft_id"] == "r-9"
    assert sent[0].to == "jana@lumora-audio.example" and sent[0].attachment_path == pdf

    assert client.post(f"/api/drafts/{note_id}/gmail").status_code == 409


def test_gmail_draft_needs_pdf(client: TestClient, session: Session, job: Job) -> None:
    email_id, _ = _add_drafts(session, job, None)
    res = client.post(f"/api/drafts/{email_id}/gmail")
    assert res.status_code == 409
    assert "PDF" in res.json()["detail"]


def test_draft_recipient_can_be_added(client: TestClient, session: Session, job: Job) -> None:
    email_id, _ = _add_drafts(session, job, None)
    res = client.patch(f"/api/drafts/{email_id}", json={"recipient": "hr@lumora-audio.example"})
    assert res.status_code == 200 and res.json()["recipient"] == "hr@lumora-audio.example"
    assert client.patch(f"/api/drafts/{email_id}", json={"recipient": "nope"}).status_code == 422


def test_cover_letter_can_be_edited(client: TestClient, job: Job) -> None:
    res = client.patch(f"/api/jobs/{job.id}", json={"cover_letter": "Dear team, edited."})
    assert res.status_code == 200 and res.json()["cover_letter"] == "Dear team, edited."
