"""Dream companies whose careers pages Agent 2 checks."""

from datetime import datetime
from enum import StrEnum

from pydantic import field_validator
from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel

from app.models._common import UTCDateTime, utcnow


class AtsKind(StrEnum):
    """How a careers page is read. All but `html` are free public JSON/XML job feeds."""

    GREENHOUSE = "greenhouse"
    LEVER = "lever"
    PERSONIO = "personio"
    SMARTRECRUITERS = "smartrecruiters"
    ASHBY = "ashby"
    WORKDAY = "workday"
    HTML = "html"  # read by Claude (WebFetch); costs Pro usage


class CheckStatus(StrEnum):
    OK = "ok"
    ERROR = "error"
    NEEDS_URL = "needs_url"  # no careers link yet: run discovery or add one
    MANUAL = "manual"  # the page shows no postings without a browser: the user checks it


class WatchlistBase(SQLModel):
    company: str = Field(min_length=1, max_length=200)
    careers_url: str | None = Field(default=None, min_length=1, max_length=2000)
    ats: AtsKind = AtsKind.HTML
    active: bool = True
    # Where the user would work there, e.g. "Munich, Ulm". Shown in the UI only.
    locations: str | None = Field(default=None, max_length=300)


class WatchlistCompany(WatchlistBase, table=True):
    __tablename__ = "watchlist"

    id: int | None = Field(default=None, primary_key=True)
    careers_url: str | None = Field(default=None, max_length=2000, unique=True)
    # The page that shows careers_url is the company's own (discovery or the user).
    careers_source_url: str | None = Field(default=None, max_length=2000)
    last_checked_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    last_status: CheckStatus | None = None
    last_error: str | None = Field(default=None, max_length=1000)
    last_found: int | None = None  # postings on the page at the last check
    # of those, the postings that pass the title and place rules (new or already known)
    last_matched: int | None = None
    last_new_job_ids: list[int] = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)


class WatchlistCreate(WatchlistBase):
    pass


class WatchlistUpdate(SQLModel):
    company: str | None = Field(default=None, min_length=1, max_length=200)
    careers_url: str | None = Field(default=None, min_length=1, max_length=2000)
    ats: AtsKind | None = None
    active: bool | None = None
    locations: str | None = Field(default=None, max_length=300)


class WatchlistRead(WatchlistBase):
    id: int
    careers_source_url: str | None
    last_checked_at: datetime | None
    last_status: CheckStatus | None
    last_error: str | None
    last_found: int | None
    last_matched: int | None = None
    last_new_job_ids: list[int] = []
    created_at: datetime

    @field_validator("last_new_job_ids", mode="before")
    @classmethod
    def _none_is_empty(cls, value: object) -> object:
        return [] if value is None else value
