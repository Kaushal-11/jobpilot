"""A job's dates: when it was posted, the application deadline and the start date.

They come from the job page's schema.org data, the Bundesagentur listing or Claude's
extract step, and are stored in the job's JSON columns (`listing.dates`,
`jd_extract.dates`). `start` stays as written ("01.04.2027", "ASAP", "ab sofort").
"""

import re
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

_GERMAN = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")


def parse_date(value: Any) -> date | None:
    """'2027-01-15', '2027-01-15T23:59:00+01:00' or '15.01.2027' -> a date; else None."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    german = _GERMAN.match(text)
    try:
        if german:
            day, month, year = (int(g) for g in german.groups())
            return date(year, month, day)
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


class JobDates(BaseModel):
    model_config = ConfigDict(extra="ignore")

    posted: date | None = None
    apply_by: date | None = None
    start: str | None = Field(default=None, max_length=80)

    @field_validator("posted", "apply_by", mode="before")
    @classmethod
    def _date(cls, value: Any) -> date | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        parsed = parse_date(value)
        if parsed is None:
            raise ValueError(f"not a date: {value!r}; write YYYY-MM-DD or null")
        return parsed

    @field_validator("start", mode="before")
    @classmethod
    def _start(cls, value: Any) -> str | None:
        if value is None:
            return None
        text = " ".join(str(value).split())[:80]
        return text or None

    def is_empty(self) -> bool:
        return self.posted is None and self.apply_by is None and self.start is None

    def header_lines(self) -> list[str]:
        """Lines for the stored JD header, so Claude sees the dates too."""
        lines = []
        if self.posted:
            lines.append(f"Posted: {self.posted.isoformat()}")
        if self.apply_by:
            lines.append(f"Apply by: {self.apply_by.isoformat()}")
        if self.start:
            lines.append(f"Start: {self.start}")
        return lines

    def as_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=True)


def lenient_dates(posted: Any = None, apply_by: Any = None, start: Any = None) -> JobDates:
    """Dates from a page or listing: values that are not dates are dropped, never raised."""
    start_text = start.strip() if isinstance(start, str) else None
    return JobDates(
        posted=parse_date(posted),
        apply_by=parse_date(apply_by),
        start=start_text or None,
    )
