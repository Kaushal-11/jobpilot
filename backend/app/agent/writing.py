"""Checks for the Writing rules that code can verify, shared by every text the user sends.

Used for the cover letter, the cold email and LinkedIn notes: length limits, no em or
en dashes, no stock AI words, formal "Sie" in German, and every number backed by his
facts (or quoted from the JD itself).
"""

import re

from app.agent.factcheck import FactSource, check_free_text, numbers_in
from app.models import Language
from app.tools.latex.rules import BANNED_WORDS, DASHES, PROPER_NOUN_EXCEPTIONS
from app.tools.latex.text import count_words

# Informal German address. Capitalised "Ihr/Ihnen" is the formal form and is fine.
_INFORMAL_DE = re.compile(r"\b(du|dich|dir|dein\w*|euch|euer\w*)\b")


def writing_problems(
    text: str,
    *,
    source: FactSource,
    language: Language,
    jd_text: str = "",
    max_words: int | None = None,
    max_chars: int | None = None,
    label: str = "text",
) -> list[str]:
    """Every problem with `text`, each prefixed with `label`. Empty means it passes."""
    problems: list[str] = []
    if max_words is not None:
        words = count_words(text)
        if words >= max_words:
            problems.append(f"{words} words; keep it under {max_words}")
    if max_chars is not None and len(text) >= max_chars:
        problems.append(f"{len(text)} characters; keep it under {max_chars}")
    if DASHES.search(text):
        problems.append("contains an em or en dash")
    for match in BANNED_WORDS.finditer(text):
        before = text[: match.start()]
        gap = before[len(before.rstrip()) :]
        sentence_start = not before.strip() or "\n" in gap or before.rstrip()[-1] in ".!?:"
        # A model name (SeamlessM4T) is fine; capitalised 'Seamless' opening a sentence is not.
        if match.group(0) in PROPER_NOUN_EXCEPTIONS and not sentence_start:
            continue
        problems.append(f"avoid the word '{match.group(0)}'")
    if language == Language.DE:
        informal = sorted({m.group(0) for m in _INFORMAL_DE.finditer(text)})
        if informal:
            problems.append(f"uses informal address {informal}; write with formal 'Sie'")
    jd_numbers = numbers_in(jd_text, language) | numbers_in(jd_text, Language.EN)
    unbacked = numbers_in(text, language) - jd_numbers
    if unbacked:
        check = check_free_text(label, " ".join(sorted(unbacked)), source, Language.EN)
        problems += check.problems
    return [f"{label}: {p}" for p in problems]
