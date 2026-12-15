"""Shared bits for talking to the local n8n instance in both directions.

One shared secret protects the webhooks: the backend sends it to n8n, and n8n sends it
back on its ingest calls. n8n stores it as a "Header Auth" credential, so no secret
ever sits in the exported workflow JSON.
"""

import logging

import httpx

SECRET_HEADER = "X-JobPilot-Secret"
log = logging.getLogger("jobpilot.n8n")


def webhook_url(base_url: str, path: str) -> str:
    return base_url.rstrip("/") + "/" + path.lstrip("/")


def secret_headers(secret: str | None) -> dict[str, str]:
    return {SECRET_HEADER: secret} if secret else {}


def trigger_webhook(
    url: str,
    *,
    secret: str | None = None,
    timeout_s: float = 20.0,
    transport: httpx.BaseTransport | None = None,
) -> str | None:
    """POST an empty JSON body to an n8n webhook. None when n8n accepted it, else why not.

    Never raises: n8n being down is normal when Docker is not running.
    """
    try:
        with httpx.Client(timeout=timeout_s, transport=transport) as client:
            response = client.post(url, json={}, headers=secret_headers(secret))
    except httpx.HTTPError as exc:
        log.info("n8n not reachable for %s: %s", url, type(exc).__name__)
        return "n8n is not reachable. Start Docker Desktop (n8n runs in it)."
    if response.status_code == 404:
        return "n8n has no active workflow for this webhook. Import or activate it in n8n."
    if response.status_code in (401, 403):
        return "n8n refused the request. Check that the secret in .env matches n8n."
    if response.status_code >= 400:
        return f"n8n answered {response.status_code}."
    return None
