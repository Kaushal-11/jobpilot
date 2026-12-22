"""Phase 9: target rules, job feeds, the watchlist agent, its API, and the Gmail filter.

Feeds go through `httpx.MockTransport`; Claude steps are fakes. Nothing leaves the machine.
"""

import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session, select

import app.watchlist.check as agent
from app.api.deps import link_resolver, target_rules
from app.api.watchlist import watchlist_deps
from app.config import PROJECT_ROOT
from app.llm.claude import ClaudeOutputInvalid, ClaudeUsageLimit
from app.models import AtsKind, CheckStatus, Job, JobSource, JobStatus, WatchlistCompany
from app.models._common import utcnow
from app.watchlist.claude_steps import CareersPage, FoundCareers, PageRead
from app.watchlist.feeds import (
    FeedError,
    Posting,
    detect_ats,
    read_ashby,
    read_greenhouse,
    read_lever,
    read_personio,
    read_smartrecruiters,
    read_workday,
)
from app.watchlist.targets import load_targets, parse_targets

RULES = """
ai: [AI, KI, ML, machine learning, NLP, speech, data scien, computer vision]
software: [software engineer, softwareentwickl]
entry_level: [junior, werkstudent, working student, intern, graduate]
exclude: [senior, lead, manager, devops]
locations:
  countries: [germany, deutschland]
  cities: [munich, münchen, berlin]
  remote_ok: true
"""
TARGETS = parse_targets(RULES)

# ---------- targets ----------


@pytest.mark.parametrize(
    ("title", "ok"),
    [
        ("Werkstudent KI (m/w/d)", True),
        ("Machine Learning Intern", True),
        ("Junior Software Engineer", True),
        ("Software Engineer", False),  # no entry-level word
        ("Senior ML Engineer", False),
        ("AI Operations Manager", False),
        ("Werkstudent DevOps", False),
        ("Kiel Office Assistant", False),  # "KI" only as a whole word
        ("Invoice Clerk", False),  # "voice"-like words only at a word start
        ("Data Scientist (all genders)", True),
    ],
)
def test_title_rules(title: str, ok: bool) -> None:
    assert TARGETS.title(title).ok is ok


@pytest.mark.parametrize(
    ("location", "ok", "unknown"),
    [
        ("Munich, Germany", True, False),
        ("München", True, False),
        ("Munich, Germany (remote)", True, False),
        ("Leipzig, de", True, False),  # the country code at the end
        ("DE - Kassel", True, False),
        ("Remote (DE)", True, False),
        ("deutschlandweit", True, False),
        ("Berlin, Germany; Bengaluru, India", True, False),
        ("Remote", True, True),  # no place yet: the job page decides
        ("Homeoffice", True, True),
        ("2 Locations", True, True),
        (None, True, True),
        ("Remote - EU", False, False),
        ("San Francisco (remote)", False, False),
        ("Bengaluru, BDC7C", False, False),
        ("Paris, France", False, False),
        ("Madrid, Comunidad de Madrid", False, False),  # "de" inside a name is no code
        ("Berliner Platz, Wien", False, False),  # place names match as whole words
    ],
)
def test_location_rules(location: str | None, ok: bool, unknown: bool) -> None:
    match = TARGETS.location(location)
    assert (match.ok, match.unknown) == (ok, unknown)


def test_unknown_place_fails_once_the_page_was_read() -> None:
    assert not TARGETS.place_after_page("Remote", page_read=True).ok
    unread = TARGETS.place_after_page(None, page_read=False)
    assert unread.reason == "location unknown and the job page could not be read"
    assert TARGETS.place_after_page("Berlin (Remote)", page_read=True).ok


def test_remote_off_rejects_bare_remote_and_no_places_means_anywhere() -> None:
    strict = parse_targets(RULES.replace("remote_ok: true", "remote_ok: false"))
    assert strict.location("Remote").reason == "remote jobs are turned off"
    assert strict.location("Berlin (remote)").ok
    anywhere = parse_targets("ai: [AI]\n")
    assert anywhere.location("San Francisco").ok and not anywhere.location(None).unknown


def test_job_needs_title_and_location() -> None:
    assert TARGETS.job("ML Intern", "Berlin").ok
    assert not TARGETS.job("ML Intern", "London, UK").ok
    assert "title has 'senior'" in TARGETS.job("Senior ML", "Berlin").reason


def test_targets_file_reloads_after_an_edit(tmp_path: Path) -> None:
    path = tmp_path / "targets.yaml"
    path.write_text(RULES, encoding="utf-8")
    assert not load_targets(path).title("Robotics Engineer").ok
    path.write_text(RULES.replace("computer vision]", "computer vision, robotics]"), "utf-8")
    import os

    os.utime(path, (path.stat().st_atime, path.stat().st_mtime + 5))
    assert load_targets(path).title("Robotics Engineer").ok


def test_shipped_targets_file_is_valid() -> None:
    rules = load_targets(PROJECT_ROOT / "examples" / "data" / "targets.yaml")
    assert rules.title("Werkstudent Machine Learning (m/w/d)").ok


# ---------- feeds ----------


def _client(routes: dict[str, Any], seen: list[httpx.Request] | None = None) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        key = f"{request.method} {request.url.copy_with(query=None)}"
        if key not in routes:
            return httpx.Response(404)
        body = routes[key]
        if callable(body):
            body = body(request)
        if isinstance(body, httpx.Response):
            return body
        if isinstance(body, str):
            return httpx.Response(200, text=body)
        return httpx.Response(200, json=body)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_greenhouse() -> None:
    client = _client(
        {
            "GET https://boards-api.greenhouse.io/v1/boards/lumora/jobs": {
                "jobs": [
                    {
                        "title": "ML Intern",
                        "absolute_url": "https://job-boards.greenhouse.io/lumora/jobs/1",
                        "location": {"name": "Berlin"},
                    },
                    {"title": "No link"},
                ]
            }
        }
    )
    assert read_greenhouse(client, "https://job-boards.greenhouse.io/lumora") == [
        Posting("ML Intern", "https://job-boards.greenhouse.io/lumora/jobs/1", "Berlin")
    ]
    # Embed and API links name the same board.
    expected = read_greenhouse(client, "https://job-boards.greenhouse.io/lumora")
    assert read_greenhouse(client, "https://boards.greenhouse.io/embed/job_board?for=lumora") == (
        expected
    )
    assert read_greenhouse(client, "https://boards-api.greenhouse.io/v1/boards/lumora/jobs") == (
        expected
    )


def test_lever_and_ashby() -> None:
    client = _client(
        {
            "GET https://api.eu.lever.co/v0/postings/lumora": [
                {
                    "text": "NLP Werkstudent",
                    "hostedUrl": "https://jobs.eu.lever.co/lumora/abc",
                    "categories": {"location": "Munich"},
                }
            ],
            "GET https://api.ashbyhq.com/posting-api/job-board/lumora": {
                "jobs": [
                    {
                        "title": "AI Engineer",
                        "jobUrl": "https://jobs.ashbyhq.com/lumora/x",
                        "location": "Berlin",
                        "isRemote": True,
                    }
                ]
            },
        }
    )
    lever = read_lever(client, "https://jobs.eu.lever.co/lumora")
    assert lever == [Posting("NLP Werkstudent", "https://jobs.eu.lever.co/lumora/abc", "Munich")]
    ashby = read_ashby(client, "https://jobs.ashbyhq.com/lumora")
    assert ashby[0].location == "Berlin (remote)"


PERSONIO_XML = """<?xml version="1.0" encoding="UTF-8"?>
<workzag-jobs>
  <position><id>123</id><office>Munich</office><name>Werkstudent KI</name></position>
  <position><id></id><name>No id</name></position>
</workzag-jobs>"""


def test_personio() -> None:
    client = _client({"GET https://lumora.jobs.personio.de/xml": PERSONIO_XML})
    assert read_personio(client, "https://lumora.jobs.personio.de/") == [
        Posting("Werkstudent KI", "https://lumora.jobs.personio.de/job/123", "Munich")
    ]


def test_personio_with_a_doctype_is_refused() -> None:
    evil = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><workzag-jobs/>'
    client = _client({"GET https://lumora.jobs.personio.de/xml": evil})
    with pytest.raises(FeedError, match="DOCTYPE"):
        read_personio(client, "https://lumora.jobs.personio.de")


def test_smartrecruiters_pages_and_germany_only() -> None:
    seen: list[httpx.Request] = []

    def page(request: httpx.Request) -> dict[str, Any]:
        offset = int(request.url.params["offset"])
        content = [
            {
                "id": str(offset + i),
                "name": f"ML Intern {offset + i}",
                "location": {"city": "Munich", "country": "de"},
            }
            for i in range(100 if offset == 0 else 30)
        ]
        return {"totalFound": 130, "content": content}

    client = _client(
        {"GET https://api.smartrecruiters.com/v1/companies/BoschGroup/postings": page}, seen
    )
    postings = read_smartrecruiters(client, "https://jobs.smartrecruiters.com/BoschGroup")
    assert len(postings) == 130
    assert postings[0].url == "https://jobs.smartrecruiters.com/BoschGroup/0"
    assert postings[0].location == "Munich, de"
    assert all(r.url.params["country"] == "de" for r in seen) and len(seen) == 2


@pytest.fixture(autouse=True)
def no_workday_pauses(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Workday pacing sleeps; tests record the pauses instead."""
    pauses: list[float] = []
    monkeypatch.setattr("app.watchlist.feeds._sleep", pauses.append)
    return pauses


def test_workday_backs_off_on_429_and_keeps_what_it_read(no_workday_pauses: list[float]) -> None:
    calls = 0

    def jobs(request: httpx.Request) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"jobPostings": [{"title": "AI Intern", "externalPath": "/job/M/AI_1"}]}
        return httpx.Response(429)

    client = _client({"POST https://acme.wd3.myworkdayjobs.com/wday/cxs/acme/Ext/jobs": jobs})
    postings = read_workday(client, "https://acme.wd3.myworkdayjobs.com/Ext")
    assert [p.title for p in postings] == ["AI Intern"]
    assert calls == 3  # first page, then one 429 and one retry after backing off
    assert no_workday_pauses == [2.0, 20.0]

    always = _client(
        {"POST https://acme.wd3.myworkdayjobs.com/wday/cxs/acme/Ext/jobs": httpx.Response(429)}
    )
    with pytest.raises(FeedError, match="429"):
        read_workday(always, "https://acme.wd3.myworkdayjobs.com/Ext")


def test_workday_searches_target_words() -> None:
    bodies: list[dict[str, Any]] = []

    def jobs(request: httpx.Request) -> dict[str, Any]:
        body = json.loads(request.content)
        bodies.append(body)
        if body["searchText"] == "AI" and body["offset"] == 0:
            return {
                "jobPostings": [
                    {
                        "title": "AI Werkstudent",
                        "externalPath": "/job/Munich/AI-Werkstudent_R1",
                        "locationsText": "Munich",
                    }
                ]
            }
        return {"jobPostings": []}

    client = _client(
        {"POST https://nvidia.wd5.myworkdayjobs.com/wday/cxs/nvidia/External/jobs": jobs}
    )
    postings = read_workday(client, "https://nvidia.wd5.myworkdayjobs.com/en-US/External")
    assert postings == [
        Posting(
            "AI Werkstudent",
            "https://nvidia.wd5.myworkdayjobs.com/External/job/Munich/AI-Werkstudent_R1",
            "Munich",
        )
    ]
    assert {b["searchText"] for b in bodies} >= {"AI", "Werkstudent"}


def test_feed_errors_are_readable() -> None:
    client = _client({})
    with pytest.raises(FeedError, match="404"):
        read_greenhouse(client, "https://boards.greenhouse.io/nobody")
    with pytest.raises(FeedError, match="looks like"):
        read_workday(client, "https://careers.example.com/jobs")


@pytest.mark.parametrize(
    ("url", "kind"),
    [
        ("https://job-boards.greenhouse.io/x", AtsKind.GREENHOUSE),
        ("https://jobs.lever.co/x", AtsKind.LEVER),
        ("https://jobs.ashbyhq.com/x", AtsKind.ASHBY),
        ("https://x.jobs.personio.de", AtsKind.PERSONIO),
        ("https://jobs.smartrecruiters.com/X", AtsKind.SMARTRECRUITERS),
        ("https://x.wd3.myworkdayjobs.com/Ext", AtsKind.WORKDAY),
        ("https://www.bmwgroup.jobs/de/en/jobs.html", AtsKind.HTML),
    ],
)
def test_detect_ats(url: str, kind: AtsKind) -> None:
    assert detect_ats(url) == kind


# ---------- Claude step outputs ----------


def test_discovery_needs_a_source_and_no_job_board() -> None:
    ok = FoundCareers(
        company="n8n",
        careers_url="https://jobs.ashbyhq.com/n8n",
        source_url="https://n8n.io/careers",
    )
    assert ok.careers_url is not None
    with pytest.raises(ValueError, match="source_url"):
        FoundCareers(company="n8n", careers_url="https://jobs.ashbyhq.com/n8n")
    with pytest.raises(ValueError, match="job board"):
        FoundCareers(
            company="X",
            careers_url="https://www.linkedin.com/company/x/jobs",
            source_url="https://x.de",
        )
    assert FoundCareers(company="X", careers_url=None, note="unclear").careers_url is None


def test_careers_page_links_must_be_http() -> None:
    with pytest.raises(ValueError):
        CareersPage.model_validate({"postings": [{"title": "ML Intern", "url": "javascript:x"}]})


def test_careers_page_keeps_only_known_feed_links() -> None:
    feed = "https://acme.wd3.myworkdayjobs.com/External"
    assert CareersPage.model_validate({"feed_url": feed}).feed_url == feed
    assert CareersPage.model_validate({"feed_url": "https://acme.example/jobs"}).feed_url is None
    assert CareersPage.model_validate({"feed_url": ""}).feed_url is None


# ---------- the agent ----------


GH = "https://boards-api.greenhouse.io/v1/boards/lumora/jobs"
GH_BOARD = "https://job-boards.greenhouse.io/lumora"


def _gh_jobs(*titles_and_places: tuple[str, str]) -> dict[str, Any]:
    return {
        "jobs": [
            {
                "title": t,
                "absolute_url": f"https://job-boards.greenhouse.io/lumora/jobs/{i}",
                "location": {"name": loc},
            }
            for i, (t, loc) in enumerate(titles_and_places)
        ]
    }


class Fakes:
    def __init__(self) -> None:
        self.routes: dict[str, Any] = {
            f"GET {GH}": _gh_jobs(
                ("Werkstudent KI", "Munich"),
                ("Senior ML Engineer", "Munich"),
                ("ML Intern", "London, UK"),
                ("Junior Software Engineer", "Berlin"),
            )
        }
        self.pages: list[tuple[str, str]] = []
        self.page_result: PageRead | Exception = PageRead(
            [Posting("NLP Intern", "https://careers.siemens.example/job/9", "Erlangen, Germany")]
        )
        self.discovered: list[list[str]] = []
        self.avoided: list[dict[str, str]] = []
        self.discover_result: Callable[[Sequence[str]], list[FoundCareers]] = lambda names: [
            FoundCareers(company=n, careers_url=None, note="not found") for n in names
        ]
        self.notes: list[tuple[str, str]] = []

    def read_page(self, company: str, url: str) -> PageRead:
        self.pages.append((company, url))
        if isinstance(self.page_result, Exception):
            raise self.page_result
        return self.page_result

    def discover(self, names: Sequence[str], avoid: Mapping[str, str]) -> list[FoundCareers]:
        self.discovered.append(list(names))
        self.avoided.append(dict(avoid))
        return self.discover_result(names)

    def notify(self, subject: str, text: str) -> bool:
        self.notes.append((subject, text))
        return True

    def deps(self, engine: Engine) -> agent.WatchlistDeps:
        return agent.WatchlistDeps(
            session_factory=lambda: Session(engine),
            client=lambda: _client(self.routes),
            read_page=self.read_page,
            discover=self.discover,
            targets=lambda: TARGETS,
            notify=self.notify,
            frontend_base_url="http://ui.test",
        )


@pytest.fixture
def fakes() -> Fakes:
    return Fakes()


def _add(session: Session, name: str, url: str | None, ats: AtsKind | None = None) -> int:
    company = WatchlistCompany(
        company=name, careers_url=url, ats=ats or (detect_ats(url) if url else AtsKind.HTML)
    )
    session.add(company)
    session.commit()
    assert company.id is not None
    return company.id


def _jobs(engine: Engine) -> list[Job]:
    with Session(engine) as s:
        return list(s.exec(select(Job).order_by(Job.id)).all())  # type: ignore[arg-type]


def test_check_adds_matching_jobs_with_details(
    engine: Engine, session: Session, fakes: Fakes
) -> None:
    cid = _add(session, "Lumora", "https://job-boards.greenhouse.io/lumora")
    summary = agent.check_all(fakes.deps(engine))
    jobs = _jobs(engine)
    assert [(j.role, j.company, j.location, j.source) for j in jobs] == [
        ("Werkstudent KI", "Lumora", "Munich", JobSource.WATCHLIST),
        ("Junior Software Engineer", "Lumora", "Berlin", JobSource.WATCHLIST),
    ]
    assert all(j.status == JobStatus.NEW for j in jobs)
    company = session.get(WatchlistCompany, cid)
    assert company is not None
    session.refresh(company)
    assert company.last_status == CheckStatus.OK and company.last_found == 4
    assert company.last_matched == 2
    assert company.last_new_job_ids == [j.id for j in jobs]
    assert summary.created == 2
    subject, text = fakes.notes[0]
    assert subject == "JobPilot: 2 new watchlist matches"
    assert f"Werkstudent KI  http://ui.test/jobs/{jobs[0].id}" in text


def test_second_check_adds_nothing_and_sends_no_email(
    engine: Engine, session: Session, fakes: Fakes
) -> None:
    _add(session, "Lumora", "https://job-boards.greenhouse.io/lumora")
    agent.check_all(fakes.deps(engine))
    summary = agent.check_all(fakes.deps(engine))
    assert summary.created == 0 and len(fakes.notes) == 1
    assert len(_jobs(engine)) == 2


def test_html_pages_are_read_by_claude_at_most_every_3_days(
    engine: Engine, session: Session, fakes: Fakes
) -> None:
    cid = _add(session, "Siemens", "https://careers.siemens.example/search?q=ai")
    agent.check_all(fakes.deps(engine))
    agent.check_all(fakes.deps(engine))
    assert len(fakes.pages) == 1  # second run: not due
    assert [j.role for j in _jobs(engine)] == ["NLP Intern"]

    company = session.get(WatchlistCompany, cid)
    assert company is not None
    company.last_checked_at = utcnow() - timedelta(days=4)
    session.add(company)
    session.commit()
    agent.check_all(fakes.deps(engine))
    assert len(fakes.pages) == 2
    agent.check_all(fakes.deps(engine), force=True)
    assert len(fakes.pages) == 3


def test_one_broken_company_does_not_stop_the_others(
    engine: Engine, session: Session, fakes: Fakes
) -> None:
    bad = _add(session, "Broken", "https://boards.greenhouse.io/broken")
    _add(session, "Lumora", "https://job-boards.greenhouse.io/lumora")
    no_url = _add(session, "Nolink", None)
    summary = agent.check_all(fakes.deps(engine))
    by_name = {r.company: r for r in summary.results}
    assert by_name["Broken"].status == CheckStatus.ERROR
    assert by_name["Lumora"].status == CheckStatus.OK
    assert by_name["Nolink"].status == CheckStatus.NEEDS_URL
    company = session.get(WatchlistCompany, bad)
    assert company is not None
    session.refresh(company)
    assert company.last_error is not None and "404" in company.last_error
    nolink = session.get(WatchlistCompany, no_url)
    assert nolink is not None and nolink.last_status == CheckStatus.NEEDS_URL


def test_claude_usage_limit_pauses_the_run(engine: Engine, session: Session, fakes: Fakes) -> None:
    _add(session, "A Siemens", "https://careers.siemens.example/a")
    _add(session, "B Lumora", "https://job-boards.greenhouse.io/lumora")
    fakes.page_result = ClaudeUsageLimit("watchlist_page", "limit")
    summary = agent.check_all(fakes.deps(engine))
    assert summary.paused is not None
    assert summary.results == []  # B waits for the next run
    assert _jobs(engine) == []


def test_page_without_postings_needs_a_manual_check(
    engine: Engine, session: Session, fakes: Fakes
) -> None:
    cid = _add(session, "Accenture", "https://careers.accenture.example/de")
    fakes.page_result = PageRead([], "The listings load with JavaScript.")
    result = agent.check_all(fakes.deps(engine)).results[0]
    assert result.status == CheckStatus.MANUAL
    assert result.error is not None and "yourself" in result.error
    assert "JavaScript" in result.error

    # Not read again by the daily run for 14 days, unless forced.
    company = session.get(WatchlistCompany, cid)
    assert company is not None
    company.last_checked_at = utcnow() - timedelta(days=5)
    session.add(company)
    session.commit()
    agent.check_all(fakes.deps(engine))
    assert len(fakes.pages) == 1
    company.last_checked_at = utcnow() - timedelta(days=15)
    session.add(company)
    session.commit()
    agent.check_all(fakes.deps(engine))
    assert len(fakes.pages) == 2

    fakes.page_result = ClaudeOutputInvalid("watchlist_page", "bad json")
    result = agent.check_all(fakes.deps(engine), force=True).results[0]
    assert result.status == CheckStatus.ERROR


def test_page_that_embeds_a_feed_switches_to_it(
    engine: Engine, session: Session, fakes: Fakes
) -> None:
    cid = _add(session, "Lumora", "https://lumora.example/careers")
    fakes.page_result = PageRead([], "Jobs load with JavaScript.", GH_BOARD)
    result = agent.check_all(fakes.deps(engine)).results[0]
    assert result.status == CheckStatus.OK
    assert result.found == 4
    company = session.get(WatchlistCompany, cid)
    assert company is not None
    session.refresh(company)
    assert company.careers_url == GH_BOARD and company.ats == AtsKind.GREENHOUSE
    assert company.careers_source_url == "https://lumora.example/careers"

    # From now on the feed is read without Claude.
    agent.check_all(fakes.deps(engine), force=True)
    assert len(fakes.pages) == 1


def test_unreadable_embedded_feed_falls_back_to_the_page(
    engine: Engine, session: Session, fakes: Fakes
) -> None:
    cid = _add(session, "Siemens", "https://careers.siemens.example/a")
    fakes.page_result = PageRead(
        [Posting("NLP Intern", "https://careers.siemens.example/job/9", "Erlangen")],
        None,
        "https://boards.greenhouse.io/missing",
    )
    result = agent.check_all(fakes.deps(engine)).results[0]
    assert result.status == CheckStatus.OK and result.found == 1
    company = session.get(WatchlistCompany, cid)
    assert company is not None
    session.refresh(company)
    assert company.ats == AtsKind.HTML


def test_discover_tries_again_for_manual_pages(
    engine: Engine, session: Session, fakes: Fakes
) -> None:
    cid = _add(session, "Accenture", "https://careers.accenture.example/de")
    company = session.get(WatchlistCompany, cid)
    assert company is not None
    company.last_status = CheckStatus.MANUAL
    session.add(company)
    session.commit()

    fakes.discover_result = lambda names: [
        FoundCareers(
            company=n,
            careers_url="https://careers.accenture.example/de",
            source_url="https://accenture.example",
        )
        for n in names
    ]
    summary = agent.discover(fakes.deps(engine))
    assert fakes.avoided == [{"Accenture": "https://careers.accenture.example/de"}]
    assert summary.missing == {"Accenture": "no other careers page found"}

    fakes.discover_result = lambda names: [
        FoundCareers(
            company=n,
            careers_url="https://accenture.wd3.myworkdayjobs.com/AccentureCareers",
            source_url="https://accenture.example",
        )
        for n in names
    ]
    assert agent.discover(fakes.deps(engine)).found == ["Accenture"]
    session.refresh(company)
    assert company.ats == AtsKind.WORKDAY and company.last_status is None


def test_discover_fills_links_and_reports_misses(
    engine: Engine, session: Session, fakes: Fakes
) -> None:
    _add(session, "n8n", None)
    _add(session, "Mystery GmbH", None)
    _add(session, "Lumora", "https://job-boards.greenhouse.io/lumora")

    def answer(names: Sequence[str]) -> list[FoundCareers]:
        return [
            FoundCareers(
                company=n,
                careers_url="https://jobs.ashbyhq.com/n8n" if n == "n8n" else None,
                source_url="https://n8n.io/careers" if n == "n8n" else None,
                note=None if n == "n8n" else "several companies with this name",
            )
            for n in names
        ]

    fakes.discover_result = answer
    summary = agent.discover(fakes.deps(engine))
    assert fakes.discovered == [["Mystery GmbH", "n8n"]]  # only those without a link
    assert summary.found == ["n8n"]
    assert summary.missing == {"Mystery GmbH": "several companies with this name"}
    n8n = session.exec(select(WatchlistCompany).where(WatchlistCompany.company == "n8n")).one()
    assert n8n.ats == AtsKind.ASHBY and n8n.careers_source_url == "https://n8n.io/careers"


def test_discover_never_takes_a_link_another_entry_has(
    engine: Engine, session: Session, fakes: Fakes
) -> None:
    _add(session, "Lumora", "https://job-boards.greenhouse.io/lumora")
    _add(session, "Lumora Audio", None)
    fakes.discover_result = lambda names: [
        FoundCareers(
            company=n,
            careers_url="https://job-boards.greenhouse.io/lumora",
            source_url="https://lumora.example",
        )
        for n in names
    ]
    summary = agent.discover(fakes.deps(engine))
    assert "already used" in summary.missing["Lumora Audio"]


def test_sync_yaml_adds_only_new_companies(session: Session, tmp_path: Path) -> None:
    _add(session, "SAP", "https://jobs.sap.example")
    path = tmp_path / "watchlist.yaml"
    path.write_text(
        "companies:\n"
        "  - company: sap\n    careers_url: https://other.example\n"
        "  - company: n8n\n    careers_url: https://jobs.ashbyhq.com/n8n\n    locations: Berlin\n"
        "  - company: DATEV\n",
        encoding="utf-8",
    )
    assert agent.sync_yaml(session, path) == 2
    assert agent.sync_yaml(session, path) == 0
    rows = {c.company: c for c in session.exec(select(WatchlistCompany)).all()}
    assert rows["SAP"].careers_url == "https://jobs.sap.example"  # never overwritten
    assert rows["n8n"].ats == AtsKind.ASHBY and rows["n8n"].locations == "Berlin"
    assert rows["DATEV"].careers_url is None


def test_shipped_watchlist_yaml_has_the_roadmap_companies(session: Session) -> None:
    assert agent.sync_yaml(session, PROJECT_ROOT / "examples" / "data" / "watchlist.yaml") == 58
    names = {c.company for c in session.exec(select(WatchlistCompany)).all()}
    assert {"BMW Group", "DeepL", "Cerence AI", "DATEV", "Framatome", "Allianz"} <= names


# ---------- API ----------


@pytest.fixture
def api(
    client: TestClient, engine: Engine, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    client.app.dependency_overrides[watchlist_deps] = lambda: fakes.deps(engine)  # type: ignore[attr-defined]

    def run_now(work: Callable[[], object]) -> bool:
        work()
        return True

    monkeypatch.setattr(agent, "start_in_background", run_now)
    monkeypatch.setattr(agent, "sync_yaml", lambda session, path=None: 0)
    yield client


def test_add_company_without_link_and_with_auto_feed_type(api: TestClient) -> None:
    created = api.post("/api/watchlist", json={"company": "DATEV", "locations": "Nuremberg"})
    assert created.status_code == 201 and created.json()["careers_url"] is None
    gh = api.post(
        "/api/watchlist",
        json={"company": "Lumora", "careers_url": "https://job-boards.greenhouse.io/lumora"},
    ).json()
    assert gh["ats"] == "greenhouse" and gh["last_new_job_ids"] == []
    patched = api.patch(
        f"/api/watchlist/{created.json()['id']}", json={"careers_url": "https://x.jobs.personio.de"}
    )
    assert patched.json()["ats"] == "personio"
    assert patched.json()["careers_source_url"] == "added by you"


def test_check_one_and_all(api: TestClient, fakes: Fakes) -> None:
    gh = api.post(
        "/api/watchlist",
        json={"company": "Lumora", "careers_url": "https://job-boards.greenhouse.io/lumora"},
    ).json()
    res = api.post(f"/api/watchlist/{gh['id']}/check")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok" and body["found"] == 4 and len(body["created"]) == 2
    assert body["company"]["last_new_job_ids"] == body["created"]
    first = api.post("/api/watchlist/check", json={})  # n8n's hourly call
    assert first.status_code == 202 and first.json()["started"] is True
    idle = {"started": False, "running": False, "skipped": None}
    assert api.get("/api/watchlist/run").json() == idle
    # The next hourly call the same day starts nothing.
    again = api.post("/api/watchlist/check", json={"force": False}).json()
    assert again == {"started": False, "running": False, "skipped": "Already checked today."}
    # A person can always check again.
    assert api.post("/api/watchlist/check", json={"manual": True}).json()["started"] is True


def test_check_all_while_running(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent, "start_in_background", lambda work: False)
    assert client.post("/api/watchlist/check", json={"manual": True}).status_code == 409
    scheduled = client.post("/api/watchlist/check").json()
    assert scheduled["started"] is False and "already going" in scheduled["skipped"]


def test_discover_one(api: TestClient, fakes: Fakes) -> None:
    entry = api.post("/api/watchlist", json={"company": "n8n"}).json()
    assert api.post(f"/api/watchlist/{entry['id']}/discover").status_code == 404
    fakes.discover_result = lambda names: [
        FoundCareers(
            company=n, careers_url="https://jobs.ashbyhq.com/n8n", source_url="https://n8n.io"
        )
        for n in names
    ]
    found = api.post(f"/api/watchlist/{entry['id']}/discover").json()
    assert found["careers_url"] == "https://jobs.ashbyhq.com/n8n" and found["ats"] == "ashby"


def test_watchlist_workflow_file() -> None:
    raw = (PROJECT_ROOT / "n8n" / "workflows" / "watchlist.json").read_text(encoding="utf-8")
    workflow = json.loads(raw)
    assert workflow["active"] is False and '"credentials"' not in raw and "@" not in raw
    http = next(n for n in workflow["nodes"] if n["type"] == "n8n-nodes-base.httpRequest")
    assert http["parameters"]["url"].endswith("/api/watchlist/check")
    schedule = next(n for n in workflow["nodes"] if n["type"] == "n8n-nodes-base.scheduleTrigger")
    assert schedule["parameters"]["rule"]["interval"][0] == {"field": "hours", "hoursInterval": 1}
    assert json.loads(http["parameters"]["jsonBody"]) == {"force": False}  # not manual


# ---------- Gmail alerts: target filter ----------

CLICK = "https://click.stepstone.de/f/a/"


def test_gmail_jobs_that_are_not_target_roles_are_added_skipped(client: TestClient) -> None:
    client.app.dependency_overrides[target_rules] = lambda: TARGETS  # type: ignore[attr-defined]
    html = (
        '<a href="https://www.linkedin.com/jobs/view/4000000001/">Werkstudent KI</a>'
        '<a href="https://www.linkedin.com/jobs/view/4000000002/">Senior Java Developer</a>'
        '<a href="https://www.linkedin.com/jobs/view/4000000003/"><img src="x.png"></a>'
    )
    body = client.post("/api/jobs/ingest-email", json={"message_id": "m1", "html": html}).json()
    assert len(body["created"]) == 3 and body["not_target"] == 1
    jobs = {j["url"]: j for j in client.get("/api/jobs").json()}
    assert jobs["https://www.linkedin.com/jobs/view/4000000001/"]["status"] == "new"
    skipped = jobs["https://www.linkedin.com/jobs/view/4000000002/"]
    assert skipped["status"] == "skipped" and skipped["role"] == "Senior Java Developer"
    events = client.get(f"/api/jobs/{skipped['id']}/events").json()
    assert "Not a target role" in events[-1]["message"]
    # No title known: kept, the agent reads it when the user starts it.
    assert jobs["https://www.linkedin.com/jobs/view/4000000003/"]["status"] == "new"


def test_stepstone_titles_are_filtered_too(client: TestClient) -> None:
    client.app.dependency_overrides[target_rules] = lambda: TARGETS  # type: ignore[attr-defined]
    client.app.dependency_overrides[link_resolver] = lambda: (  # type: ignore[attr-defined]
        lambda links: {
            link.url: f"https://www.stepstone.de/stellenangebote----{1000000 + i}-inline.html"
            for i, link in enumerate(links)
        }
    )
    html = (
        f'<a href="{CLICK}a">Werkstudent DevOps (m/w/d)</a>'
        f'<a href="{CLICK}b">AI Engineer Intern</a>'
    )
    body = client.post("/api/jobs/ingest-email", json={"message_id": "m2", "html": html}).json()
    assert body["not_target"] == 1
    statuses = {j["role"]: j["status"] for j in client.get("/api/jobs").json()}
    assert statuses == {"Werkstudent DevOps (m/w/d)": "skipped", "AI Engineer Intern": "new"}


def test_replace_keeps_deps_frozen(engine: Engine, fakes: Fakes) -> None:
    deps = replace(fakes.deps(engine), html_every=timedelta(days=1))
    assert deps.html_every == timedelta(days=1)


def test_browser_feed_is_used_before_claude(engine: Engine, session: Session, fakes: Fakes) -> None:
    import dataclasses

    _add(session, "Lumora", "https://lumora.example/careers")
    rendered: list[str] = []

    def render_page(company: str, url: str) -> PageRead:
        rendered.append(url)
        return PageRead([], "The page loads its jobs from a job feed.", GH_BOARD)

    deps = dataclasses.replace(fakes.deps(engine), render_page=render_page)
    result = agent.check_all(deps).results[0]
    assert result.status == CheckStatus.OK and result.found == 4
    assert rendered == ["https://lumora.example/careers"]
    assert fakes.pages == []  # Claude WebFetch was not needed
