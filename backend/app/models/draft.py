"""Outreach drafts: the cold email to HR and LinkedIn notes. Never sent by the app."""

import re
from datetime import datetime
from enum import StrEnum

from pydantic import field_validator
from sqlmodel import Field, SQLModel

from app.models._common import UTCDateTime, utcnow

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class DraftKind(StrEnum):
    EMAIL = "email"
    LINKEDIN_NOTE = "linkedin_note"


class DraftStatus(StrEnum):
    TEXT = "text"  # text only (LinkedIn notes, or an email without a verified address)
    PENDING = "pending"  # Gmail draft not created yet (n8n not reachable)
    CREATED = "created"  # Gmail draft exists; the user sends it
    FAILED = "failed"


class Draft(SQLModel, table=True):
    __tablename__ = "drafts"

    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="jobs.id", index=True, ondelete="CASCADE")
    contact_id: int | None = Field(default=None, foreign_key="contacts.id", ondelete="SET NULL")
    kind: DraftKind
    recipient: str | None = Field(default=None, max_length=2000)
    subject: str | None = Field(default=None, max_length=300)
    body: str
    status: DraftStatus = DraftStatus.TEXT
    status_message: str | None = None
    gmail_draft_id: str | None = Field(default=None, max_length=200)
    created_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)
    updated_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)


class DraftUpdate(SQLModel):
    subject: str | None = Field(default=None, max_length=300)
    body: str | None = Field(default=None, min_length=1)
    # For an email draft without a found address, the user adds one.
    recipient: str | None = Field(default=None, max_length=320)

    @field_validator("recipient")
    @classmethod
    def _email(cls, value: str | None) -> str | None:
        if value is not None and not _EMAIL.match(value.strip()):
            raise ValueError("recipient must be an email address")
        return value.strip() if value else value


class DraftRead(SQLModel):
    id: int
    job_id: int
    contact_id: int | None
    kind: DraftKind
    recipient: str | None
    subject: str | None
    body: str
    status: DraftStatus
    status_message: str | None
    gmail_draft_id: str | None
    created_at: datetime
    updated_at: datetime
