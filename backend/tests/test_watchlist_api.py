from pathlib import Path

import yaml
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.watchlist import watchlist_yaml
from app.models import Job, JobStatus, WatchlistCompany
from app.watchlist.check import remove_from_yaml, sync_yaml

ENTRY = {
    "company": "DeepL",
    "careers_url": "https://jobs.example.com/deepl",
    "ats": "greenhouse",
}


def test_watchlist_crud(client: TestClient) -> None:
    created = client.post("/api/watchlist", json=ENTRY)
    assert created.status_code == 201
    entry = created.json()
    assert entry["active"] is True
    assert entry["last_checked_at"] is None

    client.post(
        "/api/watchlist", json={"company": "Aleph Alpha", "careers_url": "https://a.example.com"}
    )
    names = [e["company"] for e in client.get("/api/watchlist").json()]
    assert names == ["Aleph Alpha", "DeepL"]

    updated = client.patch(f"/api/watchlist/{entry['id']}", json={"active": False})
    assert updated.status_code == 200
    assert updated.json()["active"] is False
    assert updated.json()["ats"] == "greenhouse"

    assert client.delete(f"/api/watchlist/{entry['id']}").status_code == 204
    assert len(client.get("/api/watchlist").json()) == 1


def test_watchlist_duplicate_url_is_409(client: TestClient) -> None:
    client.post("/api/watchlist", json=ENTRY)
    assert client.post("/api/watchlist", json=ENTRY).status_code == 409

    other = client.post(
        "/api/watchlist", json={"company": "Other", "careers_url": "https://o.example.com"}
    ).json()
    response = client.patch(
        f"/api/watchlist/{other['id']}", json={"careers_url": ENTRY["careers_url"]}
    )
    assert response.status_code == 409


def test_watchlist_validation_and_404(client: TestClient) -> None:
    assert (
        client.post("/api/watchlist", json={"company": "", "careers_url": "x"}).status_code == 422
    )
    assert client.post("/api/watchlist", json={**ENTRY, "ats": "taleo"}).status_code == 422
    assert client.patch("/api/watchlist/999", json={"active": False}).status_code == 404
    assert client.delete("/api/watchlist/999").status_code == 404


def test_cards_hide_matches_that_left_the_board(client: TestClient, session: Session) -> None:
    kept = Job(url="https://jobs.example.com/1", role="Werkstudent KI", status=JobStatus.NEW)
    gone = Job(url="https://jobs.example.com/2", role="AI Engineer", status=JobStatus.SKIPPED)
    session.add_all([kept, gone])
    session.commit()
    entry = WatchlistCompany(company="DeepL", careers_url="https://jobs.example.com/deepl")
    entry.last_new_job_ids = [kept.id or 0, gone.id or 0]
    session.add(entry)
    session.commit()
    [card] = client.get("/api/watchlist").json()
    assert card["last_new_job_ids"] == [kept.id]


YAML = """# my companies
companies:
  - company: "BMW Group"
    locations: "Munich, Ulm"

  - company: "Allianz"
    careers_url: https://careers.allianz.com
    locations: "Munich"
  # students
  - company: SAP
"""


def test_remove_from_yaml_keeps_the_rest(tmp_path: Path) -> None:
    path = tmp_path / "watchlist.yaml"
    path.write_text(YAML, encoding="utf-8")
    assert remove_from_yaml("allianz", path)
    text = path.read_text(encoding="utf-8")
    assert "Allianz" not in text and "careers.allianz" not in text
    assert text.startswith("# my companies") and "# students" in text
    names = [e["company"] for e in yaml.safe_load(text)["companies"]]
    assert names == ["BMW Group", "SAP"]
    assert remove_from_yaml("SAP", path) and not remove_from_yaml("Nobody", path)
    assert [e["company"] for e in yaml.safe_load(path.read_text("utf-8"))["companies"]] == [
        "BMW Group"
    ]


def test_deleted_company_is_not_added_again(client: TestClient, session: Session) -> None:
    path = client.app.dependency_overrides[watchlist_yaml]()  # type: ignore[attr-defined]
    path.write_text(YAML, encoding="utf-8")
    sync_yaml(session, path)
    rows = {e["company"]: e["id"] for e in client.get("/api/watchlist").json()}
    assert client.delete(f"/api/watchlist/{rows['Allianz']}").status_code == 204
    assert sync_yaml(session, path) == 0
    names = [e["company"] for e in client.get("/api/watchlist").json()]
    assert names == ["BMW Group", "SAP"]
