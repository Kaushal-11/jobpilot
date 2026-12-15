"""Open one page in headless Chromium (Playwright) and return what a person would see.

Used only for pages that need JavaScript: job pages from links the user pasted or that
arrived in his alert emails, and careers pages of watchlist companies. One page at a
time (a lock), images, fonts and media are not loaded, and every call has a timeout.
Playwright is imported lazily, so the rest of the app and the tests run without it.
"""

import contextlib
import logging
import threading
from dataclasses import dataclass, field

from app.config import get_settings

log = logging.getLogger("jobpilot.browser")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
MAX_LINKS = 600
_BLOCKED_RESOURCES = frozenset({"image", "font", "media"})
_lock = threading.Lock()

# Runs in the page: the text of its main content and every link with its text.
_MAIN_TEXT_JS = """() => {
  const main = document.querySelector('main, [role=main], article') || document.body;
  return main ? main.innerText : '';
}"""
_LINKS_JS = """() => Array.from(document.querySelectorAll('a[href]')).map(a => [
  (a.innerText || a.getAttribute('aria-label') || '').trim().slice(0, 300), a.href
])"""


class BrowserError(Exception):
    """The page could not be opened, or Playwright is not installed."""


@dataclass(frozen=True)
class RenderedPage:
    url: str  # after redirects
    status: int | None
    html: str
    text: str  # inner text of <main>/<article>, else the body
    links: list[tuple[str, str]] = field(default_factory=list)  # (text, absolute href)
    requests: list[str] = field(default_factory=list)  # fetch/XHR calls the page made


def render(url: str, *, timeout_s: float | None = None, settle_ms: int = 2500) -> RenderedPage:
    """Open `url`, wait for it to settle and read it. Raises BrowserError."""
    settings = get_settings()
    if not settings.browser_enabled:
        raise BrowserError("The browser is turned off (JOBPILOT_BROWSER_ENABLED=false).")
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import Route, sync_playwright
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise BrowserError("Playwright is not installed.") from exc

    timeout_ms = int((timeout_s or settings.browser_timeout_s) * 1000)
    requests: list[str] = []

    def skip_heavy(route: Route) -> None:
        if route.request.resource_type in _BLOCKED_RESOURCES:
            route.abort()
        else:
            route.continue_()

    with _lock:
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                try:
                    context = browser.new_context(
                        locale="de-DE",
                        user_agent=USER_AGENT,
                        viewport={"width": 1280, "height": 900},
                    )
                    page = context.new_page()
                    page.route("**/*", skip_heavy)
                    page.on(
                        "request",
                        lambda r: (
                            requests.append(r.url) if r.resource_type in ("fetch", "xhr") else None
                        ),
                    )
                    response = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                    # Pages with endless polling never go idle; read them anyway.
                    with contextlib.suppress(PlaywrightError):
                        page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 8000))
                    page.wait_for_timeout(settle_ms)
                    links = [(str(t), str(h)) for t, h in page.evaluate(_LINKS_JS)][:MAX_LINKS]
                    return RenderedPage(
                        url=page.url,
                        status=response.status if response else None,
                        html=page.content(),
                        text=str(page.evaluate(_MAIN_TEXT_JS) or ""),
                        links=links,
                        requests=requests[:500],
                    )
                finally:
                    browser.close()
        except PlaywrightError as exc:
            log.info("Browser could not open %s: %s", url[:120], str(exc).splitlines()[0][:200])
            raise BrowserError(f"The browser could not open the page: {str(exc)[:200]}") from exc
