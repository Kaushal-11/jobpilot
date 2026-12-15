"""Outreach drafts: list, edit, and (re)create the Gmail draft. Never sends anything."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, status
from sqlmodel import col, select

from app.api.deps import JobDep, SessionDep
from app.models import Draft, DraftKind, DraftRead, DraftStatus, DraftUpdate, Job
from app.models._common import utcnow
from app.tools.gmail_bridge import (
    DraftOutcome,
    GmailDraftRequest,
    create_gmail_draft_from_settings,
)

router = APIRouter(tags=["drafts"])

_STATUS = {
    DraftOutcome.CREATED: DraftStatus.CREATED,
    DraftOutcome.PENDING: DraftStatus.PENDING,
    DraftOutcome.FAILED: DraftStatus.FAILED,
}


def _draft_or_404(draft_id: int, session: SessionDep) -> Draft:
    draft = session.get(Draft, draft_id)
    if draft is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Draft {draft_id} not found.")
    return draft


@router.get("/jobs/{job_id}/drafts")
def list_drafts(job: JobDep, session: SessionDep) -> list[DraftRead]:
    drafts = session.exec(select(Draft).where(Draft.job_id == job.id).order_by(col(Draft.id))).all()
    return [DraftRead.model_validate(d) for d in drafts]


@router.patch("/drafts/{draft_id}")
def edit_draft(draft_id: int, data: DraftUpdate, session: SessionDep) -> DraftRead:
    """The user's own edits. A created Gmail draft is not changed; create it again."""
    draft = _draft_or_404(draft_id, session)
    draft.sqlmodel_update(data.model_dump(exclude_unset=True))
    draft.updated_at = utcnow()
    session.add(draft)
    session.commit()
    session.refresh(draft)
    return DraftRead.model_validate(draft)


@router.post("/drafts/{draft_id}/gmail")
def create_gmail(draft_id: int, session: SessionDep) -> DraftRead:
    """Create (or create again) the Gmail draft for an email, with the CV PDF attached."""
    draft = _draft_or_404(draft_id, session)
    if draft.kind != DraftKind.EMAIL:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only email drafts go to Gmail.")
    if not draft.recipient or "@" not in draft.recipient:
        raise HTTPException(status.HTTP_409_CONFLICT, "Add a recipient email first.")
    job = session.get(Job, draft.job_id)
    pdf = (job.tailor_report or {}).get("pdf_path") if job else None
    if not pdf:
        raise HTTPException(status.HTTP_409_CONFLICT, "The job has no tailored CV PDF yet.")

    result = create_gmail_draft_from_settings(
        GmailDraftRequest(draft.recipient, draft.subject or "", draft.body, Path(pdf))
    )
    draft.status = _STATUS[result.outcome]
    draft.gmail_draft_id = result.draft_id
    draft.status_message = result.message or "Gmail draft created. Not sent."
    draft.updated_at = utcnow()
    session.add(draft)
    session.commit()
    session.refresh(draft)
    return DraftRead.model_validate(draft)
