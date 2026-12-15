"""Live checks for a CV draft: the Resume and Writing rules field by field, plus the
whole-CV checks (structure against the master, project slots and word limits).

Numbers and tools that are not in facts.yaml or the user's answers are warnings here,
never errors: their edits are their own statement for this one job. Nothing is saved.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, Field

from app.agent.factcheck import FactSource, numbers_in
from app.agent.tailor import MAX_HIGHLIGHTS
from app.cveditor.fields import (
    CvContent,
    apply_content,
    field_texts,
    highlight_count,
    locked_projects,
    plain,
    read_content,
)
from app.models import Language
from app.profile import get_profile
from app.tools.latex.rules import (
    BANNED_WORDS,
    DASHES,
    FILLER_WORDS,
    NUMBER,
    PROPER_NOUN_EXCEPTIONS,
    Severity,
    bullet_word_range,
    check_placeholder,
    check_project_slots,
    word_limits,
)
from app.tools.latex.structure import check_structure
from app.tools.latex.texdoc import TexDocument, TexEditError
from app.tools.latex.text import count_words, first_word


class Issue(BaseModel):
    rule: str
    message: str
    severity: Severity = Severity.ERROR


class FieldCheck(BaseModel):
    words: int | None = None  # bullets only
    verb: str | None = None  # bullets only: the first word
    issues: list[Issue] = Field(default_factory=list)


class ProjectWords(BaseModel):
    index: int
    kind: str
    words: int
    low: int
    high: int


class CheckReport(BaseModel):
    fields: dict[str, FieldCheck]
    projects: list[ProjectWords]
    problems: list[str]  # whole-CV errors (structure, slots, a field that cannot be written)
    warnings: list[str]
    errors: int  # all errors, fields and whole CV

    @property
    def ok(self) -> bool:
        return self.errors == 0


@dataclass(frozen=True)
class CheckContext:
    """What the checks compare against, built once per request."""

    master: TexDocument
    source: FactSource
    language: Language

    def known_numbers(self) -> set[str]:
        text = " ".join(self.source.facts.values())
        return numbers_in(text, Language.EN) | numbers_in(text, Language.DE)


def _is_bullet(key: str) -> bool:
    return ".bullet." in key


def _writing_issues(key: str, text: str) -> list[Issue]:
    issues: list[Issue] = []
    if DASHES.search(text):
        issues.append(Issue(rule="no-dashes", message="Contains an em or en dash."))
    for match in BANNED_WORDS.finditer(text):
        at_start = match.start() == 0 and _is_bullet(key)
        if match.group(0) in PROPER_NOUN_EXCEPTIONS and not at_start:
            continue
        issues.append(Issue(rule="stock-words", message=f"Avoid the word '{match.group(0)}'."))
    return issues


def _fact_issues(
    key: str, text: str, ctx: CheckContext, known: set[str], master_texts: dict[str, str]
) -> list[Issue]:
    """Warnings for numbers and tools that facts.yaml and the answers do not back."""
    issues: list[Issue] = []
    if _is_bullet(key) or key == "role":
        missing = sorted(numbers_in(text, ctx.language) - known)
        if missing:
            issues.append(
                Issue(
                    rule="fact",
                    message=f"{', '.join(missing)} not in facts.yaml or your answers.",
                    severity=Severity.WARNING,
                )
            )
    if key.endswith(".tech") or key.startswith("skill."):
        unknown = [
            item.strip()
            for item in text.split(",")
            if item.strip() and not ctx.source.has_tool(item.strip())
        ]
        if unknown:
            issues.append(
                Issue(
                    rule="fact",
                    message=f"Not in facts.yaml or your answers: {', '.join(unknown)}.",
                    severity=Severity.WARNING,
                )
            )
    if key == "role" and text.strip() and text.strip() != master_texts.get("role", "").strip():
        allowed = {r.casefold() for r in ctx.source.roles}
        if " ".join(text.casefold().split()) not in allowed:
            issues.append(
                Issue(
                    rule="fact",
                    message="This role line is not the master's or the one gap analysis suggested.",
                    severity=Severity.WARNING,
                )
            )
    return issues


def check_fields(content: CvContent, ctx: CheckContext) -> dict[str, FieldCheck]:
    master_texts = dict(field_texts(read_content(ctx.master)))
    known = ctx.known_numbers()
    out: dict[str, FieldCheck] = {}
    verbs: dict[str, str] = {}
    for key, text in field_texts(content):
        readable = plain(text)
        check = FieldCheck()
        if _is_bullet(key):
            check.words = count_words(readable)
            check.verb = first_word(readable) or None
            if not readable:
                check.issues.append(
                    Issue(
                        rule="empty",
                        message="Empty bullet; it is dropped on save.",
                        severity=Severity.WARNING,
                    )
                )
            elif not NUMBER.search(readable):
                check.issues.append(
                    Issue(rule="has-number", message="No number (metric, scale or count).")
                )
            if check.verb:
                if check.verb in verbs:
                    check.issues.append(
                        Issue(rule="unique-verb", message=f"'{check.verb}' starts another bullet.")
                    )
                    first = out[verbs[check.verb]]
                    if not any(i.rule == "unique-verb" for i in first.issues):
                        first.issues.append(
                            Issue(
                                rule="unique-verb", message=f"'{check.verb}' starts another bullet."
                            )
                        )
                else:
                    verbs[check.verb] = key
            if FILLER_WORDS.search(readable):
                check.issues.append(
                    Issue(
                        rule="technical-only",
                        message="Keep bullets technical; no documentation or README filler.",
                        severity=Severity.WARNING,
                    )
                )
            per_bullet = _bullet_words(content, key)
            if per_bullet is not None and check.words is not None:
                low, high = per_bullet
                if not low <= check.words <= high:
                    check.issues.append(
                        Issue(
                            rule="word-limit",
                            message=f"{check.words} words; aim for about {low + 1}-{high - 1}.",
                            severity=Severity.WARNING,
                        )
                    )
        check.issues += _writing_issues(key, readable)
        check.issues += _fact_issues(key, readable, ctx, known, master_texts)
        out[key] = check
    return out


def _bullet_words(content: CvContent, key: str) -> tuple[int, int] | None:
    """The per-bullet word range of a project bullet's project, if it has one."""
    if not key.startswith("project."):
        return None
    return bullet_word_range(content.projects[int(key.split(".")[1])].kind)


def project_words(content: CvContent) -> list[ProjectWords]:
    out: list[ProjectWords] = []
    limits = word_limits()
    for i, p in enumerate(content.projects):
        if p.removed or p.kind not in limits:
            continue
        low, high = limits[p.kind]
        words = sum(count_words(plain(b)) for b in p.bullets if b.strip())
        out.append(ProjectWords(index=i, kind=p.kind, words=words, low=low, high=high))
    return out


def check_draft(current: TexDocument, content: CvContent, ctx: CheckContext) -> CheckReport:
    """Every check on a draft, without saving it."""
    fields = check_fields(content, ctx)
    problems: list[str] = []
    warnings: list[str] = []
    try:
        doc = apply_content(current, content)
    except TexEditError as exc:
        problems.append(str(exc))
    else:
        problems += [f"Structure: {p}" for p in check_structure(ctx.master, doc)]
        for v in [*check_placeholder(doc), *check_project_slots(doc)]:
            if v.rule == "word-limit" and v.severity == Severity.WARNING:
                continue  # shown on the bullet itself
            line = f"{v.location}: {v.message}"
            (warnings if v.severity == Severity.WARNING else problems).append(line)
    highlights = sum(highlight_count(t) for k, t in field_texts(content) if _is_bullet(k))
    if highlights > MAX_HIGHLIGHTS:
        warnings.append(f"{highlights} highlights; keep it to {MAX_HIGHLIGHTS} or fewer.")
    if any(p.removed and p.kind in locked_projects() for p in content.projects):
        problems.append(f"{get_profile().locked_list()} always stay on the CV.")
    field_errors = sum(1 for c in fields.values() for i in c.issues if i.severity == Severity.ERROR)
    return CheckReport(
        fields=fields,
        projects=project_words(content),
        problems=problems,
        warnings=warnings,
        errors=field_errors + len(problems),
    )


def issues_text(report: CheckReport, labels: Sequence[tuple[str, str]] = ()) -> list[str]:
    """Errors as lines for a version's problem list: "MediBot, bullet 2: No number"."""
    names = dict(labels)
    lines = [
        f"{names.get(key, key)}: {issue.message}"
        for key, check in report.fields.items()
        for issue in check.issues
        if issue.severity == Severity.ERROR
    ]
    return lines + report.problems
