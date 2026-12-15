"""The CV editor's history: every saved version of a job's CV, and the CV chat."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON
from sqlmodel import Field, SQLModel

from app.models._common import UTCDateTime, utcnow


class CvSource(StrEnum):
    AGENT = "agent"  # written by the tailoring step (or changed outside the editor)
    MANUAL = "manual"  # the user's own edits
    REWRITE = "rewrite"  # a "rewrite this" option he picked
    CHAT = "chat"  # edits proposed in the CV chat that he applied
    RESTORE = "restore"  # an older version brought back


class CvVersion(SQLModel, table=True):
    __tablename__ = "cv_versions"

    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="jobs.id", index=True, ondelete="CASCADE")
    number: int = Field(ge=1)
    source: CvSource
    note: str | None = Field(default=None, max_length=300)
    tex: str  # the whole content file, so any version can be restored or compared
    pages: int | None = None
    passed: bool = False
    problems: list[str] = Field(default_factory=list, sa_type=JSON)
    created_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)


class CvVersionRead(SQLModel):
    number: int
    source: CvSource
    note: str | None
    pages: int | None
    passed: bool
    problems: list[str]
    created_at: datetime


class CvMessage(SQLModel, table=True):
    __tablename__ = "cv_messages"

    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="jobs.id", index=True, ondelete="CASCADE")
    role: str = Field(max_length=10)  # "user" or "assistant"
    text: str
    # For assistant messages: the proposed edits, each with its field, text and status.
    edits: list[dict[str, Any]] = Field(default_factory=list, sa_type=JSON)
    created_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)
