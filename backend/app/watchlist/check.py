"""Agent 2: check watchlist companies, add matching jobs, tell the user.

One run goes through the active companies one by one:
1. read the postings: the free job feed when the careers link is on a known system,
   otherwise Claude reads the page (at most every `html_every`, to save Pro usage);
2. keep the postings that match `data/targets.yaml` (title and location);
3. add new ones as jobs with status `new` and source `watchlist` (never starts Agent 1);
4. save the result on the company, so one broken page never stops the others.
At the end, one summary email lists the new matches (only when there are any).

Companies without a careers link are found by `discover`: Claude searches for the
official page (a few companies per call) and must give a source for each link.
"""

import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import yaml
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from app.config import PROJECT_ROOT, get_settings
from app.llm.claude import ClaudeError, ClaudeUsageLimit
from app.models import (
    AtsKind,
    CheckStatus,
    JobSource,
    WatchlistCompany,
)
from app.models._common import utcnow
from app.services.jobs import JobHints, ingest_urls
from app.services.notify import notify_message
from app.tools.browser import BrowserError
from app.watchlist.claude_steps import (
    DISCOVER_BATCH,
    FoundCareers,
    PageRead,
    discover_careers,
    read_careers_page,
)
from app.watchlist.feeds import READERS, FeedError, Posting, detect_ats
from app.watchlist.rendered import read_rendered_careers_page
from app.watchlist.targets import Targets, load_targets

log = logging.getLogger("jobpilot.watchlist")

WATCHLIST_YAML = PROJECT_ROOT / "data" / "watchlist.yaml"
HTML_EVERY = timedelta(days=3)
MANUAL_EVERY = timedelta(days=14)  # pages the user checks themselves: try Claude again rarely
_USER_AGENT = "Mozilla/5.0 (compatible; JobPilot/0.1; personal watchlist)"


@dataclass(frozen=True)
class WatchlistDeps:
    session_factory: Callable[[], Session]
    client: Callable[[], httpx.Client] = field(
        default_factory=lambda: (
            lambda: httpx.Client(
                timeout=get_settings().http_timeout_s,
                headers={"User-Agent": _USER_AGENT},
                follow_redirects=True,
            )
        )
    )
    read_page: Callable[[str, str], PageRead] = read_careers_page
    # Headless Chromium first: sees JavaScript-loaded jobs and feed calls (rendered.py).
    render_page: Callable[[str, str], PageRead] = field(
        default=lambda company, url: read_rendered_careers_page(company, url)
    )
    discover: Callable[[Sequence[str], Mapping[str, str]], list[FoundCareers]] = discover_careers
    targets: Callable[[], Targets] = load_targets
    notify: Callable[[str, str], bool] = notify_message
    html_every: timedelta = HTML_EVERY
    frontend_base_url: str = field(default_factory=lambda: get_settings().frontend_base_url)


@dataclass
class CompanyResult:
    company: str
    status: CheckStatus | None  # None: not due yet (page read by Claude recently)
    found: int = 0
    matched: int = 0
    created: list[int] = field(default_factory=list)
    titles: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class RunSummary:
    results: list[CompanyResult] = field(default_factory=list)
    paused: str | None = None  # Claude usage limit: the rest waits for the next run

    @property
    def created(self) -> int:
        return sum(len(r.created) for r in self.results)


# ---------- reading and matching ----------


class NeedsManualCheck(Exception):
    """The careers page shows no postings to Claude (JavaScript, login): the user checks it."""


def _due(company: WatchlistCompany, now: datetime, every: timedelta) -> bool:
    if company.last_checked_at is None:
        return True
    if company.last_status == CheckStatus.MANUAL:
        return now - company.last_checked_at >= MANUAL_EVERY
    if company.ats != AtsKind.HTML:
        return True
    return now - company.last_checked_at >= every


def _read_feed(deps: WatchlistDeps, ats: AtsKind, url: str) -> list[Posting]:
    with deps.client() as client:
        return READERS[ats](client, url)


def _read_page(deps: WatchlistDeps, session: Session, company: WatchlistCompany) -> list[Posting]:
    """Read a page in the browser (then with Claude WebFetch if that finds nothing). If it
    uses a public job feed, switch to that feed for good: feeds are complete, free and
    need no Claude call."""
    assert company.careers_url is not None
    page: PageRead | None = None
    try:
        page = deps.render_page(company.company, company.careers_url)
    except BrowserError as exc:
        log.info("%s: browser could not read the page: %s", company.company, exc)
    if page is None or (not page.postings and not page.feed_url):
        page = deps.read_page(company.company, company.careers_url)
    feed = page.feed_url
    if feed and feed != company.careers_url and not _taken(session, feed, company.id):
        try:
            postings = _read_feed(deps, detect_ats(feed), feed)
        except FeedError:
            log.info("%s: feed %s found on the page could not be read", company.company, feed)
        else:
            company.careers_source_url = company.careers_url
            company.careers_url, company.ats = feed, detect_ats(feed)
            return postings
    if not page.postings:
        why = page.note or "The page showed no postings."
        raise NeedsManualCheck(f"Open the page and check it yourself. {why[:400]}")
    return page.postings


def _read(deps: WatchlistDeps, session: Session, company: WatchlistCompany) -> list[Posting]:
    assert company.careers_url is not None
    if company.ats == AtsKind.HTML:
        return _read_page(deps, session, company)
    return _read_feed(deps, company.ats, company.careers_url)


def _matches(
    targets: Targets, company: WatchlistCompany, postings: list[Posting]
) -> dict[str, JobHints]:
    hints: dict[str, JobHints] = {}
    for p in postings:
        if targets.job(p.title, p.location).ok:
            hints.setdefault(
                p.url, JobHints(role=p.title, company=company.company, location=p.location)
            )
    return hints


def check_company(
    deps: WatchlistDeps, session: Session, company: WatchlistCompany, *, force: bool = False
) -> CompanyResult:
    """Check one company and save the result on it. Raises only ClaudeUsageLimit."""
    now = utcnow()
    result = CompanyResult(company.company, None)
    if not company.careers_url:
        result.status = CheckStatus.NEEDS_URL
        result.error = "No careers link yet. Run discovery or add the link."
    elif not force and not _due(company, now, deps.html_every):
        return result
    else:
        try:
            postings = _read(deps, session, company)
        except ClaudeUsageLimit:
            raise
        except NeedsManualCheck as exc:
            result.status, result.error = CheckStatus.MANUAL, str(exc)[:1000]
        except (FeedError, ClaudeError) as exc:
            result.status, result.error = CheckStatus.ERROR, str(exc)[:1000]
        else:
            hints = _matches(deps.targets(), company, postings)
            added = ingest_urls(session, list(hints), JobSource.WATCHLIST, hints=hints)
            result.status = CheckStatus.OK
            result.found, result.matched, result.created = len(postings), len(hints), added.created
            new_urls = [u for u in hints if u not in added.skipped]  # same order as created
            result.titles = [hints[u].role or "" for u in new_urls]

    company.last_checked_at = now
    company.last_status = result.status
    company.last_error = result.error
    company.last_found = result.found if result.status == CheckStatus.OK else None
    company.last_matched = result.matched if result.status == CheckStatus.OK else None
    company.last_new_job_ids = result.created
    session.add(company)
    session.commit()
    return result


def _summary_text(summary: RunSummary, base_url: str) -> tuple[str, str]:
    lines: list[str] = []
    for r in summary.results:
        if not r.created:
            continue
        lines.append(f"{r.company}:")
        for job_id, title in zip(r.created, r.titles, strict=False):
            lines.append(f"  {title}  {base_url.rstrip('/')}/jobs/{job_id}")
    lines += ["", "They are on the board as new. Start the ones you want in JobPilot."]
    count = summary.created
    subject = f"JobPilot: {count} new watchlist {'match' if count == 1 else 'matches'}"
    return subject, "\n".join(lines)


def check_all(deps: WatchlistDeps, *, force: bool = False) -> RunSummary:
    """Check every active company, then email one summary of the new matches."""
    summary = RunSummary()
    with deps.session_factory() as session:
        companies = session.exec(
            select(WatchlistCompany)
            .where(col(WatchlistCompany.active))
            .order_by(col(WatchlistCompany.company))
        ).all()
        for company in companies:
            try:
                result = check_company(deps, session, company, force=force)
            except ClaudeUsageLimit as exc:
                summary.paused = str(exc)
                log.warning("Watchlist run paused at %s: Claude usage limit", company.company)
                break
            if result.status is not None:
                summary.results.append(result)
    if summary.created:
        deps.notify(*_summary_text(summary, deps.frontend_base_url))
    log.info(
        "Watchlist run: %d companies checked, %d new jobs%s",
        len(summary.results),
        summary.created,
        " (paused: Claude usage limit)" if summary.paused else "",
    )
    return summary


# ---------- discovery ----------


@dataclass
class DiscoverySummary:
    found: list[str] = field(default_factory=list)
    missing: dict[str, str] = field(default_factory=dict)  # company -> why
    paused: str | None = None


def _taken(session: Session, url: str, company_id: int | None) -> bool:
    other = session.exec(
        select(WatchlistCompany).where(WatchlistCompany.careers_url == url)
    ).first()
    return other is not None and other.id != company_id


def discover(deps: WatchlistDeps, company_ids: Sequence[int] | None = None) -> DiscoverySummary:
    """Find careers links for active companies that have none or whose page needs a manual
    check (or for the given ones)."""
    summary = DiscoverySummary()
    with deps.session_factory() as session:
        query = select(WatchlistCompany).where(col(WatchlistCompany.active))
        if company_ids is not None:
            query = query.where(col(WatchlistCompany.id).in_(list(company_ids)))
        else:
            query = query.where(
                col(WatchlistCompany.careers_url).is_(None)
                | (col(WatchlistCompany.last_status) == CheckStatus.MANUAL)
            )
        todo = list(session.exec(query.order_by(col(WatchlistCompany.company))).all())
        for start in range(0, len(todo), DISCOVER_BATCH):
            batch = todo[start : start + DISCOVER_BATCH]
            avoid = {
                c.company: c.careers_url
                for c in batch
                if c.careers_url and c.last_status == CheckStatus.MANUAL
            }
            try:
                found = deps.discover([c.company for c in batch], avoid)
            except ClaudeUsageLimit as exc:
                summary.paused = str(exc)
                break
            except ClaudeError as exc:
                for c in batch:
                    summary.missing[c.company] = f"discovery failed: {str(exc)[:200]}"
                continue
            for company, answer in zip(batch, found, strict=True):
                url = answer.careers_url
                if url is None:
                    summary.missing[company.company] = answer.note or "not found"
                    continue
                if url == avoid.get(company.company):
                    summary.missing[company.company] = "no other careers page found"
                    continue
                if _taken(session, url, company.id):
                    summary.missing[company.company] = f"{url} is already used by another entry"
                    continue
                company.careers_url = url
                company.careers_source_url = answer.source_url
                company.ats = detect_ats(url)
                company.last_status = None
                company.last_error = None
                session.add(company)
                session.commit()
                summary.found.append(company.company)
    return summary


# ---------- data/watchlist.yaml ----------


class YamlCompany(BaseModel):
    company: str = Field(min_length=1, max_length=200)
    careers_url: str | None = None
    locations: str | None = None


def sync_yaml(session: Session, path: Path = WATCHLIST_YAML) -> int:
    """Add companies from the YAML file that are not on the watchlist yet (by name).
    Entries already on the page are never changed, so edits in the UI win."""
    if not path.is_file():
        return 0
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = [YamlCompany.model_validate(e) for e in raw.get("companies", [])]
    known = {c.casefold() for c in session.exec(select(WatchlistCompany.company)).all()}
    urls = {u for u in session.exec(select(WatchlistCompany.careers_url)).all() if u}
    added = 0
    for e in entries:
        if e.company.casefold() in known:
            continue
        url = e.careers_url if e.careers_url and e.careers_url not in urls else None
        session.add(
            WatchlistCompany(
                company=e.company,
                careers_url=url,
                ats=detect_ats(url) if url else AtsKind.HTML,
                locations=e.locations,
                careers_source_url="data/watchlist.yaml" if url else None,
            )
        )
        known.add(e.company.casefold())
        if url:
            urls.add(url)
        added += 1
    session.commit()
    return added


def _entry_name(line: str) -> str | None:
    """The company of a `- company: ...` list line, or None for any other line."""
    text = line.strip()
    if not text.startswith("- "):
        return None
    try:
        item = yaml.safe_load(text[2:])
    except yaml.YAMLError:
        return None
    name = item.get("company") if isinstance(item, dict) else None
    return str(name) if name else None


def remove_from_yaml(company: str, path: Path = WATCHLIST_YAML) -> bool:
    """Drop the company's entry from the YAML file, so the next sync does not add it again.
    Works on the lines, so comments and the order of the other entries stay as they are."""
    if not path.is_file():
        return False
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    target = company.casefold()
    for start, line in enumerate(lines):
        name = _entry_name(line)
        if name is None or name.casefold() != target:
            continue
        indent = len(line) - len(line.lstrip())
        end = start + 1
        while end < len(lines):  # the entry's own lines are indented deeper than its dash
            nxt = lines[end]
            if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent:
                break
            end += 1
        while end > start + 1 and not lines[end - 1].strip():
            end -= 1  # keep blank lines that separate the following entries
        path.write_text("".join(lines[:start] + lines[end:]), encoding="utf-8")
        return True
    return False


# ---------- background runs ----------

_run_lock = threading.Lock()


def start_in_background(work: Callable[[], object]) -> bool:
    """Run one watchlist job at a time. False when another is still running."""
    if not _run_lock.acquire(blocking=False):
        return False

    def run() -> None:
        try:
            work()
        except Exception:
            log.exception("Watchlist run failed")
        finally:
            _run_lock.release()

    threading.Thread(target=run, name="jobpilot-watchlist", daemon=True).start()
    return True


def is_running() -> bool:
    return _run_lock.locked()
