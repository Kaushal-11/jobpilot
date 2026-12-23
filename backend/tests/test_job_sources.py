# ruff: noqa: E501  (sample emails and pages are kept on one line)
"""Phase 11: alert-email job blocks, XING links, job-page readers, the Bundesagentur
search and the background prefetch. No real network, browser or Claude."""

import base64
import json
from collections.abc import Callable
from datetime import date
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.deps import link_resolver, page_prefetcher, target_rules
from app.models import Job, JobCreate, JobEvent, JobSource, JobStatus
from app.services import ba_search
from app.services.jobs import JobHints, create_job, fill_from_page, ingest_urls
from app.services.prefetch import PrefetchDeps, prefetch_jobs
from app.sources import arbeitsagentur as ba
from app.tools.alert_cards import Provider, normalise_title, parse_alert_cards
from app.tools.alert_links import TrackingLink
from app.tools.browser import BrowserError, RenderedPage
from app.tools.dates import JobDates
from app.tools.fetch import FetchResult, PageReaders, read_job_page
from app.tools.html_text import html_to_text
from app.tools.jobposting import find_job_posting
from app.tools.redirects import resolve_alert_links, xing_job_from_location
from app.watchlist.targets import parse_targets

LONG = "Du entwickelst LLM-Agenten mit Python und PyTorch. " * 20

# ---------- emails, in the layouts of real alerts (companies are made up) ----------

STEPSTONE_TEXT = """Deine neuesten Job-Matches
Empfehlungen für heute

Werkstudent (m/w/d) KI &amp; Automatisierung
https://click.stepstone.de/f/a/AAA~~/one
Lumora GmbH
Nürnberg
Homeoffice möglich, Teilzeit

Passt gut

Praktikant*in Data Engineering und Ma...
https://click.stepstone.de/f/a/BBB~~/two
Nordwerk AG
München
Teilzeit, Vollzeit
50.000 - 80.000 €/Jahr (geschätzt für Vollzeit)

Alle Jobs ansehen
https://click.stepstone.de/f/a/CCC~~/all

E-Mail-Einstellungen verwalten
https://click.stepstone.de/f/a/DDD~~/settings
"""

XING_TEXT = """View message in browser: https://www.xing.com/m/TOKEN0

----------------------------------------

Be an early applicant
Praktikum Künstliche Intelligenz und KI-Agenten (m/w/d)
=> https://www.xing.com/m/TOKEN1

Lumora GmbH
Erlangen

Preferred disciplinePreferred industry
For students

----------------------------------------

Senior AI / ML Engineer (w/m/d)
=> https://www.xing.com/m/TOKEN2

Nordwerk AG
Nürnberg

75,000 € - 95,000 €Preferred discipline
Full-time

----------------------------------------

Show all recommendations:
=> https://www.xing.com/m/TOKEN3

----------------------------------------
Actively looking for a job:
=> https://www.xing.com/m/TOKEN4
----------------------------------------
"""

INDEED_TEXT = """Hi, here are new jobs.

AI Automation Specialist (m/w/d)
Lumora GmbH - Jever
€ 32.000 - € 50.000 a year
Responsive employer
Easily apply
Programmier-Grundkenntnisse, z. B. JavaScript, Python oder SQL und ein Verständnis für Schnittstellen.

https://de.indeed.com/pagead/clk/dl?from=email&jrtk=abc&ad=xyz

Werkstudent (m/w/d) Machine Learning
Nordwerk AG - Erlangen
From € 17 an hour

https://de.indeed.com/pagead/clk/dl?from=email&jrtk=def&ad=uvw

Terms: https://de.indeed.com/legal?hl=en#tos
"""


def test_stepstone_cards_carry_company_place_and_job_type() -> None:
    cards = parse_alert_cards(STEPSTONE_TEXT)
    assert [c.title for c in cards] == [
        "Werkstudent (m/w/d) KI & Automatisierung",
        "Praktikant*in Data Engineering und Ma...",
    ]
    first, second = cards
    assert first.provider is Provider.STEPSTONE
    assert (first.company, first.location) == ("Lumora GmbH", "Nürnberg")
    assert first.details == ["Homeoffice möglich, Teilzeit"]
    assert not first.title_truncated and second.title_truncated
    assert second.details[-1].startswith("50.000")


def test_xing_cards_skip_badges_and_footer_links() -> None:
    cards = parse_alert_cards(XING_TEXT)
    assert [c.title for c in cards] == [
        "Praktikum Künstliche Intelligenz und KI-Agenten (m/w/d)",
        "Senior AI / ML Engineer (w/m/d)",
    ]
    assert cards[0].link == "https://www.xing.com/m/TOKEN1"
    assert (cards[0].company, cards[0].location) == ("Lumora GmbH", "Erlangen")
    assert cards[0].details == ["For students"]
    assert cards[1].details == ["75,000 € - 95,000 €", "Full-time"]


def test_indeed_cards_split_company_and_place() -> None:
    cards = parse_alert_cards(INDEED_TEXT)
    assert [(c.title, c.company, c.location) for c in cards] == [
        ("AI Automation Specialist (m/w/d)", "Lumora GmbH", "Jever"),
        ("Werkstudent (m/w/d) Machine Learning", "Nordwerk AG", "Erlangen"),
    ]
    assert cards[0].details == ["€ 32.000 - € 50.000 a year"]
    assert cards[0].snippet and cards[0].snippet.startswith("Programmier")
    assert cards[1].details == ["From € 17 an hour"]


def test_no_text_means_no_cards() -> None:
    assert parse_alert_cards(None) == []
    assert parse_alert_cards("Hello\nhttps://example.com/x\n") == []


def test_same_title_in_different_gender_notations() -> None:
    a = normalise_title("Werkstudent*in KI (m/w/d)")
    assert a == normalise_title("Werkstudent KI (w/m/d)") == normalise_title("Werkstudent:in KI")


# ---------- XING links ----------


def test_xing_job_address_from_sign_in_redirect() -> None:
    location = (
        "https://login.xing.com/continue?level=loggedout&dest_url="
        "https%3A%2F%2Fwww.xing.com%2Fjobs%2Ferlangen-werkstudent-ki-123456789%3Fik%3Dx"
    )
    assert xing_job_from_location(location) == (
        "https://www.xing.com/jobs/erlangen-werkstudent-ki-123456789"
    )
    assert xing_job_from_location("https://www.xing.com/jobs/search?k=ai") is None
    assert xing_job_from_location("https://evil.example/jobs/x-1") is None


def test_xing_click_link_is_resolved_from_the_header_only() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        dest = "https%3A%2F%2Fwww.xing.com%2Fjobs%2Fmuenchen-praktikum-ai-987654321"
        return httpx.Response(
            302, headers={"location": f"https://login.xing.com/continue?dest_url={dest}"}
        )

    links = [TrackingLink("https://www.xing.com/m/TOKEN1", "Praktikum AI")]
    resolved = resolve_alert_links(links, transport=httpx.MockTransport(handler))
    assert resolved == {
        "https://www.xing.com/m/TOKEN1": "https://www.xing.com/jobs/muenchen-praktikum-ai-987654321"
    }
    assert requested == ["https://www.xing.com/m/TOKEN1"]  # the sign-in page is never opened


def test_other_xing_pages_are_never_requested() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"must not request {request.url}")

    links = [TrackingLink("https://www.xing.com/profile/someone", "Profile link")]
    assert resolve_alert_links(links, transport=httpx.MockTransport(handler)) == {}


# ---------- schema.org JobPosting ----------


def _ld_page(data: Any) -> str:
    return (
        f'<html><head><script type="application/ld+json">{json.dumps(data)}</script></head></html>'
    )


def test_job_posting_data_is_read_from_a_graph() -> None:
    page = _ld_page(
        {
            "@context": "https://schema.org",
            "@graph": [
                {"@type": "Organization", "name": "Lumora"},
                {
                    "@type": "JobPosting",
                    "title": "Werkstudent KI (m/w/d)",
                    "description": "<p>Du baust <strong>RAG</strong>-Systeme.</p><ul><li>Python</li><li>LLMs</li></ul>",
                    "hiringOrganization": {"@type": "Organization", "name": "Lumora GmbH"},
                    "jobLocation": [{"address": {"addressLocality": "Nürnberg"}}],
                    "employmentType": ["PART_TIME", "INTERN"],
                },
            ],
        }
    )
    posting = find_job_posting(page)
    assert posting is not None
    assert (posting.title, posting.company, posting.location) == (
        "Werkstudent KI (m/w/d)",
        "Lumora GmbH",
        "Nürnberg",
    )
    assert posting.description == "Du baust RAG-Systeme.\n\n- Python\n- LLMs"
    assert posting.employment_type == "PART_TIME, INTERN"


def test_pages_without_job_posting_data() -> None:
    assert find_job_posting("<html><body>Jobs</body></html>") is None
    assert find_job_posting(_ld_page({"@type": "JobPosting", "title": "x"})) is None
    assert find_job_posting('<script type="application/ld+json">{broken</script>') is None


def test_html_to_text_handles_escaped_descriptions() -> None:
    assert html_to_text("&lt;p&gt;Hallo &amp;amp; Welt&lt;/p&gt;") == "Hallo & Welt"
    assert html_to_text("Plain &amp; simple") == "Plain & simple"


# ---------- reading a job page ----------

POSTING_PAGE = _ld_page(
    {
        "@type": "JobPosting",
        "title": "Werkstudent Machine Learning (m/w/d)",
        "description": LONG,
        "hiringOrganization": {"name": "Lumora GmbH"},
        "jobLocation": {"address": {"addressLocality": "Erlangen"}},
    }
)


class Calls:
    def __init__(self) -> None:
        self.log: list[str] = []

    def readers(
        self,
        *,
        http: str | None = None,
        rendered: RenderedPage | Exception | None = None,
        claude: FetchResult | None = None,
        detail: ba.BaDetail | None = None,
    ) -> PageReaders:
        def http_get(url: str) -> str | None:
            self.log.append("http")
            return http

        def render(url: str) -> RenderedPage:
            self.log.append("browser")
            if isinstance(rendered, Exception):
                raise rendered
            if rendered is None:
                raise BrowserError("no browser in this test")
            return rendered

        def ask_claude(url: str) -> FetchResult:
            self.log.append("claude")
            return claude or FetchResult(ok=False, reason="login required")

        def ba_detail(ref: str) -> ba.BaDetail:
            self.log.append(f"ba:{ref}")
            if detail is None:
                raise ba.ArbeitsagenturError("down")
            return detail

        return PageReaders(http_get=http_get, render=render, ba_detail=ba_detail, claude=ask_claude)


def test_page_data_from_a_plain_request_needs_no_browser_or_claude() -> None:
    calls = Calls()
    result = read_job_page("https://jobs.example.com/1", calls.readers(http=POSTING_PAGE))
    assert result.ok and result.method == "page data"
    assert result.title == "Werkstudent Machine Learning (m/w/d)"
    assert (result.company, result.location) == ("Lumora GmbH", "Erlangen")
    assert calls.log == ["http"]


def test_stepstone_goes_to_the_browser_first() -> None:
    calls = Calls()
    page = RenderedPage(url="u", status=200, html=POSTING_PAGE, text="")
    result = read_job_page(
        "https://www.stepstone.de/stellenangebote----123456-inline.html",
        calls.readers(http=POSTING_PAGE, rendered=page),
    )
    assert result.method == "browser page data"
    assert calls.log == ["browser"]


def test_claude_reads_pages_without_job_data() -> None:
    calls = Calls()
    page = RenderedPage(url="u", status=200, html="<html></html>", text="short")
    claude = FetchResult(ok=True, jd_text=LONG)
    result = read_job_page(
        "https://jobs.example.com/2", calls.readers(rendered=page, claude=claude)
    )
    assert result.ok and result.method == "claude"
    assert calls.log == ["http", "browser", "claude"]


def test_browser_text_is_the_last_resort() -> None:
    calls = Calls()
    page = RenderedPage(url="u", status=200, html="<html></html>", text=LONG)
    result = read_job_page("https://jobs.example.com/3", calls.readers(rendered=page))
    assert result.ok and result.method == "browser text"
    assert calls.log == ["http", "browser", "claude"]


def test_without_claude_the_reader_stops_after_the_browser() -> None:
    calls = Calls()
    page = RenderedPage(url="u", status=200, html="<html></html>", text=LONG)
    result = read_job_page(
        "https://jobs.example.com/4", calls.readers(rendered=page), use_claude=False
    )
    assert not result.ok
    assert calls.log == ["http", "browser"]


def test_nothing_readable_gives_the_reasons() -> None:
    calls = Calls()
    result = read_job_page("https://jobs.example.com/5", calls.readers())
    assert not result.ok
    assert "no browser in this test" in (result.reason or "")
    assert "login required" in (result.reason or "")


def test_ba_links_use_the_ba_service() -> None:
    calls = Calls()
    detail = ba.BaDetail("Werkstudent KI", "Lumora GmbH", "Nürnberg", LONG, ["Teilzeit"])
    url = ba.job_url("13635-66d6ecbe_JB5304691-S")
    result = read_job_page(url, calls.readers(detail=detail))
    assert result.ok and result.method == "arbeitsagentur"
    assert result.jd_text and result.jd_text.startswith("Werkstudent KI\nLumora GmbH")
    assert calls.log == ["ba:13635-66d6ecbe_JB5304691-S"]


def test_fill_from_page_replaces_a_cut_title_only() -> None:
    job = Job(role="Praktikant*in Data Engineering und Ma...", company="Nordwerk AG")
    page = FetchResult(
        ok=True,
        jd_text=LONG,
        title="Praktikant*in Data Engineering und Machine Learning",
        company="Nordwerk Group",
        location="München",
    )
    fill_from_page(job, page)
    assert job.role == "Praktikant*in Data Engineering und Machine Learning"
    assert job.company == "Nordwerk AG"  # known values are kept
    assert job.location == "München"


# ---------- Bundesagentur für Arbeit ----------

BA_ITEM = {
    "stellenangebotsart": "PRAKTIKUM_TRAINEE",
    "stellenangebotsTitel": "Werkstudent*in KI \u2013 Prozesse & Support (m/w/d)",
    "arbeitszeitTeilzeitVormittag": True,
    "arbeitszeitVollzeit": False,
    "homeofficemoeglich": True,
    "stellenlokationen": [{"adresse": {"ort": "München", "plz": "81675"}}],
    "firma": "Lumora GmbH",
    "referenznummer": "13635-66d6ecbe_JB5304691-S",
}


def test_ba_search_results_are_parsed() -> None:
    (job,) = ba.parse_search({"ergebnisliste": [BA_ITEM, {"stellenangebotsTitel": "no ref"}]})
    assert job.title == "Werkstudent*in KI \u2013 Prozesse & Support (m/w/d)"
    assert (job.company, job.location) == ("Lumora GmbH", "München")
    assert job.details == ["Praktikum/Trainee", "Teilzeit", "Homeoffice möglich"]
    assert job.url == "https://www.arbeitsagentur.de/jobsuche/jobdetail/13635-66d6ecbe_JB5304691-S"
    assert ba.ref_from_url(job.url) == job.ref
    assert ba.ref_from_url("https://www.arbeitsagentur.de/jobsuche/suche?was=x") is None


def test_ba_search_runs_every_query_and_place_once() -> None:
    seen: list[dict[str, str]] = []
    pauses: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-API-Key"] == ba.API_KEY
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"ergebnisliste": [BA_ITEM]})

    settings = ba.SearchSettings(queries=["Werkstudent KI", "Praktikum ML"], locations=["Nürnberg"])
    jobs = ba.search(settings, transport=httpx.MockTransport(handler), sleep=pauses.append)
    assert len(jobs) == 1  # the same reference from four searches is one job
    assert [(p["was"], p.get("wo"), p.get("arbeitszeit")) for p in seen] == [
        ("Werkstudent KI", "Nürnberg", None),
        ("Werkstudent KI", None, "ho"),
        ("Praktikum ML", "Nürnberg", None),
        ("Praktikum ML", None, "ho"),
    ]
    assert pauses == [1.0, 1.0, 1.0]


def test_ba_search_fails_only_when_every_search_fails() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    settings = ba.SearchSettings(queries=["KI"], locations=[], remote_germany=True)
    with pytest.raises(ba.ArbeitsagenturError, match="Every BA search failed"):
        ba.search(settings, transport=httpx.MockTransport(down), sleep=lambda s: None)


def test_ba_detail_is_read_by_base64_reference() -> None:
    ref = "13635-66d6ecbe_JB5304691-S"

    def handler(request: httpx.Request) -> httpx.Response:
        encoded = request.url.path.rsplit("/", 1)[-1]
        assert base64.b64decode(encoded).decode() == ref
        return httpx.Response(200, json={**BA_ITEM, "stellenangebotsBeschreibung": LONG})

    detail = ba.read_detail(ref, transport=httpx.MockTransport(handler))
    assert detail.description.startswith("Du entwickelst")
    assert "Location: München" in ba.detail_text(detail)


TARGETS = parse_targets(
    """
ai: [KI, machine learning, AI]
entry_level: [werkstudent, praktikum]
exclude: [senior]
locations: {cities: [münchen, nürnberg, erlangen], remote_ok: true}
arbeitsagentur: {enabled: true, queries: [Werkstudent KI], locations: [München]}
"""
)


def test_ba_run_adds_only_target_jobs(session: Session) -> None:
    found = [
        ba.BaJob("REF-1", "Werkstudent KI (m/w/d)", "Lumora GmbH", "München", ["Teilzeit"]),
        ba.BaJob("REF-2", "Senior KI Engineer", "Nordwerk AG", "München"),
        ba.BaJob("REF-3", "Werkstudent KI", "Hafen GmbH", "Hamburg"),
    ]
    deps = ba_search.BaSearchDeps(
        session_factory=lambda: Session(session.get_bind()),
        search=lambda settings: found,
        targets=lambda: TARGETS,
    )
    summary = ba_search.run_search(deps)
    assert (summary.found, summary.matched, len(summary.created)) == (3, 1, 1)
    job = session.exec(select(Job)).one()
    assert job.source == JobSource.ARBEITSAGENTUR and job.company == "Lumora GmbH"
    assert job.listing == {
        "provider": "arbeitsagentur",
        "details": ["Teilzeit"],
        "title_cut": False,
    }
    assert ba_search.last_summary() is summary


def test_ba_errors_are_reported_not_raised(session: Session) -> None:
    def broken(settings: ba.SearchSettings) -> list[ba.BaJob]:
        raise ba.ArbeitsagenturError("BA job search answered 503.")

    deps = ba_search.BaSearchDeps(
        session_factory=lambda: Session(session.get_bind()), search=broken, targets=lambda: TARGETS
    )
    assert ba_search.run_search(deps).error == "BA job search answered 503."


# ---------- prefetch ----------


def _prefetch(session: Session, read: Callable[[str], FetchResult]) -> PrefetchDeps:
    return PrefetchDeps(
        session_factory=lambda: Session(session.get_bind()),
        read=read,
        targets=lambda: TARGETS,
        sleep=lambda s: None,
        delay_s=0,
        max_jobs=10,
    )


def _new_job(session: Session, url: str, role: str | None = None) -> Job:
    job = create_job(session, JobCreate(url=url))
    job.role = role
    session.add(job)
    session.commit()
    return job


def test_prefetch_stores_text_and_full_title(session: Session) -> None:
    job = _new_job(session, "https://jobs.example.com/a", "Werkstudent Machine Le...")
    page = FetchResult(
        ok=True,
        jd_text=LONG,
        title="Werkstudent Machine Learning",
        company="Lumora GmbH",
        location="Nürnberg",
        method="page data",
    )
    summary = prefetch_jobs(_prefetch(session, lambda url: page), [job.id or 0])
    session.refresh(job)
    assert summary.read == [job.id]
    assert job.jd_text == LONG.strip() and job.role == "Werkstudent Machine Learning"
    assert job.status == JobStatus.NEW
    assert job.listing == {"page": {"read": True, "method": "page data"}}
    events = session.exec(select(JobEvent).where(JobEvent.job_id == job.id)).all()
    assert events[-1].step == "prefetch"


def test_prefetch_takes_the_place_from_the_page_when_the_listing_has_none(
    session: Session,
) -> None:
    remote = _new_job(session, "https://jobs.example.com/r", "Werkstudent KI")
    several = _new_job(session, "https://jobs.example.com/s", "Werkstudent KI 2")
    placed = _new_job(session, "https://jobs.example.com/p", "Werkstudent KI 3")
    for job, location in ((remote, "Remote"), (several, "2 Locations"), (placed, "Erlangen")):
        job.location = location
        session.add(job)
    session.commit()
    page = FetchResult(ok=True, jd_text=LONG, location="Bengaluru, India")
    ids = [j.id or 0 for j in (remote, several, placed)]
    prefetch_jobs(_prefetch(session, lambda url: page), ids)
    for job in (remote, several, placed):
        session.refresh(job)
    assert remote.location == "Bengaluru, India (Remote)"
    assert several.location == "Bengaluru, India (2 Locations)"
    assert placed.location == "Erlangen"  # a real place is kept


def test_prefetch_skips_a_job_whose_full_title_is_no_target(session: Session) -> None:
    job = _new_job(session, "https://jobs.example.com/b", "Werkstudent Fin...")
    page = FetchResult(ok=True, jd_text=LONG, title="Werkstudent Finance Controlling")
    summary = prefetch_jobs(_prefetch(session, lambda url: page), [job.id or 0])
    session.refresh(job)
    assert summary.skipped == [job.id] and job.status == JobStatus.SKIPPED


def test_prefetch_remembers_unreadable_pages_and_leaves_started_jobs(session: Session) -> None:
    unreadable = _new_job(session, "https://jobs.example.com/c")
    started = _new_job(session, "https://jobs.example.com/d")
    started.status = JobStatus.FETCHING
    session.add(started)
    session.commit()
    read: list[str] = []

    def reader(url: str) -> FetchResult:
        read.append(url)
        return FetchResult(ok=False, reason="needs Claude")

    summary = prefetch_jobs(_prefetch(session, reader), [unreadable.id or 0, started.id or 0])
    session.refresh(unreadable)
    assert read == ["https://jobs.example.com/c"]
    assert summary.unread == [unreadable.id]
    assert unreadable.listing == {"page": {"read": False, "reason": "needs Claude"}}


# ---------- the same job from two sources ----------


def test_same_title_and_company_is_one_job(session: Session) -> None:
    first = ingest_urls(
        session,
        ["https://www.xing.com/jobs/x-1"],
        JobSource.GMAIL,
        hints={
            "https://www.xing.com/jobs/x-1": JobHints(
                role="Werkstudent KI (m/w/d)", company="Lumora GmbH"
            )
        },
    )
    second = ingest_urls(
        session,
        ["https://www.stepstone.de/stellenangebote----999999-inline.html"],
        JobSource.GMAIL,
        hints={
            "https://www.stepstone.de/stellenangebote----999999-inline.html": JobHints(
                role="Werkstudent*in KI (w/m/d)", company="Lumora"
            )
        },
    )
    assert len(first.created) == 1 and second.created == []
    assert len(second.skipped) == 1


# ---------- the ingest endpoint ----------


def _xing_resolver(links: list[TrackingLink]) -> dict[str, str]:
    return {
        link.url: f"https://www.xing.com/jobs/erlangen-job-{i}00000"
        for i, link in enumerate(links, start=1)
    }


@pytest.fixture
def prefetched(client: TestClient) -> list[int]:
    calls: list[int] = []
    app = client.app
    app.dependency_overrides[page_prefetcher] = lambda: calls.extend  # type: ignore[attr-defined]
    app.dependency_overrides[link_resolver] = lambda: _xing_resolver  # type: ignore[attr-defined]
    app.dependency_overrides[target_rules] = lambda: TARGETS  # type: ignore[attr-defined]
    return calls


def test_xing_alert_adds_jobs_with_company_and_job_type(
    client: TestClient, prefetched: list[int]
) -> None:
    email = {"message_id": "x1", "text": XING_TEXT}
    body = client.post("/api/jobs/ingest-email", json=email).json()
    assert body["found"] == [
        "https://www.xing.com/jobs/erlangen-job-100000",
        "https://www.xing.com/jobs/erlangen-job-200000",
    ]
    assert body["not_target"] == 1  # the senior role
    jobs = {j["url"]: j for j in client.get("/api/jobs").json()}
    praktikum = jobs["https://www.xing.com/jobs/erlangen-job-100000"]
    assert praktikum["company"] == "Lumora GmbH" and praktikum["location"] == "Erlangen"
    assert praktikum["listing"]["details"] == ["For students"]
    assert praktikum["status"] == "new"
    assert jobs["https://www.xing.com/jobs/erlangen-job-200000"]["status"] == "skipped"
    assert sorted(prefetched) == sorted(body["created"])


def test_indeed_alert_keeps_the_email_link(client: TestClient, prefetched: list[int]) -> None:
    body = client.post(
        "/api/jobs/ingest-email", json={"message_id": "i1", "text": INDEED_TEXT}
    ).json()
    assert len(body["created"]) == 2
    jobs = client.get("/api/jobs").json()
    assert {j["company"] for j in jobs} == {"Lumora GmbH", "Nordwerk AG"}
    jever = next(j for j in jobs if j["location"] == "Jever")
    assert jever["status"] == "skipped"  # not a target place
    again = client.post("/api/jobs/ingest-email", json={"message_id": "i2", "text": INDEED_TEXT})
    assert again.json()["created"] == []


def test_cut_alert_title_is_kept_until_the_page_is_read(
    client: TestClient, prefetched: list[int]
) -> None:
    def stepstone(links: list[TrackingLink]) -> dict[str, str]:
        return {
            link.url: f"https://www.stepstone.de/stellenangebote----{i}23456-inline.html"
            for i, link in enumerate(links, start=1)
        }

    client.app.dependency_overrides[link_resolver] = lambda: stepstone  # type: ignore[attr-defined]
    body = client.post(
        "/api/jobs/ingest-email", json={"message_id": "s1", "text": STEPSTONE_TEXT}
    ).json()
    assert len(body["created"]) == 2 and body["not_target"] == 0
    cut = next(j for j in client.get("/api/jobs").json() if j["role"].endswith("..."))
    assert cut["status"] == "new" and cut["listing"]["title_cut"] is True


def test_cut_titles_still_fail_on_exclude_words() -> None:
    assert not TARGETS.title("Senior Data Engineer und Ma...").ok
    assert TARGETS.title("Praktikant*in Data Engineering und Ma...").ok
    assert not TARGETS.title("Praktikant*in Data Engineering und Machine Bau").ok


# ---------- watchlist pages in the browser ----------

from app.watchlist.claude_steps import CareersPage, PagePosting  # noqa: E402
from app.watchlist.rendered import (  # noqa: E402
    candidate_links,
    feed_from_url,
    find_feed,
    read_rendered_careers_page,
)


@pytest.mark.parametrize(
    ("url", "feed"),
    [
        (
            "https://boards-api.greenhouse.io/v1/boards/lumora/jobs?content=true",
            "https://boards-api.greenhouse.io/v1/boards/lumora",
        ),
        (
            "https://job-boards.greenhouse.io/lumora/jobs/123",
            "https://job-boards.greenhouse.io/lumora",
        ),
        ("https://api.lever.co/v0/postings/lumora?mode=json", "https://jobs.lever.co/lumora"),
        (
            "https://api.smartrecruiters.com/v1/companies/Lumora/postings",
            "https://jobs.smartrecruiters.com/Lumora",
        ),
        ("https://lumora.jobs.personio.de/job/42", "https://lumora.jobs.personio.de"),
        (
            "https://lumora.wd3.myworkdayjobs.com/wday/cxs/lumora/Careers/jobs",
            "https://lumora.wd3.myworkdayjobs.com/Careers",
        ),
        (
            "https://lumora.wd3.myworkdayjobs.com/de-DE/Careers/job/Munich/AI_R1",
            "https://lumora.wd3.myworkdayjobs.com/Careers",
        ),
        ("https://www.lumora.com/careers", None),
        ("https://www.google-analytics.com/collect", None),
    ],
)
def test_feed_from_url(url: str, feed: str | None) -> None:
    assert feed_from_url(url) == feed


def _page(links: list[tuple[str, str]], requests: list[str] | None = None) -> RenderedPage:
    return RenderedPage(url="u", status=200, html="", text="", links=links, requests=requests or [])


def test_feed_from_requests_or_from_several_job_links() -> None:
    called = _page([], ["https://cdn.example/app.js", "https://api.lever.co/v0/postings/lumora"])
    assert find_feed(called) == "https://jobs.lever.co/lumora"
    one_link = _page([("Werkstudent KI", "https://jobs.lever.co/lumora/0b1c")])
    assert find_feed(one_link) is None  # a single link could be anything
    two_links = _page(
        [("A", "https://jobs.lever.co/lumora/0b1c"), ("B", "https://jobs.lever.co/lumora/9f2e")]
    )
    assert find_feed(two_links) == "https://jobs.lever.co/lumora"


def test_candidate_links_drop_navigation_and_repeats() -> None:
    page = _page(
        [
            ("Login", "https://lumora.com/login"),
            ("Werkstudent KI (m/w/d)", "https://lumora.com/jobs/1"),
            ("Werkstudent KI (m/w/d)", "https://lumora.com/jobs/1"),
            ("", "https://lumora.com/jobs/2"),
            ("Mail", "mailto:jobs@lumora.com"),
        ]
    )
    assert candidate_links(page) == [("Werkstudent KI (m/w/d)", "https://lumora.com/jobs/1")]


def test_rendered_page_postings_come_from_the_link_list() -> None:
    page = _page([("Werkstudent KI (m/w/d) München", "https://lumora.com/jobs/1")])
    seen: list[list[tuple[str, str]]] = []

    def pick(company: str, url: str, links: list[tuple[str, str]]) -> CareersPage:
        seen.append(links)
        return CareersPage(
            postings=[
                PagePosting(title="Werkstudent KI (m/w/d)", url=links[0][1], location="München")
            ]
        )

    read = read_rendered_careers_page(
        "Lumora", "https://lumora.com/careers", render=lambda u: page, pick=pick
    )
    assert [(p.title, p.url, p.location) for p in read.postings] == [
        ("Werkstudent KI (m/w/d)", "https://lumora.com/jobs/1", "München")
    ]
    assert len(seen) == 1


def test_rendered_page_with_a_feed_needs_no_claude() -> None:
    page = _page([], ["https://boards-api.greenhouse.io/v1/boards/lumora/jobs"])

    def pick(company: str, url: str, links: list[tuple[str, str]]) -> CareersPage:
        raise AssertionError("no Claude call when a feed is found")

    read = read_rendered_careers_page(
        "Lumora", "https://lumora.com/careers", render=lambda u: page, pick=pick
    )
    assert (
        read.feed_url == "https://boards-api.greenhouse.io/v1/boards/lumora" and not read.postings
    )


def test_prefetch_keeps_the_page_dates(session: Session) -> None:
    job = _new_job(session, "https://jobs.example.com/dated", "Werkstudent KI")
    dates = JobDates(posted=date(2026, 12, 1), apply_by=date(2027, 1, 15), start="ab sofort")
    page = FetchResult(ok=True, jd_text=LONG, dates=dates)
    prefetch_jobs(_prefetch(session, lambda url: page), [job.id or 0])
    session.refresh(job)
    assert job.listing is not None
    assert job.listing["dates"] == {
        "posted": "2026-12-01",
        "apply_by": "2027-01-15",
        "start": "ab sofort",
    }
