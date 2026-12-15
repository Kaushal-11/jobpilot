from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session, select

from app.models import Answer, Contact, JobEvent

URL = "https://careers.example.com/jobs/123"


def _create(client: TestClient, **payload: str) -> dict[str, object]:
    response = client.post("/api/jobs", json=payload or {"url": URL})
    assert response.status_code == 201, response.text
    body: dict[str, object] = response.json()
    return body


def test_create_job_from_url(client: TestClient) -> None:
    job = _create(client, url=f"  {URL}  ")
    assert job["url"] == URL
    assert job["source"] == "link"
    assert job["status"] == "new"
    created = datetime.fromisoformat(str(job["created_at"]))
    assert created.tzinfo is not None


def test_create_job_from_text(client: TestClient) -> None:
    job = _create(client, jd_text="We are hiring an NLP engineer...")
    assert job["source"] == "text"
    assert job["url"] is None


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"url": URL, "jd_text": "both given"},
        {"url": "   "},
        {"url": "ftp://example.com/job"},
        {"jd_text": ""},
    ],
)
def test_create_job_validation(client: TestClient, payload: dict[str, str]) -> None:
    assert client.post("/api/jobs", json=payload).status_code == 422


def test_duplicate_url_is_conflict(client: TestClient) -> None:
    _create(client)
    response = client.post("/api/jobs", json={"url": URL})
    assert response.status_code == 409


def test_creating_job_logs_first_event(client: TestClient) -> None:
    job = _create(client)
    events = client.get(f"/api/jobs/{job['id']}/events").json()
    assert len(events) == 1
    assert events[0]["from_status"] is None
    assert events[0]["to_status"] == "new"


def test_list_jobs_newest_first_and_filter(client: TestClient) -> None:
    first = _create(client, url="https://a.example.com/1")
    second = _create(client, url="https://b.example.com/2")
    client.post(f"/api/jobs/{first['id']}/transition", json={"to_status": "skipped"})

    all_jobs = client.get("/api/jobs").json()
    assert [j["id"] for j in all_jobs] == [second["id"], first["id"]]

    skipped = client.get("/api/jobs", params={"status": "skipped"}).json()
    assert [j["id"] for j in skipped] == [first["id"]]

    several = client.get("/api/jobs", params=[("status", "new"), ("status", "skipped")]).json()
    assert len(several) == 2

    page = client.get("/api/jobs", params={"limit": 1, "offset": 1}).json()
    assert [j["id"] for j in page] == [first["id"]]


def test_list_jobs_rejects_unknown_status(client: TestClient) -> None:
    assert client.get("/api/jobs", params={"status": "nope"}).status_code == 422


def test_get_update_delete(client: TestClient) -> None:
    job = _create(client)
    job_id = job["id"]
    assert client.get(f"/api/jobs/{job_id}").json()["id"] == job_id

    response = client.patch(
        f"/api/jobs/{job_id}",
        json={"company": "Acme", "role": "ML Engineer", "language": "de", "match_score": 78},
    )
    assert response.status_code == 200
    updated = response.json()
    assert updated["company"] == "Acme"
    assert updated["language"] == "de"
    assert updated["match_score"] == 78
    assert updated["status"] == "new"
    assert updated["updated_at"] >= job["updated_at"]

    assert client.delete(f"/api/jobs/{job_id}").status_code == 204
    assert client.get(f"/api/jobs/{job_id}").status_code == 404


def test_patch_cannot_change_status(client: TestClient) -> None:
    job = _create(client)
    client.patch(f"/api/jobs/{job['id']}", json={"status": "done"})
    assert client.get(f"/api/jobs/{job['id']}").json()["status"] == "new"


def test_patch_validates_match_score(client: TestClient) -> None:
    job = _create(client)
    assert client.patch(f"/api/jobs/{job['id']}", json={"match_score": 101}).status_code == 422


def test_missing_job_is_404(client: TestClient) -> None:
    assert client.get("/api/jobs/999").status_code == 404
    assert client.patch("/api/jobs/999", json={}).status_code == 404
    assert client.delete("/api/jobs/999").status_code == 404
    assert client.get("/api/jobs/999/events").status_code == 404
    assert (
        client.post("/api/jobs/999/transition", json={"to_status": "fetching"}).status_code == 404
    )


def test_transition_endpoint(client: TestClient) -> None:
    job = _create(client)
    response = client.post(
        f"/api/jobs/{job['id']}/transition",
        json={"to_status": "fetching", "step": "intake", "message": "Fetching page"},
    )
    assert response.status_code == 200
    event = response.json()
    assert event["from_status"] == "new"
    assert event["to_status"] == "fetching"
    assert client.get(f"/api/jobs/{job['id']}").json()["status"] == "fetching"
    assert len(client.get(f"/api/jobs/{job['id']}/events").json()) == 2


def test_invalid_transition_is_409(client: TestClient) -> None:
    job = _create(client)
    response = client.post(f"/api/jobs/{job['id']}/transition", json={"to_status": "done"})
    assert response.status_code == 409
    assert "Allowed" in response.json()["detail"]


def test_delete_job_cascades(client: TestClient, engine: Engine) -> None:
    job = _create(client)
    job_id = job["id"]
    client.post(f"/api/jobs/{job_id}/answers", json={"question": "Docker experience?"})
    client.post(
        f"/api/jobs/{job_id}/contacts",
        json={"kind": "hr_email", "email": "hr@example.com", "verified": True},
    )
    assert client.delete(f"/api/jobs/{job_id}").status_code == 204
    with Session(engine) as session:
        for table in (JobEvent, Answer, Contact):
            assert session.exec(select(table)).all() == []


def test_ingest_dedupes(client: TestClient) -> None:
    _create(client)
    response = client.post(
        "/api/jobs/ingest",
        json={
            "urls": [
                URL,
                "https://x.example.com/a",
                "https://x.example.com/a",
                "not a url",
                "https://y.example.com/b",
            ]
        },
    )
    assert response.status_code == 200
    result = response.json()
    assert len(result["created"]) == 2
    assert result["skipped"] == [URL, "https://x.example.com/a", "not a url"]
    sources = {j["source"] for j in client.get("/api/jobs").json() if j["url"] != URL}
    assert sources == {"gmail"}


def test_ingest_requires_urls(client: TestClient) -> None:
    assert client.post("/api/jobs/ingest", json={"urls": []}).status_code == 422
