"""Phase 8: Gmail alert ingest, the n8n secret, notifications and the workflow files.

n8n and Gmail are never contacted: HTTP goes through `httpx.MockTransport`.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

import app.services.notify as notify_mod
from app.api.deps import link_resolver, n8n_secret
from app.config import PROJECT_ROOT, Settings
from app.models import Job, JobEvent, JobStatus
from app.services.notify import (
    NOTIFY_STATUSES,
    Notification,
    build_notification,
    make_listener,
    send_notification,
)
from app.services.status import (
    add_transition_listener,
    remove_transition_listener,
    transition_job,
)
from app.tools.alert_links import TrackingLink, canonical_job_url, extract_job_links, unwrap
from app.tools.gmail_bridge import DraftOutcome, GmailDraftRequest, create_gmail_draft
from app.tools.n8n import SECRET_HEADER
from app.tools.redirects import resolve_one, resolve_stepstone_links

S = JobStatus
REAL_INSTALL = notify_mod.install  # saved before the autouse fixture replaces it
WORKFLOWS = PROJECT_ROOT / "n8n" / "workflows"

# ---------- link extraction ----------

ALERT_HTML = """
<html><body>
  <a href="https://www.linkedin.com/comm/jobs/view/4012345678/?trackingId=abc&amp;refId=x">
    ML Engineer</a>
  <a href="https://www.linkedin.com/jobs/view/speech-engineer-at-lumora-4012345679?trk=eml">
    Speech Engineer</a>
  <a href="https://www.linkedin.com/comm/jobs/view/4012345678/?other=1">same job again</a>
  <a href="https://www.linkedin.com/comm/jobs/alerts?unsubscribe=1">Unsubscribe</a>
  <a href="https://www.linkedin.com/comm/in/someone">Profile</a>
  <img src="https://www.linkedin.com/emimp/pixel.gif">
  <a href="https://de.indeed.com/rc/clk?jk=0123456789abcdef&amp;from=ja">Indeed job</a>
  <a href="https://www.stepstone.de/stellenangebote--NLP-Engineer-Berlin-Lumora--123456-inline.html?rltr=1">
    StepStone</a>
  <a href="https://click.mail.example.com/t?url=https%3A%2F%2Fjob-boards.greenhouse.io%2Flumora%2Fjobs%2F7654321%3Fgh_src%3Dmail">
    Greenhouse via tracker</a>
  <a href="mailto:jobs@example.com">mail</a>
</body></html>
"""


def test_extracts_canonical_job_links_in_order() -> None:
    links = extract_job_links(ALERT_HTML, None)
    assert links.urls == [
        "https://www.linkedin.com/jobs/view/4012345678/",
        "https://www.linkedin.com/jobs/view/4012345679/",
        "https://de.indeed.com/viewjob?jk=0123456789abcdef",
        "https://www.stepstone.de/stellenangebote----123456-inline.html",
        "https://job-boards.greenhouse.io/lumora/jobs/7654321",
    ]
    assert links.ignored == 3  # unsubscribe, profile, mailto (the image is not a link)


def test_plain_text_links_are_found_too() -> None:
    text = "New job: https://jobs.lever.co/lumora/0b7c1f7e-3c55-4a43-9a7e-1f2b3c4d5e6f/apply\n"
    assert extract_job_links(None, text).urls == [
        "https://jobs.lever.co/lumora/0b7c1f7e-3c55-4a43-9a7e-1f2b3c4d5e6f/apply"
    ]


def test_same_link_in_html_and_text_counts_once() -> None:
    url = "https://www.xing.com/jobs/berlin-nlp-engineer-123456"
    links = extract_job_links(f'<a href="{url}?sc_o=mail">x</a>', f"{url}\nhttps://x.test/u")
    assert links.urls == [url]
    assert links.ignored == 1


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "https://www.linkedin.com/jobs/search/?currentJobId=4011111111&f=1",
            "https://www.linkedin.com/jobs/view/4011111111/",
        ),
        (
            "https://www.glassdoor.de/partner/jobListing.htm?jobListingId=1009&x=1",
            "https://www.glassdoor.de/job-listing/?jl=1009",
        ),
        (
            "https://lumora.jobs.personio.de/job/123456?language=de",
            "https://lumora.jobs.personio.de/job/123456",
        ),
        (
            "https://jobs.smartrecruiters.com/Lumora/744000012345678-nlp-engineer?trid=1",
            "https://jobs.smartrecruiters.com/Lumora/744000012345678-nlp-engineer",
        ),
        ("https://de.indeed.com/viewjob?jk=nothex", None),
        ("https://www.linkedin.com/comm/feed/", None),
        ("https://lumora.example/careers", None),
        ("javascript:alert(1)", None),
    ],
)
def test_canonical_job_url(raw: str, expected: str | None) -> None:
    assert canonical_job_url(raw) == expected


def test_unwrap_follows_only_links_written_inside_the_link() -> None:
    inner = "https://jobs.lever.co/a/0b7c1f7e-3c55-4a43-9a7e-1f2b3c4d5e6f"
    wrapped = "https://t.example/c?u=" + inner.replace(":", "%3A").replace("/", "%2F")
    assert unwrap(wrapped) == inner
    opaque = "https://t.example/c/AbCdEf123"
    assert unwrap(opaque) == opaque  # never opened, so it stays as it is
    assert canonical_job_url(opaque) is None


def test_link_count_is_capped() -> None:
    html = "".join(
        f'<a href="https://www.linkedin.com/jobs/view/{4000000000 + i}/">j</a>' for i in range(80)
    )
    assert len(extract_job_links(html, None).urls) == 50


# ---------- ingest endpoints ----------


def _email(**extra: Any) -> dict[str, Any]:
    return {"message_id": "18c0ffee", "subject": "5 new jobs", "html": ALERT_HTML} | extra


def test_ingest_email_creates_gmail_jobs_and_skips_known(client: TestClient) -> None:
    first = client.post("/api/jobs/ingest-email", json=_email())
    assert first.status_code == 200
    body = first.json()
    assert body["message_id"] == "18c0ffee"
    assert len(body["found"]) == 5 and len(body["created"]) == 5
    assert body["skipped"] == [] and body["ignored_links"] == 3
    jobs = client.get("/api/jobs").json()
    assert {j["source"] for j in jobs} == {"gmail"}
    assert {j["status"] for j in jobs} == {"new"}

    again = client.post("/api/jobs/ingest-email", json=_email()).json()
    assert again["created"] == [] and len(again["skipped"]) == 5


def test_ingest_email_without_job_links(client: TestClient) -> None:
    body = client.post(
        "/api/jobs/ingest-email", json=_email(html=None, text="Hello, no jobs today.")
    ).json()
    assert body["found"] == [] and body["created"] == []


def test_ingest_email_needs_a_message_id(client: TestClient) -> None:
    assert client.post("/api/jobs/ingest-email", json=_email(message_id="")).status_code == 422


@pytest.mark.parametrize("path", ["/api/jobs/ingest-email", "/api/jobs/ingest"])
def test_ingest_requires_the_secret_when_set(client: TestClient, path: str) -> None:
    client.app.dependency_overrides[n8n_secret] = lambda: "s3cret"  # type: ignore[attr-defined]
    payload = _email() if path.endswith("email") else {"urls": ["https://a.example/jobs/1"]}
    assert client.post(path, json=payload).status_code == 401
    assert client.post(path, json=payload, headers={SECRET_HEADER: "wrong"}).status_code == 401
    assert client.post(path, json=payload, headers={SECRET_HEADER: "s3cret"}).status_code == 200


# ---------- Gmail draft bridge ----------


def test_gmail_draft_sends_the_secret_header(tmp_path: Path) -> None:
    pdf = tmp_path / "CV.pdf"
    pdf.write_bytes(b"%PDF-1.5 test")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"draft_id": "r-1"})

    result = create_gmail_draft(
        GmailDraftRequest("hr@lumora.example", "Hi", "Text", pdf),
        url="http://n8n.test/webhook/create-draft",
        secret="s3cret",
        transport=httpx.MockTransport(handler),
    )
    assert result.outcome == DraftOutcome.CREATED
    assert seen[0].headers[SECRET_HEADER] == "s3cret"
    assert json.loads(seen[0].content)["attachment_name"] == "CV.pdf"


def test_gmail_draft_refused_secret_is_reported(tmp_path: Path) -> None:
    pdf = tmp_path / "CV.pdf"
    pdf.write_bytes(b"%PDF")
    result = create_gmail_draft(
        GmailDraftRequest("hr@lumora.example", "Hi", "Text", pdf),
        url="http://n8n.test/x",
        transport=httpx.MockTransport(lambda r: httpx.Response(403)),
    )
    assert result.outcome == DraftOutcome.FAILED
    assert result.message is not None and "secret" in result.message


# ---------- notifications ----------


def _job(status: JobStatus, **extra: Any) -> Job:
    return Job(id=7, status=status, url="https://a.example/jobs/1", **extra)


@pytest.mark.parametrize("status", sorted(NOTIFY_STATUSES))
def test_notification_for_waiting_statuses(status: JobStatus) -> None:
    job = _job(status, role="NLP Engineer", company="Lumora")
    note = build_notification(job, "http://localhost:5173/")
    assert note is not None
    assert note.job_url == "http://localhost:5173/jobs/7"
    assert "(NLP Engineer at Lumora)" in note.subject
    assert "http://localhost:5173/jobs/7" in note.text
    assert "https://a.example/jobs/1" in note.text
    assert "\u2014" not in note.text + note.subject  # no em dash
    assert "\u2013" not in note.text + note.subject  # no en dash


@pytest.mark.parametrize("status", [s for s in S if s not in NOTIFY_STATUSES])
def test_no_notification_for_other_statuses(status: JobStatus) -> None:
    assert build_notification(_job(status), "http://x") is None


def test_notification_label_falls_back_to_job_number() -> None:
    note = build_notification(_job(S.NEEDS_JD), "http://x")
    assert note is not None and note.subject.endswith("(job #7)")


def _note() -> Notification:
    note = build_notification(_job(S.REVIEW), "http://x")
    assert note is not None
    return note


def test_send_notification_posts_with_secret() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    ok = send_notification(
        _note(),
        url="http://n8n.test/webhook/notify",
        secret="s3cret",
        transport=httpx.MockTransport(handler),
    )
    assert ok
    assert seen[0].headers[SECRET_HEADER] == "s3cret"
    assert json.loads(seen[0].content) == {
        "job_id": 7,
        "status": "review",
        "subject": _note().subject,
        "text": _note().text,
        "job_url": "http://x/jobs/7",
    }


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: (_ for _ in ()).throw(httpx.ConnectError("refused")),
        lambda r: httpx.Response(404),
    ],
)
def test_send_notification_never_raises(handler: Any) -> None:
    assert not send_notification(
        _note(), url="http://n8n.test/x", secret=None, transport=httpx.MockTransport(handler)
    )


def _settings(**extra: Any) -> Settings:
    return Settings(
        _env_file=None,
        n8n_base_url="http://n8n.test",
        frontend_base_url="http://ui.test",
        **extra,
    )


def test_listener_notifies_on_transition(session: Session, job: Job) -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200)

    def run_now(work: Callable[[], object]) -> None:
        work()

    listener = make_listener(_settings(), dispatch=run_now, transport=httpx.MockTransport(handler))
    add_transition_listener(listener)
    try:
        transition_job(session, job, S.FETCHING)
        transition_job(session, job, S.NEEDS_JD)
    finally:
        remove_transition_listener(listener)
    assert [n["status"] for n in sent] == ["needs_jd"]
    assert sent[0]["job_url"] == f"http://ui.test/jobs/{job.id}"


def test_failing_listener_does_not_block_the_change(session: Session, job: Job) -> None:
    def broken(job: Job, event: JobEvent) -> None:
        raise RuntimeError("n8n exploded")

    add_transition_listener(broken)
    try:
        event = transition_job(session, job, S.FETCHING)
    finally:
        remove_transition_listener(broken)
    assert event.to_status == S.FETCHING
    assert session.get(Job, job.id).status == S.FETCHING  # type: ignore[union-attr]


def test_install_respects_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.services.status as status_mod

    monkeypatch.setattr(notify_mod, "get_settings", lambda: _settings(notify_enabled=False))
    REAL_INSTALL()
    assert notify_mod._installed is None

    monkeypatch.setattr(notify_mod, "get_settings", lambda: _settings())
    REAL_INSTALL()
    try:
        assert notify_mod._installed in status_mod._listeners
    finally:
        notify_mod.uninstall()
    assert notify_mod._installed is None


# ---------- workflow files ----------


def _workflow(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((WORKFLOWS / name).read_text(encoding="utf-8"))
    return data


def _nodes(workflow: dict[str, Any], node_type: str) -> list[dict[str, Any]]:
    return [n for n in workflow["nodes"] if n["type"] == f"n8n-nodes-base.{node_type}"]


@pytest.mark.parametrize("name", ["gmail-job-alerts.json", "create-draft.json", "notify.json"])
def test_workflow_files_are_safe_to_share(name: str) -> None:
    raw = (WORKFLOWS / name).read_text(encoding="utf-8")
    workflow = json.loads(raw)
    assert workflow["active"] is False
    assert "@" not in raw  # no email address in the file
    assert '"credentials"' not in raw  # credentials are chosen in n8n after import
    names = {n["name"] for n in workflow["nodes"]}
    for source, targets in workflow["connections"].items():
        assert source in names
        assert all(t["node"] in names for branch in targets["main"] for t in branch)


def test_webhook_paths_match_the_settings() -> None:
    settings = _settings()
    paths = {
        _nodes(_workflow(f), "webhook")[0]["parameters"]["path"]
        for f in ("create-draft.json", "notify.json")
    }
    assert {"/webhook/" + p for p in paths} == {
        settings.n8n_create_draft_path,
        settings.n8n_notify_path,
    }
    for f in ("create-draft.json", "notify.json"):
        assert _nodes(_workflow(f), "webhook")[0]["parameters"]["authentication"] == "headerAuth"
    check_now = _nodes(_workflow("gmail-job-alerts.json"), "webhook")[0]["parameters"]
    assert "/webhook/" + check_now["path"] == settings.n8n_check_alerts_path
    assert check_now["authentication"] == "headerAuth" and check_now["httpMethod"] == "POST"


def test_no_workflow_sends_except_the_notify_to_self() -> None:
    draft_gmail = _nodes(_workflow("create-draft.json"), "gmail")
    assert [n["parameters"]["resource"] for n in draft_gmail] == ["draft"]
    alerts_gmail = _nodes(_workflow("gmail-job-alerts.json"), "gmail")
    assert [n["parameters"]["operation"] for n in alerts_gmail] == ["getAll"]
    notify_gmail = _nodes(_workflow("notify.json"), "gmail")
    assert [n["parameters"]["sendTo"] for n in notify_gmail] == ["YOUR_OWN_GMAIL_ADDRESS"]


def test_alert_workflow_posts_to_the_ingest_endpoint() -> None:
    workflow = _workflow("gmail-job-alerts.json")
    http = _nodes(workflow, "httpRequest")[0]["parameters"]
    assert http["url"].endswith("/api/jobs/ingest-email")
    assert http["genericAuthType"] == "httpHeaderAuth"
    schedule = _nodes(workflow, "scheduleTrigger")[0]["parameters"]["rule"]["interval"][0]
    assert schedule == {"field": "hours", "hoursInterval": 1}
    query = _nodes(workflow, "gmail")[0]["parameters"]["filters"]["q"]
    assert "label:JobAlerts" in query


# ---------- StepStone tracking links ----------

CLICK = "https://click.stepstone.de/f/a/"
STEPSTONE_HTML = f"""
<html><body>
  <a href="{CLICK}logo~~/AAA~/x1"><img src="https://email.stepstone.de/images/logo.gif"></a>
  <a href="{CLICK}title1~~/AAA~/x2">AI Engineer (m/w/d)</a>
  <a href="{CLICK}title1b~~/AAA~/x3"> AI   Engineer (m/w/d) </a>
  <a href="{CLICK}interest~~/AAA~/x4">Ich bin interessiert <img src="https://x.test/i.png"></a>
  <a href="{CLICK}title2~~/AAA~/x5"><span>Computer Vision &amp; AI Engineer - Inter...</span></a>
  <a href="{CLICK}report~~/AAA~/x6">Diesen Job melden</a>
  <a href="{CLICK}all~~/AAA~/x7">Alle Jobs ansehen</a>
  <a href="{CLICK}more~~/AAA~/x8">mehr</a>
  <a href="{CLICK}settings~~/AAA~/x9">E-Mail-Einstellungen verwalten</a>
  <a href="{CLICK}unsub~~/AAA~/x10">Diese E-Mail abbestellen</a>
  <a href="https://www.stepstone.de/v2/magiclink/exchange?magicLink=secret">Profil</a>
</body></html>
"""


def test_stepstone_title_links_become_tracking_links() -> None:
    links = extract_job_links(STEPSTONE_HTML, None)
    assert links.urls == []
    assert [(t.title, t.url) for t in links.tracking] == [
        ("AI Engineer (m/w/d)", f"{CLICK}title1~~/AAA~/x2"),
        ("Computer Vision & AI Engineer - Inter...", f"{CLICK}title2~~/AAA~/x5"),
    ]
    tracked = {t.url for t in links.tracking}
    assert f"{CLICK}interest~~/AAA~/x4" not in tracked
    assert f"{CLICK}report~~/AAA~/x6" not in tracked


def test_tracking_links_are_capped_per_email() -> None:
    html = "".join(f'<a href="{CLICK}{i}">Machine Learning Engineer {i}</a>' for i in range(30))
    assert len(extract_job_links(html, None).tracking) == 10


def _redirects(chain: dict[str, str], requested: list[str]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested.append(url)
        assert request.url.host == "click.stepstone.de", f"must not request {url}"
        if url in chain:
            return httpx.Response(302, headers={"Location": chain[url]})
        return httpx.Response(200, text="<html>page</html>")

    return httpx.MockTransport(handler)


JOB = "https://www.stepstone.de/stellenangebote----12345678-inline.html"
SIGN_IN = "https://www.stepstone.de/v2/magiclink/exchange?magicLink=token"


def test_resolves_through_click_hops_without_opening_the_job_page() -> None:
    requested: list[str] = []
    chain = {
        f"{CLICK}a": "https://click.stepstone.de/q/b",
        "https://click.stepstone.de/q/b": SIGN_IN
        + "&returnUrl=%2Fstellenangebote--AI-Engineer-Berlin--12345678-inline.html"
        + "&offer_position=1",
    }
    links = [TrackingLink(f"{CLICK}a", "AI Engineer")]
    resolved = resolve_stepstone_links(links, transport=_redirects(chain, requested))
    assert resolved == {f"{CLICK}a": JOB}  # the token never leaves the resolver
    # The sign-in page and the job page are never requested.
    assert requested == [f"{CLICK}a", "https://click.stepstone.de/q/b"]


def test_interest_button_gives_the_job_number_without_opening_apply() -> None:
    requested: list[str] = []
    chain = {
        f"{CLICK}i": SIGN_IN
        + "&returnUrl=%2Fjob%2F12345678%2Fapplication%2Fredirection%3Fsource%3Dijm"
    }
    links = [TrackingLink(f"{CLICK}i", "Ich bin interessiert")]
    assert resolve_stepstone_links(links, transport=_redirects(chain, requested)) == {
        f"{CLICK}i": JOB
    }
    assert requested == [f"{CLICK}i"]


def test_single_job_email_uses_one_interest_button() -> None:
    html = (
        f'<a href="{CLICK}i1">Ich bin interessiert</a><p>Full job description</p>'
        f'<a href="{CLICK}i2">Ich bin interessiert</a>'
        f'<a href="{CLICK}r">Diesen Job melden</a>'
    )
    tracking = extract_job_links(html, None).tracking
    assert [(t.url, t.title) for t in tracking] == [(f"{CLICK}i1", "Ich bin interessiert")]


def test_same_stepstone_job_with_different_slugs_is_one_link() -> None:
    a = "https://www.stepstone.de/stellenangebote--AI-Engineer-Berlin--12345678-inline.html?x=1"
    b = "https://www.stepstone.de/stellenangebote----12345678-inline.html"
    assert canonical_job_url(a) == canonical_job_url(b) == JOB


@pytest.mark.parametrize(
    "target",
    [
        "https://www.stepstone.de/v2/magiclink/exchange?magicLink=token",
        "https://www.stepstone.de/v2/magiclink/exchange?magicLink=t&returnUrl=%2Fprofile",
        "https://www.stepstone.de/",
        "https://evil.example/x?returnUrl=%2Fjob%2F12345678%2Fapplication",
        "https://evil.example/stellenangebote--x--1-inline.html",
    ],
)
def test_other_destinations_are_not_followed(target: str) -> None:
    requested: list[str] = []
    transport = _redirects({f"{CLICK}a": target}, requested)
    with httpx.Client(transport=transport) as client:
        assert resolve_one(client, f"{CLICK}a") is None
    assert requested == [f"{CLICK}a"]


def test_no_redirect_or_error_gives_nothing() -> None:
    requested: list[str] = []
    with httpx.Client(transport=_redirects({}, requested)) as client:
        assert resolve_one(client, f"{CLICK}a") is None

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with httpx.Client(transport=httpx.MockTransport(down)) as client:
        assert resolve_one(client, f"{CLICK}a") is None


def test_only_click_host_is_ever_requested() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("must not request anything")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert resolve_one(client, "https://www.stepstone.de/some/page") is None


def test_ingest_email_adds_resolved_stepstone_jobs(client: TestClient) -> None:
    seen: list[list[TrackingLink]] = []

    def fake_resolver(links: list[TrackingLink]) -> dict[str, str]:
        seen.append(links)
        return {links[0].url: JOB}

    client.app.dependency_overrides[link_resolver] = lambda: fake_resolver  # type: ignore[attr-defined]
    body = client.post("/api/jobs/ingest-email", json=_email(html=STEPSTONE_HTML)).json()
    assert [t.title for t in seen[0]] == [
        "AI Engineer (m/w/d)",
        "Computer Vision & AI Engineer - Inter...",
    ]
    assert body["found"] == [JOB] and len(body["created"]) == 1
    assert body["resolved_links"] == 1 and body["unresolved_links"] == 1
    assert client.get("/api/jobs").json()[0]["url"] == JOB


def test_alert_workflow_does_not_keep_email_data() -> None:
    settings = _workflow("gmail-job-alerts.json")["settings"]
    assert settings["saveDataSuccessExecution"] == "none"
    assert settings["saveManualExecutions"] is False


def test_interest_button_with_non_breaking_spaces_is_found() -> None:
    html = f'<a href="{CLICK}i1">Ich&nbsp;bin&nbsp;interessiert <img src="x.png"></a>'
    tracking = extract_job_links(html, None).tracking
    assert [(t.url, t.is_title) for t in tracking] == [(f"{CLICK}i1", False)]


def test_alert_title_becomes_the_role_until_extract(client: TestClient) -> None:
    def fake_resolver(links: list[TrackingLink]) -> dict[str, str]:
        return {links[0].url: JOB}

    client.app.dependency_overrides[link_resolver] = lambda: fake_resolver  # type: ignore[attr-defined]
    client.post("/api/jobs/ingest-email", json=_email(html=STEPSTONE_HTML))
    assert client.get("/api/jobs").json()[0]["role"] == "AI Engineer (m/w/d)"


def test_interest_button_label_is_not_used_as_role(client: TestClient) -> None:
    html = f'<a href="{CLICK}i1">Ich bin interessiert</a>'
    client.app.dependency_overrides[link_resolver] = lambda: (  # type: ignore[attr-defined]
        lambda links: {links[0].url: JOB}
    )
    body = client.post("/api/jobs/ingest-email", json=_email(html=html)).json()
    assert len(body["created"]) == 1
    assert client.get("/api/jobs").json()[0]["role"] is None


def test_job_added_meanwhile_by_another_request_is_skipped(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.services.jobs as jobs_mod
    from app.models import JobCreate, JobSource

    jobs_mod.create_job(session, JobCreate(url=JOB))
    # Pretend the duplicate check ran before the other request committed.
    monkeypatch.setattr(jobs_mod, "find_job_by_url", lambda s, url: None)
    result = jobs_mod.ingest_urls(session, [JOB, "https://a.example/jobs/2"], JobSource.GMAIL)
    assert result.skipped == [JOB] and len(result.created) == 1


def test_alert_workflow_sends_one_email_at_a_time() -> None:
    http = _nodes(_workflow("gmail-job-alerts.json"), "httpRequest")[0]["parameters"]
    assert http["options"]["batching"]["batch"] == {"batchSize": 1, "batchInterval": 500}


def test_known_untitled_job_gets_the_alert_title(client: TestClient) -> None:
    client.post("/api/jobs", json={"url": JOB})
    client.app.dependency_overrides[link_resolver] = lambda: (  # type: ignore[attr-defined]
        lambda links: {links[0].url: JOB}
    )
    body = client.post("/api/jobs/ingest-email", json=_email(html=STEPSTONE_HTML)).json()
    assert body["created"] == [] and body["skipped"] == [JOB]
    assert client.get("/api/jobs").json()[0]["role"] == "AI Engineer (m/w/d)"
