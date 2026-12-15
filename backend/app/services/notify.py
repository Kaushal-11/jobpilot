"""Email the user (through the n8n `notify` webhook) when a job is waiting on them.

The only email the app ever sends, and only to the user's own address, which is set in
the n8n workflow (never in a request from here). The backend sends the subject and text.
Sending happens on a background thread: a slow or stopped n8n never delays or breaks a
status change, and a failure is only logged.
"""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from app.config import Settings, get_settings
from app.models import Job, JobEvent, JobStatus
from app.services.status import add_transition_listener, remove_transition_listener
from app.tools.n8n import secret_headers, webhook_url

log = logging.getLogger("jobpilot.notify")

S = JobStatus
NOTIFY_STATUSES: frozenset[JobStatus] = frozenset({S.NEEDS_JD, S.NEEDS_INPUT, S.REVIEW})

_WHAT_TO_DO: dict[JobStatus, tuple[str, str]] = {
    S.NEEDS_JD: (
        "job description needed",
        "The job page could not be read. Paste the job description to continue.",
    ),
    S.NEEDS_INPUT: (
        "questions for you",
        "The gap analysis is ready and has questions for you. Answer them to start tailoring.",
    ),
    S.REVIEW: (
        "ready for review",
        "The tailored CV, drafts and contacts are ready. Review and approve them.",
    ),
}


@dataclass(frozen=True)
class Notification:
    job_id: int
    status: JobStatus
    subject: str
    text: str
    job_url: str

    def payload(self) -> dict[str, str | int]:
        return {
            "job_id": self.job_id,
            "status": self.status.value,
            "subject": self.subject,
            "text": self.text,
            "job_url": self.job_url,
        }


def job_label(job: Job) -> str:
    if job.role and job.company:
        return f"{job.role} at {job.company}"
    return job.role or job.company or f"job #{job.id}"


def build_notification(job: Job, frontend_base_url: str) -> Notification | None:
    """The email for the job's current status, or None when it needs no email."""
    if job.id is None or job.status not in NOTIFY_STATUSES:
        return None
    short, action = _WHAT_TO_DO[job.status]
    page = f"{frontend_base_url.rstrip('/')}/jobs/{job.id}"
    lines = [action, "", f"Open it in JobPilot: {page}"]
    if job.url:
        lines.append(f"Original posting: {job.url}")
    return Notification(
        job_id=job.id,
        status=job.status,
        subject=f"JobPilot: {short} ({job_label(job)})",
        text="\n".join(lines),
        job_url=page,
    )


def _post(
    payload: dict[str, str | int],
    *,
    url: str,
    secret: str | None,
    timeout_s: float,
    transport: httpx.BaseTransport | None,
    what: str,
) -> bool:
    try:
        with httpx.Client(timeout=timeout_s, transport=transport) as client:
            response = client.post(url, json=payload, headers=secret_headers(secret))
    except httpx.HTTPError as exc:
        log.info("Notification (%s) not sent: %s", what, type(exc).__name__)
        return False
    if response.status_code >= 400:
        log.info("Notification (%s) refused by n8n (%s)", what, response.status_code)
        return False
    return True


def send_notification(
    notification: Notification,
    *,
    url: str,
    secret: str | None,
    timeout_s: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> bool:
    """POST to n8n. Never raises; returns whether n8n accepted it."""
    return _post(
        notification.payload(),
        url=url,
        secret=secret,
        timeout_s=timeout_s,
        transport=transport,
        what=f"job {notification.job_id}",
    )


def notify_message(
    subject: str,
    text: str,
    *,
    settings: Settings | None = None,
    transport: httpx.BaseTransport | None = None,
) -> bool:
    """Email the user a message that is not about one job (the watchlist summary).
    Respects JOBPILOT_NOTIFY_ENABLED. Never raises."""
    settings = settings or get_settings()
    if not settings.notify_enabled:
        return False
    return _post(
        {"subject": subject, "text": text, "status": "watchlist"},
        url=webhook_url(settings.n8n_base_url, settings.n8n_notify_path),
        secret=settings.n8n_secret,
        timeout_s=settings.http_timeout_s,
        transport=transport,
        what="watchlist",
    )


Dispatch = Callable[[Callable[[], object]], None]


def _in_thread(work: Callable[[], object]) -> None:
    threading.Thread(target=work, name="jobpilot-notify", daemon=True).start()


def make_listener(
    settings: Settings,
    *,
    dispatch: Dispatch = _in_thread,
    transport: httpx.BaseTransport | None = None,
) -> Callable[[Job, JobEvent], None]:
    """A status listener that emails the user when a job starts waiting on them."""
    url = webhook_url(settings.n8n_base_url, settings.n8n_notify_path)

    def listener(job: Job, event: JobEvent) -> None:
        # Built now, on the caller's thread: the DB object must not cross threads.
        notification = build_notification(job, settings.frontend_base_url)
        if notification is None:
            return
        dispatch(
            lambda: send_notification(
                notification,
                url=url,
                secret=settings.n8n_secret,
                timeout_s=settings.http_timeout_s,
                transport=transport,
            )
        )

    return listener


_installed: Callable[[Job, JobEvent], None] | None = None


def install() -> None:
    """Start notifying (called on app startup) unless notifications are turned off."""
    global _installed
    settings = get_settings()
    if not settings.notify_enabled or _installed is not None:
        return
    _installed = make_listener(settings)
    add_transition_listener(_installed)


def uninstall() -> None:
    global _installed
    if _installed is not None:
        remove_transition_listener(_installed)
        _installed = None
