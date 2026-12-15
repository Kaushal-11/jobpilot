"""Checks for CLAUDE.md's Resume rules and Writing rules on a CV document.

Each check returns every problem it finds, so the tailoring step can fix them all in
one retry. Errors break a hard rule; warnings are softer targets ("about 18-20 words").
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum

from app.profile import Profile, get_profile
from app.tools.latex.texdoc import Bullet, Entry, TexDocument
from app.tools.latex.text import EM_DASH, EN_DASH, count_words, first_word, latex_to_plain

PLACEHOLDER = "placeholder"
JD_SPECIFIC = "JD-specific"
JD_PROJECT_BULLETS = 2

BANNED_WORDS = re.compile(
    r"\b(leverag\w*|passionate\w*|cutting[- ]edge|delv\w*|seamless\w*|robust\w*"
    r"|spearhead\w*|thrilled)\b",
    re.IGNORECASE,
)
# Product names that look like stock words (Meta's Seamless speech models). Exempt when
# written capitalised, except as a bullet's first word (where it would read as a verb).
PROPER_NOUN_EXCEPTIONS: frozenset[str] = frozenset({"Seamless", "SeamlessM4T"})
# A digit that is not part of a name like "AI4Bharat" or "F5-TTS".
NUMBER = re.compile(r"(?<![A-Za-z])\d")
FILLER_WORDS = re.compile(r"\b(documentation|documented|readme|runbooks?)\b", re.IGNORECASE)
DASHES = re.compile(f"[{EN_DASH}{EM_DASH}]")


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class Violation:
    rule: str
    message: str
    location: str
    severity: Severity = Severity.ERROR


def kind_of_name(name: str, profile: Profile | None = None) -> str:
    """'placeholder', a locked project's name (from the profile) or 'JD-specific'."""
    profile = profile or get_profile()
    if any(marker in name for marker in profile.placeholder_markers):
        return PLACEHOLDER
    for locked in profile.locked_names:
        if locked in name:
            return locked
    return JD_SPECIFIC


def project_kind(entry: Entry, profile: Profile | None = None) -> str:
    """'placeholder', a locked project's name (from the profile) or 'JD-specific'."""
    return kind_of_name(latex_to_plain(entry.arg(0)), profile)


def word_limits(profile: Profile | None = None) -> dict[str, tuple[int, int]]:
    """Kind -> (min, max) words across all bullets of the project."""
    profile = profile or get_profile()
    limits = {JD_SPECIFIC: profile.jd_project_words}
    limits.update({p.name: p.words for p in profile.locked_projects})
    return limits


def bullet_count(kind: str, profile: Profile | None = None) -> int | None:
    """The exact number of bullets a project kind needs, if any."""
    if kind == JD_SPECIFIC:
        return JD_PROJECT_BULLETS
    locked = (profile or get_profile()).locked(kind)
    return locked.bullets if locked else None


def bullet_word_range(kind: str, profile: Profile | None = None) -> tuple[int, int] | None:
    """'About 18-20 words' per bullet allows 17-21; None when the kind has no target."""
    locked = (profile or get_profile()).locked(kind)
    if locked is None or locked.bullet_words is None:
        return None
    low, high = locked.bullet_words
    return low - 1, high + 1


def _bullets(doc: TexDocument) -> Iterator[tuple[str, Bullet]]:
    for kind, entries in (("project", doc.projects), ("experience", doc.experiences)):
        for entry in entries:
            if entry.bullets is None:
                continue
            for n, bullet in enumerate(entry.bullets.items, start=1):
                yield f"{kind} '{entry.title}', bullet {n}", bullet


def check_placeholder(doc: TexDocument) -> list[Violation]:
    markers = get_profile().placeholder_markers
    label = f"The {markers[0]} placeholder" if markers else "The placeholder"
    return [
        Violation(
            "placeholder",
            f"{label} is not a real project. Replace or remove it.",
            f"project '{p.title}'",
        )
        for p in doc.projects
        if project_kind(p) == PLACEHOLDER
    ]


def check_unique_verbs(doc: TexDocument) -> list[Violation]:
    seen: dict[str, str] = {}
    out: list[Violation] = []
    for location, bullet in _bullets(doc):
        verb = first_word(bullet.plain)
        if verb in seen:
            out.append(
                Violation(
                    "unique-verb",
                    f"Starts with '{verb}', already used in {seen[verb]}.",
                    location,
                )
            )
        else:
            seen[verb] = location
    return out


def check_numbers(doc: TexDocument) -> list[Violation]:
    return [
        Violation("has-number", "Bullet has no number (metric, scale, count).", location)
        for location, bullet in _bullets(doc)
        if not NUMBER.search(bullet.plain)
    ]


def _bullet_words(entry: Entry) -> list[int]:
    return [count_words(b.plain) for b in entry.bullets.items] if entry.bullets else []


def check_project_slots(doc: TexDocument) -> list[Violation]:
    out: list[Violation] = []
    profile = get_profile()
    kinds = [project_kind(p, profile) for p in doc.projects]
    for required in profile.locked_names:
        if required not in kinds:
            out.append(
                Violation("project-slots", f"The {required} project is missing.", "projects")
            )
    jd_slots = [i for i, k in enumerate(kinds) if k == JD_SPECIFIC]
    if len(jd_slots) > 1:
        out.append(Violation("project-slots", "More than one JD-specific project.", "projects"))
    if jd_slots and jd_slots[0] != 0:
        out.append(
            Violation("project-slots", "The JD-specific project must be slot 1.", "projects")
        )

    limits = word_limits(profile)
    for entry, kind in zip(doc.projects, kinds, strict=True):
        if kind not in limits:
            continue
        counts = _bullet_words(entry)
        low, high = limits[kind]
        total = sum(counts)
        location = f"project '{entry.title}'"
        if not low <= total <= high:
            out.append(
                Violation(
                    "word-limit", f"{total} words in bullets; must be {low}-{high}.", location
                )
            )
        needed = bullet_count(kind, profile)
        if needed is not None and len(counts) != needed:
            out.append(
                Violation("word-limit", f"Has {len(counts)} bullets; needs {needed}.", location)
            )
        per_bullet = bullet_word_range(kind, profile)
        if per_bullet is not None:
            b_low, b_high = per_bullet
            for n, words in enumerate(counts, start=1):
                if not b_low <= words <= b_high:
                    out.append(
                        Violation(
                            "word-limit",
                            f"Bullet {n} has {words} words; aim for about "
                            f"{b_low + 1}-{b_high - 1}.",
                            location,
                            Severity.WARNING,
                        )
                    )
    return out


def _editable_texts(doc: TexDocument) -> Iterator[tuple[str, str]]:
    yield "role", doc.role
    for p in doc.projects:
        yield f"project '{p.title}' name", p.arg(0)
        yield f"project '{p.title}' tech line", p.arg(1)
    for e in doc.experiences:
        yield f"experience '{e.title}' tech line", e.arg(4)
    for location, bullet in _bullets(doc):
        yield location, bullet.text
    for s in doc.skills:
        yield f"skills '{s.arg(0)}'", s.arg(1)


def check_writing(doc: TexDocument) -> list[Violation]:
    out: list[Violation] = []
    for location, text in _editable_texts(doc):
        plain = latex_to_plain(text)
        if DASHES.search(plain):
            out.append(Violation("no-dashes", "Contains an em or en dash.", location))
        for match in BANNED_WORDS.finditer(plain):
            first_word_of_bullet = match.start() == 0 and ", bullet " in location
            if match.group(0) in PROPER_NOUN_EXCEPTIONS and not first_word_of_bullet:
                continue
            out.append(Violation("stock-words", f"Avoid the word '{match.group(0)}'.", location))
    for location, bullet in _bullets(doc):
        if FILLER_WORDS.search(bullet.plain):
            out.append(
                Violation(
                    "technical-only",
                    "Bullets should be technical; avoid documentation or README filler.",
                    location,
                    Severity.WARNING,
                )
            )
    return out


def check_resume(doc: TexDocument) -> list[Violation]:
    """Run every Resume and Writing rule check."""
    return [
        *check_placeholder(doc),
        *check_project_slots(doc),
        *check_unique_verbs(doc),
        *check_numbers(doc),
        *check_writing(doc),
    ]
