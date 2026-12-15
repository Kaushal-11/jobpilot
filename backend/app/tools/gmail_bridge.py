r"""Ask the local n8n `create-draft` webhook to make a Gmail draft with the CV attached.

Hard rule 2: nothing is ever sent. This only creates a draft in the user's Gmail, which
he reviews and sends himself. If n8n is not running, the draft stays "pending" with the
reason, and he can create it again later.

n8n runs in Docker and cannot read D:\, so the CV PDF travels inside the request as
base64 together with its file name.
"""

import base64
import logging
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import httpx

from app.config import get_settings
from app.tools.n8n import secret_headers, webhook_url

log = logging.getLogger("jobpilot.gmail")


class DraftOutcome(StrEnum):
    CREATED = "created"
    PENDING = "pending"  # n8n not reachable; try again later
    FAILED = "failed"  # n8n answered with an error


@dataclass(frozen=True)
class GmailDraftRequest:
    to: str
    subject: str
    body: str
    attachment_path: Path | None = None

    def payload(self) -> dict[str, str | None]:
        """JSON for the create-draft webhook. Reads the attachment, so call it once."""
        attachment = self.attachment_path
        return {
            "to": self.to,
            "subject": self.subject,
            "body": self.body,
            "attachment_name": attachment.name if attachment else None,
            "attachment_base64": (
                base64.b64encode(attachment.read_bytes()).decode("ascii") if attachment else None
            ),
        }


@dataclass(frozen=True)
class DraftResult:
    outcome: DraftOutcome
    draft_id: str | None = None
    message: str | None = None


def create_gmail_draft(
    request: GmailDraftRequest,
    *,
    url: str,
    secret: str | None = None,
    timeout_s: float = 20.0,
    transport: httpx.BaseTransport | None = None,
) -> DraftResult:
    """POST the draft to n8n. Never raises: problems come back as PENDING or FAILED."""
    if request.attachment_path is not None and not request.attachment_path.is_file():
        return DraftResult(DraftOutcome.FAILED, message="The CV PDF to attach does not exist.")
    try:
        with httpx.Client(timeout=timeout_s, transport=transport) as client:
            response = client.post(url, json=request.payload(), headers=secret_headers(secret))
    except httpx.HTTPError as exc:
        log.info("n8n not reachable for create-draft: %s", type(exc).__name__)
        return DraftResult(
            DraftOutcome.PENDING,
            message="n8n is not reachable. Start n8n and create the Gmail draft again.",
        )
    if response.status_code == 404:
        return DraftResult(
            DraftOutcome.PENDING,
            message="n8n has no active create-draft workflow. Activate it in n8n.",
        )
    if response.status_code in (401, 403):
        return DraftResult(
            DraftOutcome.FAILED,
            message="n8n refused the request. Check that the secret in .env matches n8n.",
        )
    if response.status_code >= 400:
        return DraftResult(DraftOutcome.FAILED, message=f"n8n answered {response.status_code}.")
    draft_id: str | None = None
    try:
        body = response.json()
        if isinstance(body, dict) and body.get("draft_id"):
            draft_id = str(body["draft_id"])
    except ValueError:
        pass
    return DraftResult(DraftOutcome.CREATED, draft_id=draft_id)


def create_gmail_draft_from_settings(request: GmailDraftRequest) -> DraftResult:
    """`create_gmail_draft` with the n8n URL, secret and timeout from settings."""
    settings = get_settings()
    return create_gmail_draft(
        request,
        url=webhook_url(settings.n8n_base_url, settings.n8n_create_draft_path),
        secret=settings.n8n_secret,
        timeout_s=settings.http_timeout_s,
    )
