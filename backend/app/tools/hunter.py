"""Hunter.io (free tier): verified HR and recruiter emails for a company domain.

- The API key goes in the `X-API-KEY` header, never in the URL, so it cannot end up in
  request logs. It is never logged or returned.
- Before any search, the free `/account` endpoint (it does not use up searches) tells
  how many searches are left. At zero, nothing is searched and the caller reports it.
- The free plan has 50 searches a month; the contacts node spends at most one per job.
- Only emails Hunter marks as verified (`verification.status == "valid"`) with at least
  `min_confidence` are kept.
"""

import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

log = logging.getLogger("jobpilot.hunter")

# Hunter departments that hold recruiters and HR people.
HR_DEPARTMENTS: tuple[str, ...] = ("hr",)


class HunterError(Exception):
    pass


class HunterQuotaReached(HunterError):
    def __init__(self, used: int | None = None, available: int | None = None) -> None:
        self.used = used
        self.available = available
        counts = f" ({used}/{available} searches used)" if available else ""
        super().__init__(f"Hunter monthly search quota or rate limit reached{counts}.")


@dataclass(frozen=True)
class HunterEmail:
    email: str
    first_name: str | None
    last_name: str | None
    position: str | None
    department: str | None
    confidence: int
    status: str | None
    source_url: str | None

    @property
    def name(self) -> str | None:
        full = " ".join(p for p in (self.first_name, self.last_name) if p)
        return full or None


@dataclass
class HunterResult:
    emails: list[HunterEmail] = field(default_factory=list)
    dropped: int = 0  # found but not verified, or below the confidence threshold
    searches_left: int | None = None


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _parse_email(raw: dict[str, Any]) -> HunterEmail | None:
    value = raw.get("value") or raw.get("email")
    if not isinstance(value, str) or "@" not in value:
        return None
    verification = raw.get("verification") or {}
    sources = raw.get("sources") or []
    source = next((s.get("uri") for s in sources if isinstance(s, dict) and s.get("uri")), None)
    return HunterEmail(
        email=value.strip().lower(),
        first_name=raw.get("first_name"),
        last_name=raw.get("last_name"),
        position=raw.get("position"),
        department=raw.get("department"),
        confidence=_int(raw.get("confidence", raw.get("score"))),
        status=verification.get("status") if isinstance(verification, dict) else None,
        source_url=source,
    )


class HunterClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.hunter.io/v2",
        timeout_s: float = 20.0,
        min_confidence: int = 90,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.min_confidence = min_confidence
        self._client = httpx.Client(
            base_url=base_url,
            headers={"X-API-KEY": api_key},
            timeout=timeout_s,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "HunterClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._client.get(path, params=params)
        except httpx.HTTPError as exc:
            raise HunterError(f"Hunter request failed: {type(exc).__name__}") from exc
        if response.status_code == 401:
            raise HunterError("Hunter rejected the API key (401). Check JOBPILOT_HUNTER_API_KEY.")
        if response.status_code == 429:
            raise HunterQuotaReached()
        if response.status_code >= 400:
            details = ""
            try:
                errors = response.json().get("errors") or []
                details = "; ".join(
                    str(e.get("details", "")) for e in errors if isinstance(e, dict)
                )
            except ValueError:
                pass
            raise HunterError(f"Hunter error {response.status_code}: {details or 'no details'}")
        data = response.json().get("data")
        if not isinstance(data, dict):
            raise HunterError("Hunter returned no data.")
        return data

    def searches_left(self) -> int:
        """Remaining searches this month. Calling /account does not use a search."""
        data = self._get("/account", {})
        searches = (data.get("requests") or {}).get("searches") or {}
        used, available = _int(searches.get("used")), _int(searches.get("available"))
        remaining = (
            _int(searches["remaining"]) if "remaining" in searches else max(available - used, 0)
        )
        if available and remaining <= 0:
            raise HunterQuotaReached(used, available)
        return remaining

    def _keep(self, email: HunterEmail | None) -> bool:
        return (
            email is not None
            and email.status == "valid"
            and email.confidence >= self.min_confidence
        )

    def hr_emails(self, domain: str, limit: int = 10) -> HunterResult:
        """Verified HR and recruiter emails at `domain` (one search)."""
        left = self.searches_left()
        data = self._get(
            "/domain-search",
            {"domain": domain, "department": ",".join(HR_DEPARTMENTS), "limit": limit},
        )
        parsed = [_parse_email(e) for e in data.get("emails") or [] if isinstance(e, dict)]
        kept = [e for e in parsed if self._keep(e)]
        result = HunterResult(
            emails=[e for e in kept if e is not None],
            dropped=len(parsed) - len(kept),
            searches_left=left - 1,
        )
        log.info("hunter domain-search kept=%d dropped=%d", len(result.emails), result.dropped)
        return result

    def find_person(self, domain: str, first_name: str, last_name: str) -> HunterEmail | None:
        """A named person's email (e.g. the JD's contact), only if verified."""
        self.searches_left()
        data = self._get(
            "/email-finder", {"domain": domain, "first_name": first_name, "last_name": last_name}
        )
        email = _parse_email({**data, "value": data.get("email")})
        return email if self._keep(email) else None
