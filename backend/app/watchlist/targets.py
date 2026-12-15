"""Target-role rules from `data/targets.yaml`, applied to job titles and locations.

Plain code, no Claude: the same rules decide which watchlist postings become jobs and
which Gmail alert jobs are skipped as "not a target role".
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from app.config import PROJECT_ROOT
from app.sources.arbeitsagentur import SearchSettings

DEFAULT_PATH = PROJECT_ROOT / "data" / "targets.yaml"
_SHORT = 4  # terms up to this length must match as whole words (AI, KI, ML, RAG, sr.)


class LocationRules(BaseModel):
    countries: list[str] = []
    cities: list[str] = []
    remote_ok: bool = True


class FilterSettings(BaseModel):
    """What the user is looking for: the filter's job types, a plain description of the
    work he wants (for Claude's fit score) and when a job is filtered out."""

    job_types: list[str] = Field(
        default_factory=lambda: ["werkstudent", "internship", "part_time", "thesis"]
    )
    looking_for: str = Field(
        default=(
            "Working student (Werkstudent), internship (Praktikum), part-time or thesis jobs "
            "in AI: LLMs, agents and agentic systems, NLP, speech, machine learning, data "
            "science and AI-focused software engineering. Not pure web, DevOps, sales, "
            "finance or consulting roles with AI only in the name."
        ),
        max_length=1500,
    )
    min_fit: int = Field(default=60, ge=0, le=100)
    # False: low-fit jobs stay on the board, only marked; True: they move to "Filtered out".
    auto_skip: bool = True


class TargetRules(BaseModel):
    ai: list[str] = Field(min_length=1)
    software: list[str] = []
    entry_level: list[str] = []
    exclude: list[str] = []
    locations: LocationRules = LocationRules()
    # Bundesagentur für Arbeit searches (empty: the source is off).
    arbeitsagentur: SearchSettings = SearchSettings(enabled=False)
    filter: FilterSettings = FilterSettings()


@dataclass(frozen=True)
class Match:
    ok: bool
    reason: str


def _pattern(term: str) -> re.Pattern[str]:
    """Terms match at the start of a word ("data scien" finds "Data Scientist", "voice"
    does not find "Invoice"). Short terms must be the whole word ("KI" is not "Kiel")."""
    escaped = re.escape(term.strip())
    end = r"(?!\w)" if len(term.strip()) <= _SHORT else ""
    return re.compile(rf"(?<!\w){escaped}{end}", re.IGNORECASE)


def _first(terms: list[str], text: str) -> str | None:
    return next((t for t in terms if _pattern(t).search(text)), None)


class Targets:
    def __init__(self, rules: TargetRules) -> None:
        self.rules = rules

    def title(self, title: str) -> Match:
        """Whether the job title is a target role, and why.

        A title an alert email cut short ("Praktikant*in Data Engineering und Ma...") may
        hide its target word, so it is only rejected for an exclude word; the full title is
        checked again once the job page is read."""
        r = self.rules
        excluded = _first(r.exclude, title)
        if excluded:
            return Match(False, f"title has '{excluded}'")
        ai = _first(r.ai, title)
        if ai:
            return Match(True, f"AI role ('{ai}')")
        if title.rstrip().endswith(("...", "…")):
            return Match(True, "title cut short in the alert; checked again when the page is read")
        software = _first(r.software, title)
        level = _first(r.entry_level, title)
        if software and level:
            return Match(True, f"entry-level software role ('{software}', '{level}')")
        if software:
            return Match(False, f"software role without an entry-level word ('{software}')")
        return Match(False, "no target word in the title")

    def location(self, location: str | None) -> Match:
        loc = (location or "").strip()
        if not loc:
            return Match(True, "no location given")
        rules = self.rules.locations
        if rules.remote_ok and re.search(r"remote|home ?office|mobil", loc, re.IGNORECASE):
            return Match(True, "remote")
        place = _first(rules.countries + rules.cities, loc)
        if place:
            return Match(True, f"in {place}")
        return Match(False, f"location '{loc[:60]}' is not a target location")

    def job(self, title: str, location: str | None = None) -> Match:
        by_title = self.title(title)
        if not by_title.ok:
            return by_title
        by_place = self.location(location)
        if not by_place.ok:
            return by_place
        return Match(True, f"{by_title.reason}, {by_place.reason}")


def parse_targets(text: str) -> Targets:
    return Targets(TargetRules.model_validate(yaml.safe_load(text) or {}))


@lru_cache(maxsize=4)
def _load(path: Path, mtime: float) -> Targets:
    return parse_targets(path.read_text(encoding="utf-8"))


def load_targets(path: Path = DEFAULT_PATH) -> Targets:
    """The current rules; edits to the file apply on the next check without a restart."""
    return _load(path, path.stat().st_mtime)


_HEADER = """\
# Which jobs JobPilot keeps, and what the filter looks for. Edit here or on the Filters page
# (saving there rewrites this file).
#
# Title rules (plain code, every source): a job is kept when no `exclude` word is in its
# title, and an `ai` word is in it (or a `software` word together with an `entry_level`
# word), and its location is allowed. Entries match at the start of a word; entries of up
# to 4 characters (AI, KI, ML) must be the whole word.
#
# filter: what happens next for jobs from alerts, the watchlist and the BA search. The job
# type (Werkstudent, internship, ...) is read from the title, the listing and the job text;
# Claude then scores the fit against `looking_for`. Jobs below `min_fit` move to
# "Filtered out" when auto_skip is true.
#
# arbeitsagentur: the Bundesagentur fuer Arbeit searches.

"""


def save_targets(rules: TargetRules, path: Path = DEFAULT_PATH) -> None:
    """Write the rules back as YAML (the next load sees them; comments are regenerated)."""
    data = rules.model_dump(mode="json")
    body = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=100)
    path.write_text(_HEADER + body, encoding="utf-8")
