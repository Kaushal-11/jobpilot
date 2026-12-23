"""A job's dates (posted, apply by, start) and the user's priority."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agent.schemas import JobExtract
from app.sources import arbeitsagentur as ba
from app.tools.dates import JobDates, lenient_dates, parse_date
from app.tools.jobposting import find_job_posting, posting_text

PAGE = """<html><script type="application/ld+json">{
  "@type": "JobPosting", "title": "ML Engineer", "datePosted": "2026-12-01T08:00:00+01:00",
  "validThrough": "2027-01-15T23:59", "jobStartDate": "2027-04-01",
  "hiringOrganization": {"name": "Lumora"},
  "jobLocation": {"address": {"addressLocality": "Berlin"}},
  "description": "<p>Build speech models with PyTorch.</p>"
}</script></html>"""


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2027-01-15", date(2027, 1, 15)),
        ("2027-01-15T23:59:00+01:00", date(2027, 1, 15)),
        ("15.01.2027", date(2027, 1, 15)),
        ("soon", None),
        ("31.02.2027", None),
        (None, None),
    ],
)
def test_parse_date(value: object, expected: date | None) -> None:
    assert parse_date(value) == expected


def test_page_dates_reach_the_jd_header() -> None:
    posting = find_job_posting(PAGE)
    assert posting is not None
    assert posting.dates == JobDates(
        posted=date(2026, 12, 1), apply_by=date(2027, 1, 15), start="2027-04-01"
    )
    text = posting_text(posting)
    assert "Posted: 2026-12-01\nApply by: 2027-01-15\nStart: 2027-04-01" in text


def test_odd_page_dates_are_dropped_not_raised() -> None:
    dates = lenient_dates("yesterday", 12345, "  ")
    assert dates.is_empty()


def test_ba_listing_keeps_publication_and_start_date() -> None:
    item = {
        "refnr": "10000-1",
        "titel": "Werkstudent KI",
        "arbeitgeber": "Lumora",
        "aktuelleVeroeffentlichungsdatum": "2026-12-18",
        "eintrittsdatum": "2027-03-01",
    }
    [job] = ba.parse_search({"stellenangebote": [item]})
    assert job.dates.as_json() == {"posted": "2026-12-18", "start": "2027-03-01"}
    detail = ba.parse_detail({**item, "stellenangebotsBeschreibung": "Text " * 50})
    assert "Posted: 2026-12-18" in ba.detail_text(detail)


def test_extract_accepts_dates_and_refuses_a_wrong_one() -> None:
    base = {"company": "Lumora", "role": "ML Engineer", "language": "en"}
    extract = JobExtract.model_validate(
        {
            **base,
            "cover_letter_required": False,
            "dates": {"posted": None, "apply_by": "2027-01-15", "start": "ASAP"},
        }
    )
    assert extract.dates.apply_by == date(2027, 1, 15) and extract.dates.start == "ASAP"
    assert JobExtract.model_validate({**base, "cover_letter_required": False}).dates.is_empty()
    with pytest.raises(ValidationError, match="not a date"):
        JobExtract.model_validate(
            {**base, "cover_letter_required": False, "dates": {"apply_by": "next Friday"}}
        )


def test_priority_is_set_cleared_and_checked(client: TestClient) -> None:
    job_id = client.post("/api/jobs", json={"url": "https://jobs.example.com/p1"}).json()["id"]
    response = client.patch(f"/api/jobs/{job_id}", json={"priority": 8})
    assert response.status_code == 200 and response.json()["priority"] == 8
    for bad in (0, 11):
        assert client.patch(f"/api/jobs/{job_id}", json={"priority": bad}).status_code == 422
    cleared = client.patch(f"/api/jobs/{job_id}", json={"priority": None})
    assert cleared.json()["priority"] is None
    listed = client.get("/api/jobs").json()
    assert any(j["id"] == job_id and j["priority"] is None for j in listed)
