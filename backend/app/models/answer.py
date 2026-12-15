"""Questions the agent asks the user during gap analysis, and their answers."""

from datetime import datetime

from sqlmodel import Field, SQLModel

from app.models._common import UTCDateTime, utcnow


class Answer(SQLModel, table=True):
    __tablename__ = "answers"

    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="jobs.id", index=True, ondelete="CASCADE")
    question: str = Field(min_length=1)
    # Why the agent asks, and which JD skill it is about (shown on the question card).
    why: str | None = None
    skill: str | None = Field(default=None, max_length=200)
    answer: str | None = None
    created_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)
    answered_at: datetime | None = Field(default=None, sa_type=UTCDateTime)


class AnswerCreate(SQLModel):
    question: str = Field(min_length=1)
    why: str | None = None
    skill: str | None = Field(default=None, max_length=200)


class AnswerUpdate(SQLModel):
    answer: str = Field(min_length=1)


class AnswerRead(SQLModel):
    id: int
    job_id: int
    question: str
    why: str | None
    skill: str | None
    answer: str | None
    created_at: datetime
    answered_at: datetime | None
