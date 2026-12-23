"""The Knowledge page API: facts.yaml and cv/projects/ edited from the UI.

Every test works on a temp copy of the example facts (see conftest), never a real cv/."""

from datetime import date
from pathlib import Path
from typing import Any

import yaml
from fastapi.testclient import TestClient

from app.agent.cv_context import fact_catalog
from app.agent.factcheck import FactSource
from app.api.facts import FactsFiles, facts_files
from app.tools.facts import load_facts


def _files(client: TestClient) -> FactsFiles:
    files: FactsFiles = client.app.dependency_overrides[facts_files]()  # type: ignore[attr-defined]
    return files


def _facts(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/facts")
    assert response.status_code == 200
    facts: dict[str, Any] = response.json()["facts"]
    return facts


def test_read_shows_facts_files_and_locked_projects(client: TestClient) -> None:
    state = client.get("/api/facts").json()
    assert state["facts"]["person"]["name"] == "Alex Example"
    assert state["yaml"].startswith("#")
    assert state["locked"] == [
        "InterviewKit AI-Based Interview System",
        "MediBot Personalized Medical Chatbot",
    ]
    assert state["uncovered"] == []


def test_save_writes_facts_details_notes_and_a_new_project(client: TestClient) -> None:
    facts = _facts(client)
    facts["skills"]["Programming Languages"].append("Rust")
    facts["experience"][0]["details"] = "Labelled 2,400 clips with\na custom Praat script."
    facts["notes"] = [{"id": "courses", "title": "Courses", "text": "Took a 12-week MLOps course."}]
    facts["projects"].append(
        {
            "id": "voice-search",
            "name": "Voice Search",
            "source_file": "voice-search.md",
            "tools": ["Whisper", "FAISS"],
            "metrics": [{"value": "40", "unit": "ms", "context": "search latency"}],
            "claims": ["Indexed podcast transcripts for semantic search"],
            "details": "Searched 300 hours of audio.",
        }
    )
    response = client.put(
        "/api/facts",
        json={"facts": facts, "project_files": {"voice-search.md": "# Voice Search\n\nDemo."}},
    )
    assert response.status_code == 200, response.text
    files = _files(client)

    text = files.facts.read_text(encoding="utf-8")
    assert text.startswith("# facts.yaml") and "Knowledge page" in text
    assert "details: |" in text  # multi-line text stays readable
    saved = load_facts(files.facts)
    assert saved.updated == date.today()
    assert "Rust" in saved.skills["Programming Languages"]
    assert (files.projects / "voice-search.md").read_text("utf-8") == "# Voice Search\n\nDemo.\n"
    assert len(list(files.backups.glob("facts-*.yaml"))) == 1
    assert response.json()["uncovered"] == []

    # Details and notes become facts the agent may cite, numbers and tools included.
    catalog = {f.ref: f.text for f in fact_catalog(saved)}
    assert "Details: Searched 300 hours of audio." in catalog["projects:voice-search"]
    assert "2,400 clips" in catalog[f"experience:{saved.experience[0].id}"]
    assert catalog["notes:courses"] == "Courses: Took a 12-week MLOps course."
    source = FactSource.build(catalog, [], [])
    assert source.has_tool("Praat") and source.has_tool("MLOps")


def test_invalid_facts_are_refused_and_nothing_is_written(client: TestClient) -> None:
    files = _files(client)
    before = client.get("/api/facts").json()["yaml"]
    facts = _facts(client)
    facts["projects"].append(dict(facts["projects"][0]))  # duplicate id
    response = client.put("/api/facts", json={"facts": facts})
    assert response.status_code == 422
    assert "Duplicate ids" in response.json()["detail"]
    assert files.facts.read_text(encoding="utf-8") == before
    assert not files.backups.exists()

    bad_name = client.put(
        "/api/facts", json={"facts": _facts(client), "project_files": {"../x.md": "x"}}
    )
    assert bad_name.status_code == 422
    stray = client.put("/api/facts", json={"facts": _facts(client), "project_files": {"x.md": "x"}})
    assert stray.status_code == 422 and "x.md" in stray.json()["detail"]


def test_removing_a_project_moves_its_file_to_the_backups(client: TestClient) -> None:
    facts = _facts(client)
    facts["projects"].append(
        {"id": "demo", "name": "Demo", "source_file": "demo.md", "tools": ["Python"]}
    )
    client.put("/api/facts", json={"facts": facts, "project_files": {"demo.md": "Demo"}})
    files = _files(client)
    assert (files.projects / "demo.md").is_file()

    facts = _facts(client)
    facts["projects"] = [p for p in facts["projects"] if p["id"] != "demo"]
    assert client.put("/api/facts", json={"facts": facts}).status_code == 200
    assert not (files.projects / "demo.md").exists()
    assert [p.name.startswith("demo-") for p in files.backups.glob("demo-*.md")] == [True]


def test_yaml_editor_keeps_comments_and_checks_the_text(client: TestClient) -> None:
    files = _files(client)
    text = client.get("/api/facts").json()["yaml"]
    edited = "# my own comment\n" + text.replace("name: Alex Example", "name: Alex B. Example")
    response = client.put("/api/facts/yaml", json={"text": edited})
    assert response.status_code == 200
    assert response.json()["facts"]["person"]["name"] == "Alex B. Example"
    assert files.facts.read_text(encoding="utf-8").startswith("# my own comment")

    broken = client.put("/api/facts/yaml", json={"text": "person: [unclosed"})
    assert broken.status_code == 422 and broken.json()["detail"].startswith("Not valid YAML")
    invalid = client.put("/api/facts/yaml", json={"text": yaml.safe_dump({"confirmed": True})})
    assert invalid.status_code == 422 and "person" in invalid.json()["detail"]
    assert "Alex B. Example" in files.facts.read_text(encoding="utf-8")


def test_backups_keep_only_the_last_twenty(client: TestClient, tmp_path: Path) -> None:
    for _ in range(23):
        assert client.put("/api/facts", json={"facts": _facts(client)}).status_code == 200
    assert len(list(_files(client).backups.glob("facts-*.yaml"))) == 20
