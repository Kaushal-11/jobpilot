"""People to contact about a job: a verified HR email or public LinkedIn profiles."""

from datetime import datetime
from enum import StrEnum

from pydantic import model_validator
from sqlmodel import Field, SQLModel

from app.models._common import UTCDateTime, utcnow


class ContactKind(StrEnum):
    HR_EMAIL = "hr_email"
    LINKEDIN = "linkedin"


class ContactBase(SQLModel):
    kind: ContactKind
    name: str | None = Field(default=None, max_length=200)
    title: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    linkedin_url: str | None = Field(default=None, max_length=2000)
    reason: str | None = None
    source_url: str | None = Field(default=None, max_length=2000)
    verified: bool = False


class Contact(ContactBase, table=True):
    __tablename__ = "contacts"

    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="jobs.id", index=True, ondelete="CASCADE")
    created_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)


class ContactCreate(ContactBase):
    @model_validator(mode="after")
    def _has_channel(self) -> "ContactCreate":
        if self.kind is ContactKind.HR_EMAIL and not self.email:
            raise ValueError("An hr_email contact needs 'email'.")
        if self.kind is ContactKind.LINKEDIN and not self.linkedin_url:
            raise ValueError("A linkedin contact needs 'linkedin_url'.")
        return self


class ContactRead(ContactBase):
    id: int
    job_id: int
    created_at: datetime
