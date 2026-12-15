"""Shared bits for talking to the local n8n instance in both directions.

One shared secret protects the webhooks: the backend sends it to n8n, and n8n sends it
back on its ingest calls. n8n stores it as a "Header Auth" credential, so no secret
ever sits in the exported workflow JSON.
"""

SECRET_HEADER = "X-JobPilot-Secret"


def webhook_url(base_url: str, path: str) -> str:
    return base_url.rstrip("/") + "/" + path.lstrip("/")


def secret_headers(secret: str | None) -> dict[str, str]:
    return {SECRET_HEADER: secret} if secret else {}
