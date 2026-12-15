"""Phase 6 tools: Hunter client, n8n Gmail bridge, contact and outreach checks.

Hunter and n8n are replaced by `httpx.MockTransport`; nothing leaves the machine.
"""

import base64
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from app.agent.contacts import (
    ContactSearch,
    domain_from_jd,
    is_company_domain,
    normalize_domain,
    normalize_linkedin,
    rank_hr_titles,
    split_name,
)
from app.agent.factcheck import FactSource
from app.agent.outreach import (
    MAX_NOTE_CHARS,
    Outreach,
    OutreachInputs,
    Recipient,
    email_markdown,
    notes_markdown,
    outreach_problems,
)
from app.agent.schemas import JobExtract
from app.models import Language
from app.tools.gmail_bridge import DraftOutcome, GmailDraftRequest, create_gmail_draft
from app.tools.hunter import HunterClient, HunterError, HunterQuotaReached
from tests.jd_samples import EXTRACT_DE, EXTRACT_EN, JD_DE, JD_EN

KEY = "test-key-not-real"
Handler = Callable[[httpx.Request], httpx.Response]


# ---------- Hunter ----------


def _account(used: int = 3, available: int = 25) -> dict[str, object]:
    return {"data": {"requests": {"searches": {"used": used, "available": available}}}}


def _email(
    value: str, status: str = "valid", confidence: int = 95, **extra: object
) -> dict[str, Any]:
    return {
        "value": value,
        "first_name": extra.get("first_name", "Jana"),
        "last_name": extra.get("last_name", "Weber"),
        "position": extra.get("position", "Talent Acquisition Partner"),
        "department": "hr",
        "confidence": confidence,
        "verification": {"status": status},
        "sources": [{"uri": "https://lumora-audio.example/team"}],
    }


class FakeHunter:
    """Records requests and answers like the Hunter v2 API."""

    def __init__(
        self, emails: list[dict[str, Any]], *, account: dict[str, Any] | None = None
    ) -> None:
        self.emails = emails
        self.account = account or _account()
        self.requests: list[httpx.Request] = []
        self.person: dict[str, Any] | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path.endswith("/account"):
            return httpx.Response(200, json=self.account)
        if request.url.path.endswith("/domain-search"):
            return httpx.Response(200, json={"data": {"emails": self.emails}})
        if request.url.path.endswith("/email-finder"):
            return httpx.Response(200, json={"data": self.person or {}})
        return httpx.Response(404, json={"errors": [{"details": "not found"}]})


def _client(handler: Handler) -> HunterClient:
    return HunterClient(KEY, transport=httpx.MockTransport(handler))


def test_hunter_keeps_only_verified_confident_emails() -> None:
    fake = FakeHunter(
        [
            _email("jana.weber@lumora-audio.example"),
            _email("max@lumora-audio.example", status="accept_all"),
            _email("lea@lumora-audio.example", confidence=60),
            {"value": "not-an-email"},
        ]
    )
    with _client(fake) as client:
        result = client.hr_emails("lumora-audio.example")
    assert [e.email for e in result.emails] == ["jana.weber@lumora-audio.example"]
    assert result.emails[0].name == "Jana Weber"
    assert result.emails[0].source_url == "https://lumora-audio.example/team"
    assert result.dropped == 3
    assert result.searches_left == 21  # 25 - 3 used - this search


def test_hunter_key_in_header_never_in_url() -> None:
    fake = FakeHunter([])
    with _client(fake) as client:
        client.hr_emails("lumora-audio.example")
    assert fake.requests
    for request in fake.requests:
        assert request.headers["X-API-KEY"] == KEY
        assert KEY not in str(request.url)
    search = fake.requests[-1]
    assert search.url.params["domain"] == "lumora-audio.example"
    assert search.url.params["department"] == "hr"


def test_hunter_quota_used_up_searches_nothing() -> None:
    fake = FakeHunter([_email("a@b.example")], account=_account(25, 25))
    with _client(fake) as client, pytest.raises(HunterQuotaReached, match="25/25"):
        client.hr_emails("lumora-audio.example")
    assert [r.url.path for r in fake.requests] == ["/v2/account"]


@pytest.mark.parametrize(
    ("status", "error", "match"),
    [
        (401, HunterError, "API key"),
        (429, HunterQuotaReached, "quota"),
        (500, HunterError, "500"),
    ],
)
def test_hunter_http_errors(status: int, error: type[Exception], match: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"errors": [{"details": "x"}]})

    with _client(handler) as client, pytest.raises(error, match=match) as info:
        client.hr_emails("lumora-audio.example")
    assert KEY not in str(info.value)


def test_hunter_network_error_is_hunter_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with _client(handler) as client, pytest.raises(HunterError, match="ConnectError"):
        client.searches_left()


def test_hunter_find_person_only_if_verified() -> None:
    fake = FakeHunter([])
    fake.person = {
        "email": "jana.weber@lumora-audio.example",
        "score": 97,
        "verification": {"status": "valid"},
        "first_name": "Jana",
    }
    with _client(fake) as client:
        found = client.find_person("lumora-audio.example", "Jana", "Weber")
        assert found is not None and found.confidence == 97
        fake.person = {**fake.person, "verification": {"status": "unknown"}}
        assert client.find_person("lumora-audio.example", "Jana", "Weber") is None


# ---------- n8n Gmail bridge ----------


@pytest.fixture
def pdf(tmp_path: Path) -> Path:
    path = tmp_path / "cv.pdf"
    path.write_bytes(b"%PDF-fake")
    return path


def _draft(pdf: Path | None) -> GmailDraftRequest:
    return GmailDraftRequest("jana@lumora-audio.example", "Application", "Hello Jana", pdf)


def test_gmail_draft_created(pdf: Path) -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"draft_id": "r-123"})

    result = create_gmail_draft(
        _draft(pdf),
        url="http://n8n.test/webhook/create-draft",
        transport=httpx.MockTransport(handler),
    )
    assert result.outcome == DraftOutcome.CREATED and result.draft_id == "r-123"
    assert seen == [
        {
            "to": "jana@lumora-audio.example",
            "subject": "Application",
            "body": "Hello Jana",
            "attachment_name": pdf.name,
            "attachment_base64": base64.b64encode(pdf.read_bytes()).decode("ascii"),
        }
    ]


def test_gmail_draft_pending_when_n8n_down(pdf: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    result = create_gmail_draft(
        _draft(pdf), url="http://n8n.test/x", transport=httpx.MockTransport(handler)
    )
    assert result.outcome == DraftOutcome.PENDING
    assert result.message is not None and "not reachable" in result.message


@pytest.mark.parametrize(
    ("code", "outcome"), [(404, DraftOutcome.PENDING), (500, DraftOutcome.FAILED)]
)
def test_gmail_draft_error_codes(pdf: Path, code: int, outcome: DraftOutcome) -> None:
    result = create_gmail_draft(
        _draft(pdf),
        url="http://n8n.test/x",
        transport=httpx.MockTransport(lambda r: httpx.Response(code)),
    )
    assert result.outcome == outcome


def test_gmail_draft_missing_pdf_fails_without_request(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("must not call n8n")

    result = create_gmail_draft(
        _draft(tmp_path / "missing.pdf"),
        url="http://n8n.test/x",
        transport=httpx.MockTransport(handler),
    )
    assert result.outcome == DraftOutcome.FAILED


# ---------- contacts helpers ----------


@pytest.mark.parametrize(
    ("value", "expected"),
    [("https://www.Lumora-Audio.com/careers", "lumora-audio.com"), ("lumora.de", "lumora.de")],
)
def test_normalize_domain(value: str, expected: str) -> None:
    assert normalize_domain(value) == expected


@pytest.mark.parametrize(
    ("domain", "ok"),
    [
        ("lumora-audio.com", True),
        ("gmail.com", False),
        ("boards.greenhouse.io", False),
        ("jobs.lever.co", False),
        ("not a domain", False),
    ],
)
def test_is_company_domain(domain: str, ok: bool) -> None:
    assert is_company_domain(domain) is ok


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://de.linkedin.com/in/jana-weber-123/?trk=x",
            "https://www.linkedin.com/in/jana-weber-123",
        ),
        ("http://linkedin.com/in/jweber", "https://www.linkedin.com/in/jweber"),
        ("https://www.linkedin.com/company/lumora", None),
        ("https://evil.example/in/jana", None),
    ],
)
def test_normalize_linkedin(url: str, expected: str | None) -> None:
    assert normalize_linkedin(url) == expected


def _person(url: str = "https://www.linkedin.com/in/jana-weber", **kw: object) -> dict[str, Any]:
    return {
        "name": "Jana Weber",
        "title": "Recruiter",
        "linkedin_url": url,
        "reason": "Hires ML engineers in Munich",
        "source_url": "https://search.example/1",
        **kw,
    }


def test_contact_search_valid() -> None:
    search = ContactSearch.model_validate(
        {
            "company_domain": "https://lumora-audio.com",
            "domain_source_url": "https://lumora-audio.com",
            "people": [_person("https://de.linkedin.com/in/jana-weber/")],
        }
    )
    assert search.company_domain == "lumora-audio.com"
    assert search.people[0].linkedin_url == "https://www.linkedin.com/in/jana-weber"


@pytest.mark.parametrize(
    ("data", "match"),
    [
        ({"company_domain": "lumora-audio.com"}, "domain_source_url"),
        (
            {"company_domain": "jobs.personio.de", "domain_source_url": "https://x.example"},
            "own domain",
        ),
        ({"people": [_person(), _person("https://linkedin.com/in/jana-weber")]}, "twice"),
        ({"people": [_person("https://www.linkedin.com/company/lumora")]}, "public"),
        ({"people": [_person(reason="line one\nline two")]}, "one line"),
        ({"people": [_person(source_url="search result")]}, "source_url"),
        ({"people": [_person(f"https://linkedin.com/in/p{i}abc") for i in range(5)]}, "4"),
    ],
)
def test_contact_search_rejects(data: dict[str, Any], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        ContactSearch.model_validate(data)


def test_contact_search_null_domain() -> None:
    assert ContactSearch.model_validate({"company_domain": " "}).company_domain is None


def test_domain_from_jd() -> None:
    assert domain_from_jd(JobExtract.model_validate(EXTRACT_EN), JD_EN) == "lumora-audio.example"
    assert domain_from_jd(JobExtract.model_validate(EXTRACT_DE), JD_DE) is None
    jd = "Apply to jobs@gmail.com or talent@fernwerk.de"
    assert domain_from_jd(JobExtract.model_validate(EXTRACT_DE), jd) == "fernwerk.de"


def test_split_name_and_rank() -> None:
    assert split_name("Dr. Jana  Weber") == ("Jana", "Weber")
    assert split_name("Jana") is None
    assert rank_hr_titles(["Office Manager", "HR Generalist", "Senior Recruiter", None]) == [
        2,
        1,
        0,
        3,
    ]


# ---------- outreach checks ----------

PROFILE = "https://www.linkedin.com/in/jana-weber"


def _inputs(
    language: Language = Language.EN, people: tuple[str, ...] = (PROFILE,)
) -> OutreachInputs:
    return OutreachInputs(
        language=language,
        jd_text=JD_EN,
        extract=JobExtract.model_validate(EXTRACT_EN),
        gap_summary="Strong speech match.",
        cv_text="(cv)",
        catalog=(),
        source=FactSource.build({"experience:lab": "ASR WER 0.23 on 10 languages"}, [], []),
        hr=Recipient("Jana Weber", "Talent Acquisition", "jana@lumora-audio.example"),
        people=tuple(Recipient("Jana Weber", "Recruiter", p, "Hires ML") for p in people),
        linkedin_url=None,
    )


def _outreach(
    body: str = "Dear Ms Weber, I built ASR models with 0.23 WER at the speech lab.",
    notes: list[dict[str, Any]] | None = None,
) -> Outreach:
    return Outreach(
        email_subject="Machine Learning Engineer, Speech application",
        email_body=body,
        notes=notes if notes is not None else [{"linkedin_url": PROFILE + "/", "text": "Hi Jana"}],
    )


def test_outreach_passes() -> None:
    assert outreach_problems(_outreach(), _inputs()) == []


def test_outreach_problems_found() -> None:
    long_body = "word " * 115 + "with 0.99 accuracy, a robust approach — truly."
    out = _outreach(
        long_body,
        [{"linkedin_url": "https://www.linkedin.com/in/other", "text": "x" * MAX_NOTE_CHARS}],
    )
    problems = "\n".join(outreach_problems(out, _inputs()))
    assert "email body: 1" in problems and "under 110" in problems
    assert "dash" in problems
    assert "'robust'" in problems
    assert "0.99" in problems
    assert "not one of the given profiles" in problems
    assert "characters; keep it under 280" in problems
    assert "notes missing" in problems


def test_outreach_duplicate_note_and_informal_german() -> None:
    out = _outreach(
        "Hallo Frau Weber, kannst du mir helfen?",
        [{"linkedin_url": PROFILE, "text": "Hallo"}, {"linkedin_url": PROFILE, "text": "Hallo"}],
    )
    problems = "\n".join(outreach_problems(out, _inputs(Language.DE)))
    assert "same profile" in problems
    assert "Sie" in problems


def test_outreach_markdown() -> None:
    out = _outreach()
    assert email_markdown(out, None).startswith("To: (no verified HR email")
    assert email_markdown(out, "a@b.example").startswith("To: a@b.example\nSubject: ")
    people = (Recipient("Jana Weber", None, PROFILE),)
    assert notes_markdown(out, people).startswith(f"## Jana Weber\n{PROFILE}\n\nHi Jana")
    assert "No LinkedIn" in notes_markdown(_outreach(notes=[]), ())


def test_hunter_uses_remaining_from_account() -> None:
    """The free plan reports credits; `remaining` already counts other usage."""
    account = {"data": {"requests": {"searches": {"used": 4, "available": 50, "remaining": 0}}}}
    fake = FakeHunter([], account=account)
    with _client(fake) as client, pytest.raises(HunterQuotaReached):
        client.searches_left()
    fake.account = {
        "data": {"requests": {"searches": {"used": 4, "available": 50, "remaining": 46}}}
    }
    with _client(fake) as client:
        assert client.searches_left() == 46
