"""Event stream (SSE) and file endpoints for the frontend."""

import asyncio
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session

from app.api import files as files_api
from app.api import stream as stream_api
from app.models import Job, JobStatus
from app.services.status import transition_job
from app.tools.latex.compile import CompileResult


@pytest.fixture
def factory(engine: Engine) -> Callable[[], Session]:
    return lambda: Session(engine)


def _events(session: Session, job: Job) -> None:
    transition_job(session, job, JobStatus.FETCHING, step="intake", message="Fetching.")
    transition_job(session, job, JobStatus.NEEDS_JD, step="intake", message="Login wall.")


def _collect(factory: Callable[[], Session], after: int, job_id: int | None) -> list[str]:
    async def run() -> list[str]:
        return [
            chunk async for chunk in stream_api.event_stream(factory, after, job_id, lifetime_s=0)
        ]

    return asyncio.run(run())


def _payloads(chunks: list[str]) -> list[dict[str, object]]:
    out = []
    for chunk in chunks:
        lines = dict(line.split(": ", 1) for line in chunk.strip().splitlines() if ": " in line)
        if lines.get("event") == "job_event":
            out.append(json.loads(lines["data"]))
    return out


def test_stream_sends_events_after_id(
    session: Session, job: Job, factory: Callable[[], Session]
) -> None:
    _events(session, job)
    chunks = _collect(factory, 0, None)
    assert chunks[0] == "retry: 2000\n\n"
    events = _payloads(chunks)
    assert [e["to_status"] for e in events] == ["new", "fetching", "needs_jd"]
    assert chunks[1].startswith(f"id: {events[0]['id']}\nevent: job_event\n")

    first = int(str(events[1]["id"]))
    assert [e["to_status"] for e in _payloads(_collect(factory, first, None))] == ["needs_jd"]


def test_stream_filters_by_job(session: Session, job: Job, factory: Callable[[], Session]) -> None:
    _events(session, job)
    assert job.id is not None
    assert len(_payloads(_collect(factory, 0, job.id))) == 3
    assert _payloads(_collect(factory, 0, job.id + 1)) == []


def test_latest_event_id(session: Session, job: Job, factory: Callable[[], Session]) -> None:
    assert stream_api.latest_event_id(factory) == 1  # the job's "new" event
    _events(session, job)
    assert stream_api.latest_event_id(factory) == 3


def test_stream_endpoint_resumes_from_last_event_id(
    client: TestClient, session: Session, job: Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    _events(session, job)
    monkeypatch.setattr(stream_api, "STREAM_LIFETIME_S", 0)
    with client.stream("GET", "/api/stream", headers={"Last-Event-ID": "2"}) as res:
        assert res.headers["content-type"].startswith("text/event-stream")
        body = "".join(res.iter_text())
    assert [e["to_status"] for e in _payloads(body.split("\n\n"))] == ["needs_jd"]


def test_stream_endpoint_starts_at_now(
    client: TestClient, session: Session, job: Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    _events(session, job)
    monkeypatch.setattr(stream_api, "STREAM_LIFETIME_S", 0)
    with client.stream("GET", "/api/stream") as res:
        body = "".join(res.iter_text())
    assert "job_event" not in body


# ---------- files ----------


@pytest.fixture
def job_folder(session: Session, job: Job, tmp_path: Path) -> Path:
    folder = tmp_path / "1_lumora"
    folder.mkdir()
    (folder / "Alex_Example_CV.pdf").write_bytes(b"%PDF-fake")
    (folder / "email.md").write_bytes(b"To: x\n")
    (folder / "Alex_Example_CV.log").write_text("log", encoding="utf-8")
    (tmp_path / "secret.md").write_text("outside", encoding="utf-8")
    job.output_dir = str(folder)
    session.add(job)
    session.commit()
    return folder


def test_list_and_get_files(client: TestClient, job: Job, job_folder: Path) -> None:
    assert client.get(f"/api/jobs/{job.id}/files").json() == [
        "Alex_Example_CV.pdf",
        "email.md",
    ]
    res = client.get(f"/api/jobs/{job.id}/files/Alex_Example_CV.pdf")
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["content-disposition"].startswith("inline")
    assert res.content == b"%PDF-fake"
    assert client.get(f"/api/jobs/{job.id}/files/email.md").text == "To: x\n"


@pytest.mark.parametrize("name", ["Alex_Example_CV.log", "..%2Fsecret.md", "missing.pdf", ".env"])
def test_files_outside_or_unlisted_are_404(
    client: TestClient, job: Job, job_folder: Path, name: str
) -> None:
    assert client.get(f"/api/jobs/{job.id}/files/{name}").status_code == 404


def test_safe_file_rejects_traversal(job_folder: Path) -> None:
    assert files_api.safe_file(job_folder, "../secret.md") is None
    assert files_api.safe_file(job_folder, "email.md") == (job_folder / "email.md").resolve()


def test_no_output_folder_yet(client: TestClient, job: Job) -> None:
    assert client.get(f"/api/jobs/{job.id}/files").json() == []
    assert client.get(f"/api/jobs/{job.id}/files/cv.pdf").status_code == 404


def test_master_preview_compiles_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "db_path", tmp_path / "data" / "jobpilot.db")
    calls: list[Path] = []

    def fake_compile(tex: Path, **_: object) -> CompileResult:
        calls.append(tex)
        pdf = tex.with_suffix(".pdf")
        pdf.write_bytes(b"%PDF-master")
        return CompileResult(ok=True, pdf_path=pdf, pages=1, log_path=None, duration_s=0.1)

    first = files_api.master_preview("de", compile_fn=fake_compile)
    assert first.name == "Alex_Example_Lebenslauf.pdf"
    assert first.is_relative_to(tmp_path)
    assert files_api.master_preview("de", compile_fn=fake_compile) == first
    assert len(calls) == 1
