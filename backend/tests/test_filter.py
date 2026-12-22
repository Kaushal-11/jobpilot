"""Phase 12: the job filter (job-type rules, Claude fit scoring, corrections, API).
Claude is always a fake here."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

import app.llm.claude as claude_mod
from app.api.deps import filter_deps, targets_path
from app.config import Settings
from app.filter.fit import (
    BATCH_SIZE,
    Correction,
    FitJob,
    FitRequest,
    JobFit,
    build_prompt,
    score_batch,
)
from app.filter.job_type import JobType, guess_type, years_required
from app.filter.run import (
    FilterDeps,
    corrections,
    drop_outside_places,
    pending_ids,
    reset_for_refilter,
    rule_reason,
    run_filter,
)
from app.llm.claude import ClaudeError, ClaudeUsageLimit
from app.models import Job, JobEvent, JobSource, JobStatus
from app.services.status import transition_job
from app.watchlist.targets import FilterSettings, TargetRules, Targets, load_targets, parse_targets
from tests.claude_fakes import FakeClaude, cli_json

# ---------- job type rules ----------


@pytest.mark.parametrize(
    ("title", "details", "text", "expected", "source"),
    [
        ("Werkstudent*in KI (m/w/d)", [], "", JobType.WERKSTUDENT, "title"),
        ("Working Student Data & AI", [], "", JobType.WERKSTUDENT, "title"),
        ("Praktikant*in AI & LLM Agenten", [], "", JobType.INTERNSHIP, "title"),
        ("Intern - Machine Learning 12 months", [], "", JobType.INTERNSHIP, "title"),
        ("Masterarbeit: Sprachmodelle im Fahrzeug", [], "", JobType.THESIS, "title"),
        ("Duales Studium Data Science", [], "", JobType.APPRENTICESHIP, "title"),
        ("Internal Tools Engineer", [], "", JobType.UNKNOWN, "none"),
        ("KI-Entwicklung", ["For students"], "", JobType.WERKSTUDENT, "listing"),
        ("AI Engineer (m/w/d)", ["Homeoffice möglich, Teilzeit"], "", JobType.PART_TIME, "listing"),
        ("AI Engineer (m/w/d)", ["Full-time"], "", JobType.FULL_TIME, "listing"),
        (
            "AI Engineer (m/w/d)",
            [],
            "Du bist an einer Hochschule immatrikuliert.",
            JobType.WERKSTUDENT,
            "job text",
        ),
        (
            "AI Engineer",
            [],
            "Flexibel 20 Stunden pro Woche neben dem Studium.",
            JobType.WERKSTUDENT,
            "job text",
        ),
    ],
)
def test_guess_type(
    title: str, details: list[str], text: str, expected: JobType, source: str
) -> None:
    guess = guess_type(title, details, text)
    assert (guess.job_type, guess.source) == (expected, source)


def test_years_of_experience() -> None:
    assert years_required("Mindestens 3 Jahre Berufserfahrung in Python") == 3
    assert years_required("You bring 5+ years of professional experience and 2 years of Go") == 5
    assert years_required("Erste Erfahrung mit LLMs, 20 Stunden pro Woche") is None


SETTINGS = FilterSettings(job_types=["werkstudent", "internship", "part_time"], min_fit=60)


def test_rules_drop_unwanted_types_and_senior_roles() -> None:
    full_time = guess_type("AI Engineer", ["Full-time"], "")
    assert rule_reason(SETTINGS, full_time) == (
        "Full-time role (from the listing); you look for Werkstudent, Internship, Part-time."
    )
    senior = guess_type("AI Engineer", [], "Mindestens 4 Jahre Berufserfahrung")
    assert rule_reason(SETTINGS, senior) == "Asks for 4+ years of experience."
    student = guess_type("Werkstudent KI", [], "3 Jahre Erfahrung im Team sind ein Plus")
    assert rule_reason(SETTINGS, student) is None  # the years are not about the student
    assert rule_reason(SETTINGS, guess_type("AI Engineer", [], "")) is None


# ---------- the Claude step ----------


def _fit_job(i: int, title: str = "Werkstudent KI") -> FitJob:
    return FitJob(
        i,
        title,
        "Lumora GmbH",
        "Nürnberg",
        ["For students"],
        JobType.WERKSTUDENT,
        None,
        "Du baust RAG.",
    )


def test_prompt_lists_jobs_and_corrections() -> None:
    request = FitRequest(
        "Werkstudent jobs in LLM agents",
        ["werkstudent"],
        "MSc AI student",
        [_fit_job(7)],
        [Correction("Data Engineer Werkstudent", "Nordwerk", 40, kept=True)],
    )
    prompt = build_prompt(request)
    assert "### Job id 7" in prompt and "Listed as: For students" in prompt
    assert 'He kept "Data Engineer Werkstudent" at Nordwerk (scored 40).' in prompt
    assert "Werkstudent jobs in LLM agents" in prompt


@pytest.fixture
def fake_claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeClaude:
    settings = Settings(claude_bin="claude-test-bin", claude_workdir=tmp_path / "work")
    monkeypatch.setattr(claude_mod, "get_settings", lambda: settings)
    fake = FakeClaude([])
    monkeypatch.setattr(claude_mod, "_subprocess_runner", fake)
    return fake


def _answer(*fits: dict[str, Any]) -> str:
    return cli_json(json.dumps({"jobs": list(fits)}))


def test_score_batch_uses_no_tools_and_checks_ids(fake_claude: FakeClaude) -> None:
    good = {
        "id": 1,
        "job_type": "werkstudent",
        "fit": 85,
        "too_senior": False,
        "reason": "RAG work",
    }
    fake_claude.outputs += [_answer({**good, "id": 9}), _answer(good)]
    request = FitRequest("x", ["werkstudent"], "p", [_fit_job(1)])
    (fit,) = score_batch(request)
    assert fit.fit == 85 and len(fake_claude.calls) == 2  # wrong id: one retry
    cmd = fake_claude.calls[0]["cmd"]
    assert "--tools" not in cmd or cmd[cmd.index("--tools") + 1] == ""


def test_score_batch_refuses_big_batches() -> None:
    with pytest.raises(ValueError):
        score_batch(FitRequest("x", [], "p", [_fit_job(i) for i in range(BATCH_SIZE + 1)]))


# ---------- the run ----------

TARGETS = parse_targets(
    """
ai: [KI, AI]
filter:
  job_types: [werkstudent, internship, part_time]
  looking_for: Werkstudent jobs in AI
  min_fit: 60
  auto_skip: true
"""
)


def _job(session: Session, title: str, *, source: JobSource = JobSource.GMAIL, **extra: Any) -> Job:
    job = Job(
        url=f"https://jobs.example.com/{abs(hash(title))}",
        role=title,
        company="Lumora GmbH",
        source=source,
        jd_text=extra.pop("jd_text", "Du baust LLM-Agenten. " * 20),
        listing=extra.pop("listing", None),
        **extra,
    )
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


Scorer = Callable[[FitRequest], list[JobFit]]


def _deps(session: Session, score: Scorer, targets: Targets = TARGETS) -> FilterDeps:
    return FilterDeps(
        session_factory=lambda: Session(session.get_bind()),
        score=score,
        targets=lambda: targets,
        profile=lambda: "MSc AI and Robotics student, LLM agents, speech",
    )


def _scores(table: dict[str, tuple[int, str, bool]]) -> tuple[Scorer, list[FitRequest]]:
    seen: list[FitRequest] = []

    def score(request: FitRequest) -> list[JobFit]:
        seen.append(request)
        out = []
        for job in request.jobs:
            fit, kind, senior = table[job.title]
            out.append(
                JobFit(
                    id=job.id, job_type=JobType(kind), fit=fit, too_senior=senior, reason="because"
                )
            )
        return out

    return score, seen


def test_run_keeps_good_fits_and_filters_the_rest(session: Session) -> None:
    good = _job(session, "Werkstudent KI Agenten")
    low = _job(session, "Werkstudent KI im Vertrieb")
    senior = _job(session, "AI Engineer")
    full_time = _job(
        session, "AI Consultant", listing={"details": ["Full-time"], "page": {"read": True}}
    )
    pasted = _job(session, "AI Engineer pasted", source=JobSource.LINK)
    score, seen = _scores(
        {
            "Werkstudent KI Agenten": (88, "werkstudent", False),
            "Werkstudent KI im Vertrieb": (35, "werkstudent", False),
            "AI Engineer": (75, "part_time", True),
        }
    )
    summary = run_filter(_deps(session, score))
    assert summary.kept == [good.id]
    assert sorted(summary.filtered) == sorted(
        i for i in (low.id, senior.id, full_time.id) if i is not None
    )
    assert len(seen) == 1 and [j.id for j in seen[0].jobs] == [good.id, low.id, senior.id]

    for job in (good, low, senior, full_time, pasted):
        session.refresh(job)
    assert good.status == JobStatus.NEW and good.fit is not None
    assert good.fit["verdict"] == "in" and good.fit["score"] == 88
    assert low.status == JobStatus.SKIPPED and low.fit is not None
    assert low.fit["reason"] == "Fit 35 (below 60). because"
    assert senior.fit is not None and senior.fit["reason"].startswith("Too senior.")
    assert full_time.fit is not None and full_time.fit["by"] == "rules"
    assert pasted.fit is None and pasted.status == JobStatus.NEW  # his own links are never filtered
    event = session.exec(select(JobEvent).where(JobEvent.job_id == low.id)).all()[-1]
    assert event.step == "filter" and event.message and event.message.startswith("Filtered out:")


GERMANY = parse_targets(
    """
ai: [KI, AI]
locations: {countries: [germany], cities: [nürnberg, berlin], remote_ok: true}
filter:
  job_types: [werkstudent, internship, part_time]
  looking_for: Werkstudent jobs in AI
  min_fit: 60
  auto_skip: false
"""
)


def test_jobs_outside_the_places_are_filtered_out_before_claude(session: Session) -> None:
    berlin = _job(session, "Werkstudent KI Berlin", location="Berlin (Remote)")
    india = _job(session, "Werkstudent KI Pune", location="Pune, PDC3B")
    remote = _job(session, "Werkstudent KI remote", location="Remote")
    unread = _job(session, "Werkstudent KI unread", jd_text=None, listing={"page": {"read": False}})
    ba = _job(session, "Werkstudent KI BA", source=JobSource.ARBEITSAGENTUR, location="Fürth")
    score, seen = _scores(
        {
            "Werkstudent KI Berlin": (80, "werkstudent", False),
            "Werkstudent KI BA": (80, "werkstudent", False),
        }
    )
    summary = run_filter(_deps(session, score, GERMANY))
    assert summary.kept == [i for i in (berlin.id, ba.id) if i is not None]
    assert summary.filtered == [i for i in (india.id, remote.id, unread.id) if i is not None]
    assert [j.title for j in seen[0].jobs] == ["Werkstudent KI Berlin", "Werkstudent KI BA"]
    for job in (india, remote, unread):
        session.refresh(job)
        # auto_skip is off, but a job outside the places still leaves the board
        assert job.status == JobStatus.SKIPPED and job.fit is not None
        assert job.fit["verdict"] == "out" and job.fit["rule"] == "place"
    assert india.fit is not None and india.fit["reason"] == "'Pune, PDC3B' is not in your places"
    assert remote.fit is not None
    assert remote.fit["reason"] == "location unknown after reading the job page"
    assert unread.fit is not None
    assert unread.fit["reason"] == "location unknown and the job page could not be read"


def test_restored_place_rejects_are_no_lesson_for_claude(session: Session) -> None:
    india = _job(session, "Werkstudent KI Pune", location="Pune")
    run_filter(_deps(session, _scores({})[0], GERMANY))
    session.refresh(india)
    transition_job(session, india, JobStatus.NEW, message="Restored from Filtered out.")
    assert corrections(session) == []


def test_drop_outside_places_cleans_up_jobs_kept_before(session: Session) -> None:
    kept = {"verdict": "in", "by": "claude", "score": 80, "reason": "good"}
    berlin = _job(session, "KI Berlin", location="Berlin", fit=dict(kept))
    abroad = _job(session, "KI SF", location="San Francisco (remote)", fit=dict(kept))
    waiting = _job(session, "KI waiting", jd_text=None)  # page not tried yet: wait for it
    unknown = _job(session, "KI unknown", location="2 Locations")
    pasted = _job(session, "KI pasted", source=JobSource.LINK, location="Paris")
    restored = _job(session, "KI restored", location="London")
    transition_job(session, restored, JobStatus.SKIPPED, step="filter", message="Filtered out.")
    transition_job(session, restored, JobStatus.NEW, message="Restored from Filtered out.")
    deps = _deps(session, _scores({})[0], GERMANY)

    preview = drop_outside_places(deps, dry_run=True)
    assert [i for i, _ in preview] == [abroad.id, unknown.id]
    session.refresh(abroad)
    before = abroad.status
    assert before == JobStatus.NEW  # a dry run moves nothing

    assert drop_outside_places(deps) == preview
    for job in (berlin, abroad, waiting, unknown, pasted, restored):
        session.refresh(job)
    assert abroad.status == JobStatus.SKIPPED and unknown.status == JobStatus.SKIPPED
    assert abroad.fit is not None and abroad.fit["rule"] == "place"
    assert {berlin.status, waiting.status, pasted.status, restored.status} == {JobStatus.NEW}


def test_jobs_wait_until_their_page_was_tried(session: Session) -> None:
    waiting = _job(session, "Werkstudent KI", jd_text=None)
    tried = _job(session, "Praktikum KI", jd_text=None, listing={"page": {"read": False}})
    assert pending_ids(session) == [tried.id]
    assert waiting.id not in pending_ids(session)


def test_without_auto_skip_low_fits_stay_on_the_board(session: Session) -> None:
    rules = TARGETS.rules.model_copy(
        update={"filter": SETTINGS.model_copy(update={"auto_skip": False})}
    )
    job = _job(session, "Werkstudent KI im Vertrieb")
    score, _ = _scores({"Werkstudent KI im Vertrieb": (35, "werkstudent", False)})
    run_filter(_deps(session, score, Targets(rules)))
    session.refresh(job)
    assert job.status == JobStatus.NEW and job.fit is not None and job.fit["verdict"] == "out"


def test_usage_limit_pauses_and_errors_leave_jobs_unscored(session: Session) -> None:
    jobs = [_job(session, f"Werkstudent KI {i}") for i in range(BATCH_SIZE + 2)]

    def limit(request: FitRequest) -> list[JobFit]:
        raise ClaudeUsageLimit("fit", "You've hit your 5-hour limit")

    summary = run_filter(_deps(session, limit))
    assert summary.paused and len(summary.unscored) == len(jobs)
    assert all(session.get(Job, j.id).fit is None for j in jobs)  # type: ignore[union-attr]

    def broken(request: FitRequest) -> list[JobFit]:
        raise ClaudeError("fit", "invalid output")

    assert len(run_filter(_deps(session, broken)).unscored) == len(jobs)


def test_corrections_teach_and_survive_a_refilter(session: Session) -> None:
    restored = _job(session, "Werkstudent Data Engineering")
    dropped = _job(session, "Werkstudent KI Support")
    score, _ = _scores(
        {
            "Werkstudent Data Engineering": (40, "werkstudent", False),
            "Werkstudent KI Support": (70, "werkstudent", False),
        }
    )
    run_filter(_deps(session, score))
    session.refresh(restored)
    session.refresh(dropped)
    transition_job(session, restored, JobStatus.NEW, step="ui", message="Restored.")
    transition_job(
        session, dropped, JobStatus.SKIPPED, step="ui", message="Skipped from the board."
    )

    found = corrections(session)
    assert {(c.title, c.kept) for c in found} == {
        ("Werkstudent Data Engineering", True),
        ("Werkstudent KI Support", False),
    }

    assert reset_for_refilter(session) == 0  # both are his decisions now
    session.refresh(restored)
    assert restored.fit is not None and restored.status == JobStatus.NEW


def test_refilter_brings_filtered_jobs_back(session: Session) -> None:
    job = _job(session, "Werkstudent KI im Vertrieb")
    score, _ = _scores({"Werkstudent KI im Vertrieb": (35, "werkstudent", False)})
    run_filter(_deps(session, score))
    assert reset_for_refilter(session) == 1
    session.refresh(job)
    assert job.status == JobStatus.NEW and job.fit is None
    assert pending_ids(session) == [job.id]


# ---------- API ----------


@pytest.fixture
def rules_file(client: TestClient, tmp_path: Path) -> Path:
    path = tmp_path / "targets.yaml"
    path.write_text(
        "ai: [KI]\nexclude: [senior]\narbeitsagentur: {enabled: true, queries: [Werkstudent KI]}\n",
        encoding="utf-8",
    )
    client.app.dependency_overrides[targets_path] = lambda: path  # type: ignore[attr-defined]
    return path


def test_filter_settings_round_trip(client: TestClient, rules_file: Path) -> None:
    state = client.get("/api/filter").json()
    assert state["config"]["filter"]["min_fit"] == 60
    assert state["job_types"]["werkstudent"] == "Werkstudent"
    config = state["config"]
    config["filter"]["min_fit"] = 70
    config["filter"]["job_types"] = ["werkstudent", "thesis"]
    config["exclude"] = ["senior", " lead ", "senior"]
    config["locations"]["cities"] = ["Nürnberg", "Sindelfingen"]
    saved = client.put("/api/filter/settings", json=config)
    assert saved.status_code == 200, saved.text
    rules = load_targets(rules_file).rules
    assert rules.filter.min_fit == 70 and rules.filter.job_types == ["werkstudent", "thesis"]
    assert rules.exclude == ["senior", "lead"]
    assert rules.locations.cities == ["Nürnberg", "Sindelfingen"]
    assert rules.arbeitsagentur.queries == ["Werkstudent KI"]
    assert rules_file.read_text(encoding="utf-8").startswith("# Which jobs JobPilot keeps")
    assert TargetRules.model_validate(rules.model_dump())


def test_unknown_job_type_is_refused(client: TestClient, rules_file: Path) -> None:
    config = client.get("/api/filter").json()["config"]
    config["filter"]["job_types"] = ["astronaut"]
    assert client.put("/api/filter/settings", json=config).status_code == 422


def test_run_endpoint_filters_in_the_background(
    client: TestClient, rules_file: Path, engine: Any
) -> None:
    with Session(engine) as s:
        job = _job(s, "Werkstudent KI Agenten")
        job_id = job.id
    score, _seen = _scores({"Werkstudent KI Agenten": (90, "werkstudent", False)})
    deps = FilterDeps(
        session_factory=lambda: Session(engine),
        score=score,
        targets=lambda: TARGETS,
        profile=lambda: "p",
    )
    client.app.dependency_overrides[filter_deps] = lambda: deps  # type: ignore[attr-defined]
    response = client.post("/api/filter/run", json={"refilter": False})
    assert response.status_code == 202 and response.json()["running"] is True
    import time

    for _ in range(50):
        with Session(engine) as s:
            fit = s.get(Job, job_id).fit  # type: ignore[union-attr]
        if fit:
            break
        time.sleep(0.05)
    assert fit and fit["score"] == 90
    assert client.get("/api/jobs").json()[0]["fit"]["verdict"] == "in"
