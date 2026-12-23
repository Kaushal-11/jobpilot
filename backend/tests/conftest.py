"""Shared fixtures: an in-memory SQLite database and a TestClient wired to it.

Tests never touch `data/jobpilot.db` and never call Claude or external APIs.
"""

import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel

import app.llm.claude as claude_mod
import app.models  # noqa: F401  (registers tables)
import app.services.notify as notify_mod
import app.tools.browser as browser_mod
from app.api.checks import alert_trigger
from app.api.deps import link_resolver, n8n_secret, page_prefetcher, target_rules
from app.api.facts import FactsFiles, facts_files
from app.api.sources import ba_deps
from app.api.watchlist import daily_path, watchlist_yaml
from app.config import get_settings
from app.db import get_session, get_session_factory, make_engine
from app.main import create_app
from app.models import Job, JobCreate
from app.profile import get_profile
from app.services.ba_search import BaSearchDeps
from app.services.jobs import create_job
from app.watchlist.targets import Match, TargetRules, Targets


class _KeepAll(Targets):
    def __init__(self) -> None:
        # The BA search is off unless a test turns it on.
        self.rules = TargetRules(ai=["test"])

    def title(self, title: str) -> Match:
        return Match(True, "test: keep all")

    def location(self, location: str | None) -> Match:
        return Match(True, "test: keep all")


KEEP_ALL = _KeepAll()


@pytest.fixture
def engine() -> Iterator[Engine]:
    eng = make_engine("sqlite://", poolclass=StaticPool)
    SQLModel.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine) as s:
        yield s


def example_facts_copy(folder: Path) -> FactsFiles:
    """A temp copy of the example facts.yaml and project files (made once per folder)."""
    files = FactsFiles(
        facts=folder / "cv" / "facts.yaml",
        projects=folder / "cv" / "projects",
        backups=folder / "cv" / "facts.backups",
        master_cv=get_settings().master_cv_dir / get_profile().cv_file,  # read only
    )
    if not files.facts.is_file():
        source = get_settings().cv_dir
        files.projects.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / "facts.yaml", files.facts)
        for md in (source / "projects").glob("*.md"):
            shutil.copy2(md, files.projects / md.name)
    return files


def override_all(app: FastAPI, engine: Engine) -> None:
    """The overrides every API test needs: the test database, no real services."""

    def _session_override() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_session] = _session_override
    app.dependency_overrides[get_session_factory] = lambda: lambda: Session(engine)
    # Tests never read the real secret from .env; secret tests override this again.
    app.dependency_overrides[n8n_secret] = lambda: None
    # Alert-email tracking links are never resolved for real in tests.
    app.dependency_overrides[link_resolver] = lambda: lambda links: {}
    # Never the user's editable data/targets.yaml: keep every job unless a test says so.
    app.dependency_overrides[target_rules] = lambda: KEEP_ALL
    # The once-a-day marker lives in a fresh temp folder, never in data/.
    marker = Path(tempfile.mkdtemp(prefix="jobpilot-daily-")) / "daily_runs.json"
    app.dependency_overrides[daily_path] = lambda: marker
    # The Knowledge page edits temp copies of the example facts, never a real cv/ folder.
    app.dependency_overrides[facts_files] = lambda: example_facts_copy(marker.parent)
    # Removing a company never edits the user's data/watchlist.yaml.
    app.dependency_overrides[watchlist_yaml] = lambda: marker.parent / "watchlist.yaml"
    # "Check now" never calls the real n8n.
    app.dependency_overrides[alert_trigger] = lambda: lambda: "n8n is off in tests."
    # Job pages are never read in the background during tests.
    app.dependency_overrides[page_prefetcher] = lambda: lambda job_ids: None
    # The Bundesagentur search never runs for real in tests.
    app.dependency_overrides[ba_deps] = lambda: BaSearchDeps(
        session_factory=lambda: Session(engine), search=lambda s: [], targets=lambda: KEEP_ALL
    )


@pytest.fixture
def client(engine: Engine) -> Iterator[TestClient]:
    app = create_app()
    override_all(app, engine)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def job(session: Session) -> Job:
    return create_job(session, JobCreate(url="https://example.com/jobs/ml-engineer"))


@pytest.fixture(autouse=True)
def _no_real_claude(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail fast if a test would start the real `claude -p` (only `-m claude` tests may)."""
    if request.node.get_closest_marker("claude"):
        return

    def refuse(
        cmd: list[str], stdin: str, timeout_s: float, cwd: Path
    ) -> "subprocess.CompletedProcess[str]":
        raise AssertionError(f"Test tried to call the real Claude CLI: {cmd[:2]}")

    monkeypatch.setattr(claude_mod, "_subprocess_runner", refuse)


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail fast on a real HTTP request (Hunter, n8n). Mock transports still work."""

    def refuse(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Test tried a real HTTP request to {request.url.host}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)


@pytest.fixture(autouse=True)
def _no_real_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    """Headless Chromium never starts in tests: every page "cannot be opened"."""

    def refuse(url: str, **kwargs: object) -> browser_mod.RenderedPage:
        raise browser_mod.BrowserError(f"no browser in tests ({url})")

    monkeypatch.setattr(browser_mod, "render", refuse)


@pytest.fixture(autouse=True)
def _no_real_notifications(monkeypatch: pytest.MonkeyPatch) -> None:
    """The app's startup must not install the real n8n notifier during tests."""
    monkeypatch.setattr(notify_mod, "install", lambda: None)


@pytest.fixture(autouse=True)
def _no_watchlist_yaml_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    """App startup must not read data/watchlist.yaml into the real database in tests."""
    import app.main as main_mod

    monkeypatch.setattr(main_mod, "_sync_watchlist_yaml", lambda: None)
