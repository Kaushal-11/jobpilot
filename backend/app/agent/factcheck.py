"""Fact check for tailored text: no number, tool, title or reference that is not backed.

Hard rule 1 (no invented facts) is enforced in code, not by asking a model:
- every number in a bullet must appear in the facts that bullet cites (facts.yaml or
  the user's answers for this job), in English or German notation;
- every tool in a tech line or skill list must be one the user has: listed in facts.yaml,
  mentioned in a fact or answer, or already in his own master CV (minus the placeholder);
- the role line must be the master's or the one gap analysis suggested;
- every cited reference must exist.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from app.models import Language

# A number not glued to a preceding letter, so "Qwen3" or "AI4Bharat" are names, not
# metrics, while "0.23", "97,4", "1.200" and "100+" are numbers.
_NUMBER = re.compile(r"(?<![A-Za-zÄÖÜäöüß])\d+(?:[.,]\d+)*")
_THOUSANDS_DE = re.compile(r"^\d{1,3}(?:\.\d{3})+$")
_THOUSANDS_EN = re.compile(r"^\d{1,3}(?:,\d{3})+$")


def normalize_number(token: str, language: Language) -> str:
    """'1.200' (de) and '1,200' (en) -> '1200'; '0,23' (de) -> '0.23'; '97.40' -> '97.4'."""
    token = token.strip(".,")
    if language == Language.DE:
        if _THOUSANDS_DE.match(token):
            token = token.replace(".", "")
        token = token.replace(",", ".")
    else:
        if _THOUSANDS_EN.match(token):
            token = token.replace(",", "")
        token = token.replace(",", ".")
    whole, _, fraction = token.partition(".")
    whole = whole.lstrip("0") or "0"
    fraction = fraction.rstrip("0")
    return f"{whole}.{fraction}" if fraction else whole


def numbers_in(text: str, language: Language) -> set[str]:
    return {normalize_number(m.group(0), language) for m in _NUMBER.finditer(text)}


def _tool_key(text: str) -> str:
    return " ".join(text.casefold().replace("\\&", "&").split())


@dataclass(frozen=True)
class FactSource:
    """Everything a tailored text may draw on. Built once per job."""

    facts: Mapping[str, str]  # ref -> fact text (facts.yaml and answers)
    tools: frozenset[str]  # tool names the user has, any case
    roles: frozenset[str]  # allowed role lines

    @classmethod
    def build(
        cls,
        facts: Mapping[str, str],
        tools: Iterable[str],
        roles: Iterable[str],
    ) -> "FactSource":
        return cls(
            facts=dict(facts),
            tools=frozenset(_tool_key(t) for t in tools if t.strip()),
            roles=frozenset(_tool_key(r) for r in roles if r.strip()),
        )

    def _corpus(self) -> str:
        return _tool_key(" ".join(self.facts.values()))

    def has_tool(self, item: str) -> bool:
        """Listed as a tool, or named as a whole word or phrase in some fact or answer."""
        key = _tool_key(item)
        if key in self.tools:
            return True
        if len(key) < 2:
            return False
        pattern = rf"(?<![\w]){re.escape(key)}(?![\w])"
        return re.search(pattern, self._corpus()) is not None


@dataclass
class TextCheck:
    """Result for one bullet or text: which numbers or references failed."""

    location: str
    text: str
    evidence: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def check_cited_text(
    location: str,
    text: str,
    evidence: Sequence[str],
    source: FactSource,
    language: Language,
) -> TextCheck:
    """A bullet must cite real facts, and its numbers must come from those facts."""
    result = TextCheck(location, text, list(evidence))
    unknown = [ref for ref in evidence if ref not in source.facts]
    if unknown:
        result.problems.append(f"cites unknown references {unknown}")
    cited = " ".join(source.facts[ref] for ref in evidence if ref in source.facts)
    allowed = numbers_in(cited, Language.EN) | numbers_in(cited, Language.DE)
    missing = sorted(numbers_in(text, language) - allowed)
    if missing:
        hint = (
            "cite the fact that contains them"
            if not evidence
            else "they are not in the cited facts; cite the right fact or drop the numbers"
        )
        result.problems.append(f"numbers {missing}: {hint}")
    return result


def check_free_text(location: str, text: str, source: FactSource, language: Language) -> TextCheck:
    """Text without per-line citations (cover letter): numbers must exist in any fact."""
    return check_cited_text(location, text, list(source.facts), source, language)


def check_tools(location: str, items: Iterable[str], source: FactSource) -> list[str]:
    unknown = [item for item in items if item.strip() and not source.has_tool(item)]
    if not unknown:
        return []
    return [f"{location}: {unknown} not in facts.yaml or your answers; remove them"]


def check_role(role: str, source: FactSource) -> list[str]:
    if not role.strip() or _tool_key(role) in source.roles:
        return []
    allowed = ", ".join(sorted(source.roles))
    return [f"role line '{role}' is not allowed; use one of: {allowed}"]
