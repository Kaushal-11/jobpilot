"""Jobs and their status history."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import model_validator
from sqlalchemy import JSON
from sqlmodel import Field, SQLModel

from app.models._common import UTCDateTime, utcnow


class JobStatus(StrEnum):
    NEW = "new"
    FETCHING = "fetching"
    NEEDS_JD = "needs_jd"
    ANALYZING = "analyzing"
    NEEDS_INPUT = "needs_input"
    TAILORING = "tailoring"
    CONTACTS = "contacts"
    REVIEW = "review"
    DONE = "done"
    SKIPPED = "skipped"
    ERROR = "error"


class JobSource(StrEnum):
    LINK = "link"
    TEXT = "text"
    GMAIL = "gmail"
    WATCHLIST = "watchlist"
    ARBEITSAGENTUR = "arbeitsagentur"


class Language(StrEnum):
    EN = "en"
    DE = "de"


class JobBase(SQLModel):
    company: str | None = Field(default=None, max_length=200)
    role: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    language: Language | None = None
    cover_letter_required: bool | None = None
    match_score: int | None = Field(default=None, ge=0, le=100)
    priority: int | None = Field(default=None, ge=1, le=10)  # the user's own, 1 to 10


class Job(JobBase, table=True):
    __tablename__ = "jobs"

    id: int | None = Field(default=None, primary_key=True)
    url: str | None = Field(default=None, unique=True, index=True, max_length=2000)
    jd_text: str | None = None
    # Output of the extract step (app.agent.schemas.JobExtract), stored as JSON.
    jd_extract: dict[str, Any] | None = Field(default=None, sa_type=JSON)
    # Output of gap analysis (app.agent.gap.StoredGapReport), stored as JSON.
    gap_report: dict[str, Any] | None = Field(default=None, sa_type=JSON)
    # Tailoring result (app.agent.tailor_run.TailorResult.report), stored as JSON.
    tailor_report: dict[str, Any] | None = Field(default=None, sa_type=JSON)
    # Cover letter as Markdown, only when the JD asks for one.
    cover_letter: str | None = None
    # Contacts step summary: company domain and its source, Hunter outcome and quota.
    contacts_report: dict[str, Any] | None = Field(default=None, sa_type=JSON)
    # What the alert email or search listed before the page was read: provider, job type
    # details ("Teilzeit", "For students"), salary, a snippet, whether the title was cut.
    listing: dict[str, Any] | None = Field(default=None, sa_type=JSON)
    # The filter's decision (app.filter.run): verdict in/out, by rules or claude, fit score,
    # job type and reason. None until the job was filtered (or for jobs the user added).
    fit: dict[str, Any] | None = Field(default=None, sa_type=JSON)
    source: JobSource = Field(default=JobSource.LINK)
    status: JobStatus = Field(default=JobStatus.NEW, index=True)
    error_message: str | None = None
    output_dir: str | None = None
    created_at: datetime = Field(default_factory=utcnow, index=True, sa_type=UTCDateTime)
    updated_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)


class JobCreate(SQLModel):
    """A job is created from exactly one of: a link, or pasted JD text."""

    url: str | None = Field(default=None, max_length=2000)
    jd_text: str | None = None
    source: JobSource | None = None

    @model_validator(mode="after")
    def _exactly_one_input(self) -> "JobCreate":
        self.url = self.url.strip() if self.url and self.url.strip() else None
        self.jd_text = self.jd_text.strip() if self.jd_text and self.jd_text.strip() else None
        if (self.url is None) == (self.jd_text is None):
            raise ValueError("Provide exactly one of 'url' or 'jd_text'.")
        if self.url is not None and not self.url.startswith(("http://", "https://")):
            raise ValueError("'url' must start with http:// or https://.")
        return self


class JobUpdate(JobBase):
    """Editable job fields. Status is changed only through the transition endpoint."""

    jd_text: str | None = None
    error_message: str | None = None
    output_dir: str | None = None
    cover_letter: str | None = None  # the user's own edits to the generated letter


class JobRead(JobBase):
    id: int
    url: str | None
    jd_text: str | None
    jd_extract: dict[str, Any] | None
    gap_report: dict[str, Any] | None
    tailor_report: dict[str, Any] | None
    cover_letter: str | None
    contacts_report: dict[str, Any] | None
    listing: dict[str, Any] | None = None
    fit: dict[str, Any] | None = None
    source: JobSource
    status: JobStatus
    error_message: str | None
    output_dir: str | None
    created_at: datetime
    updated_at: datetime


class JobEvent(SQLModel, table=True):
    __tablename__ = "job_events"

    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="jobs.id", index=True, ondelete="CASCADE")
    from_status: JobStatus | None = None
    to_status: JobStatus
    step: str | None = Field(default=None, max_length=100)
    message: str | None = None
    created_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)


class JobEventRead(SQLModel):
    id: int
    job_id: int
    from_status: JobStatus | None
    to_status: JobStatus
    step: str | None
    message: str | None
    created_at: datetime


class TransitionRequest(SQLModel):
    to_status: JobStatus
    step: str | None = Field(default=None, max_length=100)
    message: str | None = None


class IngestRequest(SQLModel):
    urls: list[str] = Field(min_length=1, max_length=200)
    source: JobSource = JobSource.GMAIL


class IngestResult(SQLModel):
    created: list[int]
    skipped: list[str]


class EmailIngest(SQLModel):
    """One job alert email, as n8n reads it from Gmail."""

    message_id: str = Field(min_length=1, max_length=200)
    subject: str | None = Field(default=None, max_length=1000)
    sender: str | None = Field(default=None, max_length=500)
    html: str | None = Field(default=None, max_length=2_000_000)
    text: str | None = Field(default=None, max_length=2_000_000)


class EmailIngestResult(IngestResult):
    message_id: str
    found: list[str]
    ignored_links: int
    # StepStone tracking links whose job address was read / could not be read.
    resolved_links: int = 0
    unresolved_links: int = 0
    # New jobs whose alert title is not a target role (added as skipped).
    not_target: int = 0


class JdPaste(SQLModel):
    """JD text pasted by the user when the job page could not be fetched."""

    jd_text: str = Field(min_length=50, max_length=100_000)


class ContinueRequest(SQLModel):
    """The user has answered the questions and reviewed the gap report."""

    note: str | None = Field(default=None, max_length=2000)


class RerunStep(StrEnum):
    GAP_ANALYSIS = "gap_analysis"
    TAILOR = "tailor"
    CONTACTS = "contacts"


class RerunRequest(SQLModel):
    """From review: run one step again (and everything after it)."""

    step: RerunStep


class RunStarted(SQLModel):
    job_id: int
    status: JobStatus
    message: str
