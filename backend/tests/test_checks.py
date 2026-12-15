"""Check now, the once-a-day marker and the n8n webhook trigger."""

from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.checks import alert_trigger
from app.services import daily
from app.tools.n8n import SECRET_HEADER, trigger_webhook
from app.watchlist import check as agent

# ---------- once a day ----------


def test_claim_today_once_per_day(tmp_path: Path) -> None:
    path = tmp_path / "daily_runs.json"
    day = date(2026, 12, 16)
    assert daily.last_run("watchlist", path) is None
    assert daily.claim_today("watchlist", path, on=day) is True
    assert daily.claim_today("watchlist", path, on=day) is False
    assert daily.last_run("watchlist", path) == day
    assert daily.claim_today("watchlist", path, on=date(2026, 12, 17)) is True
    assert daily.claim_today("other", path, on=day) is True  # names are separate


def test_mark_today_and_broken_file(tmp_path: Path) -> None:
    path = tmp_path / "daily_runs.json"
    path.write_text("not json", encoding="utf-8")
    assert daily.last_run("watchlist", path) is None
    daily.mark_today("watchlist", path, on=date(2026, 12, 16))
    assert daily.claim_today("watchlist", path, on=date(2026, 12, 16)) is False


# ---------- n8n webhook ----------


def test_trigger_webhook_sends_the_secret() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"message": "Workflow was started"})

    error = trigger_webhook(
        "http://n8n.test/webhook/check-alerts", secret="s3", transport=httpx.MockTransport(handler)
    )
    assert error is None and seen[0].headers[SECRET_HEADER] == "s3"


@pytest.mark.parametrize(
    ("answer", "expected"),
    [(404, "no active workflow"), (401, "refused"), (500, "answered 500")],
)
def test_trigger_webhook_reports_problems(answer: int, expected: str) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(answer))
    error = trigger_webhook("http://n8n.test/x", transport=transport)
    assert error is not None and expected in error


def test_trigger_webhook_when_n8n_is_down() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    error = trigger_webhook("http://n8n.test/x", transport=httpx.MockTransport(handler))
    assert error is not None and "Docker" in error


# ---------- Check now ----------


def test_check_now_runs_both(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[object] = []
    calls: list[str] = []

    def start(work: object) -> bool:
        started.append(work)
        return True

    def trigger() -> str | None:
        calls.append("n8n")
        return None

    monkeypatch.setattr(agent, "start_in_background", start)
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[alert_trigger] = lambda: trigger

    body = client.post("/api/checks/now").json()
    assert body == {
        "watchlist": {"started": True, "running": True, "skipped": None},
        "alerts_started": True,
        "alerts_error": None,
    }
    assert len(started) == 1 and calls == ["n8n"]
    # After Check now, the hourly n8n call the same day starts nothing.
    assert client.post("/api/watchlist/check").json()["skipped"] == "Already checked today."
    # Check now itself always runs again.
    assert client.post("/api/checks/now").json()["watchlist"]["started"] is True


def test_check_now_reports_n8n_down(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent, "start_in_background", lambda work: True)
    body = client.post("/api/checks/now").json()  # conftest: n8n is off in tests
    assert body["watchlist"]["started"] is True
    assert body["alerts_started"] is False and body["alerts_error"] == "n8n is off in tests."


def test_check_now_while_a_run_is_going(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent, "is_running", lambda: True)
    body = client.post("/api/checks/now").json()
    assert body["watchlist"] == {
        "started": False,
        "running": True,
        "skipped": "A watchlist run is already going.",
    }
