"""The Knowledge page API: facts.yaml edited from the UI, and "Organize with Claude".

Every test works on a temp copy of the example facts (see conftest), never a real cv/."""

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.llm.claude as claude_mod
from app.agent.cv_context import fact_catalog
from app.agent.factcheck import FactSource
from app.agent.organize import Organized, OrganizeInputs, new_numbers, organize_text
from app.api.facts import FactsFiles, facts_files, organizer
from app.config import Settings
from app.llm.claude import ClaudeOutputInvalid, ClaudeUsageLimit
from app.tools.facts import Experience, load_facts
from tests.claude_fakes import FakeClaude, cli_json

CV_LINES = [
    "Programming Languages",
    "AI Agents & Automation",
    "Forward Deployed & Integration",
    "Technologies & Frameworks",
    "Concepts",
]


def _files(client: TestClient) -> FactsFiles:
    files: FactsFiles = client.app.dependency_overrides[facts_files]()  # type: ignore[attr-defined]
    return files


def _facts(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/facts")
    assert response.status_code == 200
    facts: dict[str, Any] = response.json()["facts"]
    return facts


def test_read_shows_facts_and_the_cv_skill_lines(client: TestClient) -> None:
    state = client.get("/api/facts").json()
    assert state["facts"]["person"]["name"] == "Alex Example"
    assert state["cv_skill_labels"] == CV_LINES
    assert state["uncovered"] == []
    project = state["facts"]["projects"][0]
    assert "metrics" not in project and "claims" not in project
    assert "73%" in project["description"]


def test_save_writes_descriptions_notes_new_categories_and_projects(client: TestClient) -> None:
    facts = _facts(client)
    facts["skills"]["Speech & Audio"] = ["Praat", "Kaldi"]
    facts["experience"][0]["description"] = "Labelled 2,400 clips with\na custom Praat script."
    facts["notes"] = [{"id": "courses", "title": "Courses", "text": "Took a 12-week MLOps course."}]
    facts["hackathons"].append({"name": "Hack 2", "date": "2026", "detail": "Built a bot in 24 h"})
    facts["projects"].append(
        {
            "id": "voice-search",
            "name": "Voice Search",
            "tools": ["Whisper", "FAISS"],
            "description": "- Indexed podcast transcripts\n- Searched 300 hours of audio",
        }
    )
    response = client.put("/api/facts", json={"facts": facts})
    assert response.status_code == 200, response.text
    files = _files(client)

    text = files.facts.read_text(encoding="utf-8")
    assert text.startswith("# facts.yaml") and "Knowledge page" in text
    assert "description: |" in text  # multi-line text stays readable
    saved = load_facts(files.facts)
    assert saved.updated == date.today()
    assert saved.skills["Speech & Audio"] == ["Praat", "Kaldi"]
    assert len(list(files.backups.glob("facts-*.yaml"))) == 1

    # Descriptions and notes become facts the agent may cite, numbers and tools included.
    catalog = {f.ref: f.text for f in fact_catalog(saved)}
    assert (
        "Description: Indexed podcast transcripts; Searched 300 hours of audio"
        in catalog["projects:voice-search"]
    )
    assert "2,400 clips" in catalog[f"experience:{saved.experience[0].id}"]
    assert catalog["notes:courses"] == "Courses: Took a 12-week MLOps course."
    last = f"hackathons:{len(saved.hackathons) - 1}"
    assert catalog[last] == "Hack 2, 2026: Built a bot in 24 h"
    assert catalog["skills:Speech & Audio"] == "Skills (Speech & Audio): Praat, Kaldi"
    source = FactSource.build(catalog, [], [])
    assert source.has_tool("Praat") and source.has_tool("MLOps")


def test_cv_skill_lines_cannot_be_removed(client: TestClient) -> None:
    facts = _facts(client)
    del facts["skills"]["Concepts"]
    response = client.put("/api/facts", json={"facts": facts})
    assert response.status_code == 422 and "Concepts" in response.json()["detail"]


def test_invalid_facts_are_refused_and_nothing_is_written(client: TestClient) -> None:
    files = _files(client)
    before = files.facts.read_text(encoding="utf-8")
    facts = _facts(client)
    facts["projects"].append(dict(facts["projects"][0]))  # duplicate id
    response = client.put("/api/facts", json={"facts": facts})
    assert response.status_code == 422
    assert "Duplicate ids" in response.json()["detail"]
    assert files.facts.read_text(encoding="utf-8") == before
    assert not files.backups.exists()


def test_old_project_files_show_and_move_to_the_backups(client: TestClient) -> None:
    files = _files(client)
    files.projects.mkdir(parents=True, exist_ok=True)
    (files.projects / "demo.md").write_text("Built 3 demos.", encoding="utf-8")
    facts = _facts(client)
    facts["projects"].append(
        {"id": "demo", "name": "Demo", "source_file": "demo.md", "tools": ["Python"]}
    )
    assert client.put("/api/facts", json={"facts": facts}).status_code == 200
    demo = next(p for p in _facts(client)["projects"] if p["id"] == "demo")
    assert demo["description"] == "Built 3 demos."  # the file's text, saved in facts.yaml

    facts = _facts(client)
    facts["projects"] = [p for p in facts["projects"] if p["id"] != "demo"]
    assert client.put("/api/facts", json={"facts": facts}).status_code == 200
    assert not (files.projects / "demo.md").exists()
    assert [p.name.startswith("demo-") for p in files.backups.glob("demo-*.md")] == [True]


def test_yaml_route_is_gone(client: TestClient) -> None:
    assert client.put("/api/facts/yaml", json={"text": "x"}).status_code in (404, 405)


def test_backups_keep_only_the_last_twenty(client: TestClient, tmp_path: Path) -> None:
    for _ in range(23):
        assert client.put("/api/facts", json={"facts": _facts(client)}).status_code == 200
    assert len(list(_files(client).backups.glob("facts-*.yaml"))) == 20


# ---------- older facts files ----------


def test_metrics_claims_and_details_fold_into_the_description() -> None:
    old = {
        "id": "lab",
        "role": "Intern",
        "org": "Lab",
        "dates": "2026",
        "location": "Pune",
        "tools": ["Whisper"],
        "metrics": [{"value": "0.23", "unit": "WER", "context": "word error rate"}],
        "claims": ["Fine-tuned Whisper-Small"],
        "details": "Ran it on 2 GPUs.",
    }
    exp = Experience.model_validate(old)
    assert exp.description == (
        "- Fine-tuned Whisper-Small\n- word error rate: 0.23 WER\nRan it on 2 GPUs."
    )


# ---------- Organize with Claude ----------


def test_organize_route_returns_points_and_saves_nothing(client: TestClient) -> None:
    calls: list[OrganizeInputs] = []

    def fake(inputs: OrganizeInputs) -> Organized:
        calls.append(inputs)
        return Organized(points=["Built 3 tools"], tools=["Python"])

    client.app.dependency_overrides[organizer] = lambda: fake  # type: ignore[attr-defined]
    before = _files(client).facts.read_text(encoding="utf-8")
    body = {"text": "I built 3 tools in Python", "kind": "project", "title": "Demo"}
    response = client.post("/api/facts/organize", json=body)
    assert response.status_code == 200
    assert response.json() == {"points": ["Built 3 tools"], "tools": ["Python"]}
    assert calls[0].kind == "project" and calls[0].title == "Demo"
    assert _files(client).facts.read_text(encoding="utf-8") == before


def test_organize_route_reports_the_usage_limit(client: TestClient) -> None:
    def limited(inputs: OrganizeInputs) -> Organized:
        raise ClaudeUsageLimit("organize_facts", "limit", "at 5pm")

    client.app.dependency_overrides[organizer] = lambda: limited  # type: ignore[attr-defined]
    response = client.post("/api/facts/organize", json={"text": "x", "kind": "note"})
    assert response.status_code == 429 and "at 5pm" in response.json()["detail"]
    assert client.post("/api/facts/organize", json={"text": "", "kind": "note"}).status_code == 422


def test_new_numbers_are_caught() -> None:
    assert new_numbers("Served 100+ users at 93% accuracy", ["Served 100+ users", "93%"]) == []
    assert new_numbers("Served 100+ users", ["Served 120 users"]) == ["120"]


@pytest.fixture
def fake_claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeClaude:
    monkeypatch.setattr(claude_mod, "get_settings", lambda: Settings(claude_workdir=tmp_path / "w"))
    fake = FakeClaude([])
    monkeypatch.setattr(claude_mod, "_subprocess_runner", fake)
    return fake


TEXT = "I built a RAG bot with Gemini and Flask. It answered questions on 20+ medical reports."


def test_organize_retries_when_a_number_is_invented(fake_claude: FakeClaude) -> None:
    invented = {"points": ["Answered questions on 25 medical reports"], "tools": ["Gemini"]}
    good = {
        "points": ["Built a RAG bot with Gemini and Flask", "Answered questions on 20+ reports"],
        "tools": ["Gemini", "Flask", "Kubernetes", "gemini"],
    }
    fake_claude.outputs = [cli_json(json.dumps(invented)), cli_json(json.dumps(good))]
    out = organize_text(OrganizeInputs(text=TEXT, kind="project", title="MediBot"))
    assert out.points == good["points"]
    assert out.tools == ["Gemini", "Flask"]  # tools the text does not name are dropped
    assert "not in the text: 25" in fake_claude.calls[1]["stdin"]
    assert "MediBot" in fake_claude.calls[0]["stdin"] and TEXT in fake_claude.calls[0]["stdin"]


def test_organize_fails_after_two_invented_numbers(fake_claude: FakeClaude) -> None:
    invented = json.dumps({"points": ["Answered questions on 25 reports"]})
    fake_claude.outputs = [cli_json(invented)] * 2
    with pytest.raises(ClaudeOutputInvalid):
        organize_text(OrganizeInputs(text=TEXT, kind="project"))
