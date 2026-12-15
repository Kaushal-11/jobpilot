"""The CV editor: a job's tailored CV as fields, live checks, saving with a compile,
"rewrite this", the CV chat and the version history.

Edits change only this job's copy of the CV. The master CV and facts.yaml are never
written.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import Field
from sqlmodel import Session, SQLModel, col, select

from app.api.deps import JobDep, SessionDep
from app.cveditor import service
from app.cveditor.assist import ChatInputs, RewriteInputs, edits_json
from app.cveditor.checks import CheckReport, FieldCheck, check_draft, check_fields
from app.cveditor.fields import CvContent, read_content, set_field
from app.cveditor.service import CvEditorDeps, JobCv, NotEditableError
from app.llm.claude import ClaudeError, ClaudeUsageLimit
from app.models import CvMessage, CvSource, CvVersion, CvVersionRead, Job
from app.tools.latex.texdoc import TexDocument, TexEditError

router = APIRouter(prefix="/jobs/{job_id}/cv", tags=["cv editor"])


def cv_editor_deps() -> CvEditorDeps:
    """How the editor reaches the master CV, facts, LaTeX and Claude (tests override)."""
    return CvEditorDeps()


CvDepsDep = Annotated[CvEditorDeps, Depends(cv_editor_deps)]


class CvState(SQLModel):
    content: CvContent
    language: str
    version: CvVersionRead
    checks: CheckReport
    pdf: str | None  # file name in the job folder, for /jobs/{id}/files/{name}
    pages: int | None
    passed: bool


class SaveRequest(SQLModel):
    content: CvContent
    source: Literal["manual", "rewrite", "chat"] = "manual"
    note: str | None = Field(default=None, max_length=300)


class RewriteRequest(SQLModel):
    field: str
    instruction: str = Field(default="", max_length=500)
    content: CvContent


class RewriteOptionRead(SQLModel):
    text: str
    evidence: list[str]
    note: str
    check: FieldCheck


class RewriteResult(SQLModel):
    field: str
    options: list[RewriteOptionRead]


class ChatRequest(SQLModel):
    message: str = Field(min_length=1, max_length=2000)
    content: CvContent


class ChatMessageRead(SQLModel):
    id: int
    role: str
    text: str
    edits: list[dict[str, Any]]
    created_at: datetime


class EditStatus(SQLModel):
    status: Literal["applied", "dismissed"]


# ---------- helpers ----------


@contextmanager
def _errors() -> Iterator[None]:
    """Editor errors as HTTP answers the UI can show."""
    try:
        yield
    except NotEditableError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except TexEditError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unknown or locked field {exc}."
        ) from exc
    except ClaudeUsageLimit as exc:
        when = f" Resets {exc.resets_at}." if exc.resets_at else ""
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, f"Claude usage limit reached.{when}"
        ) from exc
    except ClaudeError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Claude failed: {exc}") from exc


def _open(job: Job, deps: CvEditorDeps) -> JobCv:
    with _errors():
        return service.open_cv(job, deps)


def _version_read(version: CvVersion) -> CvVersionRead:
    return CvVersionRead.model_validate(version, from_attributes=True)


def _state(session: Session, job: Job, cv: JobCv, deps: CvEditorDeps) -> CvState:
    version = service.ensure_history(session, job, cv)
    content = read_content(cv.current)
    report = job.tailor_report or {}
    pdf = report.get("pdf_path")
    return CvState(
        content=content,
        language=cv.language.value,
        version=_version_read(version),
        checks=check_draft(cv.current, content, service.check_context(session, job, cv, deps)),
        pdf=Path(pdf).name if pdf else None,
        pages=report.get("pages"),
        passed=bool(report.get("passed")),
    )


def _message(row: CvMessage) -> ChatMessageRead:
    assert row.id is not None
    return ChatMessageRead(
        id=row.id, role=row.role, text=row.text, edits=row.edits, created_at=row.created_at
    )


def _chat(session: Session, job_id: int) -> list[CvMessage]:
    return list(
        session.exec(
            select(CvMessage).where(CvMessage.job_id == job_id).order_by(col(CvMessage.id))
        ).all()
    )


# ---------- the CV ----------


@router.get("")
def get_cv(job: JobDep, session: SessionDep, deps: CvDepsDep) -> CvState:
    cv = _open(job, deps)
    with _errors():
        return _state(session, job, cv, deps)


@router.post("/check")
def check_cv(content: CvContent, job: JobDep, session: SessionDep, deps: CvDepsDep) -> CheckReport:
    """Every rule check on an unsaved draft."""
    cv = _open(job, deps)
    with _errors():
        return check_draft(cv.current, content, service.check_context(session, job, cv, deps))


@router.put("")
def save_cv(data: SaveRequest, job: JobDep, session: SessionDep, deps: CvDepsDep) -> CvState:
    """Save the draft as a new version and compile it. Problems are reported, not refused,
    so a half-done edit is never lost."""
    cv = _open(job, deps)
    with _errors():
        service.save_content(
            session, job, cv, data.content, source=CvSource(data.source), note=data.note, deps=deps
        )
        return _state(session, job, service.open_cv(job, deps), deps)


# ---------- rewrite this ----------


@router.post("/rewrite")
def rewrite(
    data: RewriteRequest, job: JobDep, session: SessionDep, deps: CvDepsDep
) -> RewriteResult:
    cv = _open(job, deps)
    with _errors():
        ctx = service.assist_context(session, job, cv, data.content, deps)
        set_field(data.content, data.field, "")  # KeyError for locked or unknown fields
        result = deps.rewrite(RewriteInputs(ctx, data.field, data.instruction))
        checker = service.check_context(session, job, cv, deps)
        options = [
            RewriteOptionRead(
                text=o.text,
                evidence=o.evidence,
                note=o.note,
                check=check_fields(set_field(data.content, data.field, o.text), checker)[
                    data.field
                ],
            )
            for o in result.options
        ]
    return RewriteResult(field=data.field, options=options)


# ---------- CV chat ----------


@router.get("/chat")
def get_chat(job: JobDep, session: SessionDep) -> list[ChatMessageRead]:
    assert job.id is not None
    return [_message(m) for m in _chat(session, job.id)]


@router.post("/chat")
def send_chat(
    data: ChatRequest, job: JobDep, session: SessionDep, deps: CvDepsDep
) -> ChatMessageRead:
    """Ask for changes in words. The answer proposes edits; nothing is applied here."""
    assert job.id is not None
    cv = _open(job, deps)
    history = tuple((m.role, m.text) for m in _chat(session, job.id))
    with _errors():
        ctx = service.assist_context(session, job, cv, data.content, deps)
        reply = deps.chat(ChatInputs(ctx, history, data.message))
    session.add(CvMessage(job_id=job.id, role="user", text=data.message.strip()))
    answer = CvMessage(
        job_id=job.id, role="assistant", text=reply.reply, edits=edits_json(reply.edits)
    )
    session.add(answer)
    session.commit()
    session.refresh(answer)
    return _message(answer)


@router.patch("/chat/{message_id}/edits/{index}")
def mark_edit(
    message_id: int, index: int, data: EditStatus, job: JobDep, session: SessionDep
) -> ChatMessageRead:
    """Remember that a proposed edit was applied to the draft or dismissed."""
    row = session.get(CvMessage, message_id)
    if row is None or row.job_id != job.id or not 0 <= index < len(row.edits):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such proposed edit.")
    edits = [dict(e) for e in row.edits]
    edits[index]["status"] = data.status
    row.edits = edits
    session.add(row)
    session.commit()
    session.refresh(row)
    return _message(row)


@router.delete("/chat", status_code=status.HTTP_204_NO_CONTENT)
def clear_chat(job: JobDep, session: SessionDep) -> None:
    assert job.id is not None
    for row in _chat(session, job.id):
        session.delete(row)
    session.commit()


# ---------- versions ----------


@router.get("/versions")
def list_versions(job: JobDep, session: SessionDep, deps: CvDepsDep) -> list[CvVersionRead]:
    assert job.id is not None
    if (job.tailor_report or {}).get("tex_path") and not deps.is_running(job.id):
        with _errors():
            service.ensure_history(session, job, service.open_cv(job, deps))
    return [_version_read(v) for v in reversed(service.versions(session, job.id))]


@router.get("/versions/{number}/diff")
def version_diff(
    number: int,
    job: JobDep,
    session: SessionDep,
    deps: CvDepsDep,
    against: Annotated[str, Query(pattern=r"^(master|previous|\d+)$")] = "previous",
) -> list[dict[str, Any]]:
    """Word diff of version `number` against the master, the version before, or another."""
    assert job.id is not None
    new = service.get_version(session, job.id, number)
    if new is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No version {number}.")
    if against == "master":
        cv = _open(job, deps)
        old_tex = cv.master.source
    else:
        other = number - 1 if against == "previous" else int(against)
        old = service.get_version(session, job.id, other)
        if old is None:
            return service.diff_json(TexDocument(new.tex), TexDocument(new.tex))
        old_tex = old.tex
    with _errors():
        return service.diff_json(TexDocument(old_tex), TexDocument(new.tex))


@router.post("/versions/{number}/restore")
def restore_version(number: int, job: JobDep, session: SessionDep, deps: CvDepsDep) -> CvState:
    cv = _open(job, deps)
    with _errors():
        try:
            service.restore(session, job, cv, number, deps)
        except KeyError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"No version {number}.") from exc
        return _state(session, job, service.open_cv(job, deps), deps)
