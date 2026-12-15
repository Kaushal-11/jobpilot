"""Turn an HTML fragment (a job description) into readable plain text.

Block elements become line breaks, list items become "- " lines, scripts and styles are
dropped. Used for schema.org `JobPosting.description` and other HTML job texts.
"""

import html
import re
from html.parser import HTMLParser

_BLOCK = frozenset(
    {"p", "div", "br", "section", "article", "header", "footer", "ul", "ol", "table", "tr"}
    | {"h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "hr", "dl", "dt", "dd"}
)
_SKIP = frozenset({"script", "style", "noscript", "template", "svg", "head"})


class _TextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in _SKIP:
            self._skip_depth += 1
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in ("br", "hr"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIP:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def tidy(text: str) -> str:
    """Collapse runs of spaces, trim every line and allow at most one empty line."""
    lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in text.splitlines()]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def html_to_text(fragment: str) -> str:
    """Plain text of an HTML fragment. Text without tags is only unescaped and tidied."""
    if "<" not in fragment:
        unescaped = html.unescape(fragment)
        if re.search(r"</?(p|li|ul|br|div|strong)\b", unescaped, re.IGNORECASE):
            return html_to_text(unescaped)  # the HTML itself was escaped
        return tidy(unescaped)
    collector = _TextCollector()
    collector.feed(fragment)
    collector.close()
    # A description is sometimes escaped twice (&amp;lt;p&amp;gt;): unescape once more.
    text = "".join(collector.parts)
    if "<" in text and re.search(r"</?(p|li|ul|br|div|strong)\b", text, re.IGNORECASE):
        return html_to_text(text)
    return tidy(text)
