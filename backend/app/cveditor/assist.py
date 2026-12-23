"""Claude helps with the CV editor: "rewrite this" for one field, and the CV chat.

Claude only proposes. Nothing is written until the user picks an option or applies an
edit. Every proposal goes through the same fact check as tailoring: numbers must come
from the facts it cites, tools must be ones he has. The current lines of this job's CV
count as facts for this job (`cv:<field>`), because he wrote or approved them.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.agent.cv_context import Fact, render_catalog
from app.agent.factcheck import FactSource, check_cited_text, check_tools
from app.cveditor.fields import CvContent, field_label, field_texts, plain, slot_position
from app.llm.claude import run_structured
from app.llm.prompts import PROMPTS_DIR, load_prompt
from app.models import Language
from app.profile import get_profile
from app.tools.latex.rules import word_limits
from app.tools.latex.text import count_words, first_word

Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
MAX_HISTORY = 12


class RewriteOption(BaseModel):
    text: Line
    evidence: list[str] = Field(default_factory=list)
    note: Short = ""


class RewriteOptions(BaseModel):
    options: list[RewriteOption] = Field(min_length=1, max_length=3)


class ProposedEdit(BaseModel):
    field: str
    text: Line
    evidence: list[str] = Field(default_factory=list)
    why: Short = ""


class ChatReply(BaseModel):
    reply: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)]
    edits: list[ProposedEdit] = Field(default_factory=list, max_length=6)


@dataclass(frozen=True)
class AssistContext:
    """Everything Claude may draw on for this job's CV, built once per request."""

    role: str
    company: str
    language: Language
    jd_skills: tuple[str, ...]
    facts: tuple[Fact, ...]  # facts.yaml and answers
    tools: frozenset[str]
    roles: frozenset[str]
    content: CvContent  # the draft as it is on screen, unsaved edits included

    def catalog(self) -> list[Fact]:
        return [*self.facts, *cv_facts(self.content)]

    def source(self) -> FactSource:
        return FactSource.build({f.ref: f.text for f in self.catalog()}, self.tools, self.roles)


def cv_facts(content: CvContent) -> list[Fact]:
    return [
        Fact(f"cv:{key}", f"{field_label(content, key)}: {plain(text)}")
        for key, text in field_texts(content)
        if text.strip()
    ]


def cv_text(content: CvContent) -> str:
    return "\n".join(f"{field_label(content, k)}: {plain(t)}" for k, t in field_texts(content))


def _language(language: Language) -> str:
    if language == Language.DE:
        return (
            "German, in the noun style of the current CV, with German number notation "
            "(0,23; 97,4 %). English technical terms that are normal in German CVs stay."
        )
    return "English."


def field_rules(content: CvContent, key: str) -> str:
    """The rules one field must follow, in words, for the prompt."""
    parts = key.split(".")
    if parts[0] == "role":
        return "The role line under his name: a short job title that honestly fits him."
    if parts[0] == "skill":
        label = content.skills[int(parts[1])].label
        return (
            f"The items of the skill category '{label}': only skills the facts show he has, "
            "JD-relevant ones first, about the same length as now."
        )
    if parts[2] == "tech":
        return "A tech line: tools from the facts, comma separated, about the same length."
    if parts[2] == "name":
        return "The name of the slot 1 project: one of his real projects from the facts."
    used = sorted(
        {
            first_word(plain(t))
            for k, t in field_texts(content)
            if ".bullet." in k and k != key and t.strip()
        }
        - {""}
    )
    rule = (
        "A bullet: start with an action word that no other bullet uses (taken: "
        f"{', '.join(used)}), contain at least one number from the facts, purely technical "
        "(method, stack, metric)."
    )
    if parts[0] == "project":
        index, bullet = int(parts[1]), int(parts[3])
        project = content.projects[index]
        limits = word_limits(slot_position(content, index))
        if limits is not None:
            low, high = limits
            others = sum(
                count_words(plain(b)) for j, b in enumerate(project.bullets) if j != bullet
            )
            rule += (
                f" The project's bullets together need {low}-{high} words; the other "
                f"bullets have {others}, so this one needs about {max(low - others, 8)}-"
                f"{max(high - others, 10)} words."
            )
    else:
        rule += " About 20-30 words."
    return rule


def proposal_problems(
    key: str, text: str, evidence: Sequence[str], ctx: AssistContext
) -> list[str]:
    """Why a proposed text may not be used (empty when it is fine)."""
    if "\\" in text:
        return ["plain text only, no backslashes or LaTeX"]
    source = ctx.source()
    readable = plain(text)
    if key.endswith(".tech") or key.startswith("skill."):
        unknown = [ref for ref in evidence if ref not in source.facts]
        problems = [f"cites unknown references {unknown}"] if unknown else []
        return problems + check_tools(key, readable.split(","), source)
    result = check_cited_text(key, readable, evidence, source, ctx.language)
    return result.problems


def _base_values(ctx: AssistContext) -> dict[str, str]:
    return {
        "role": ctx.role,
        "company": ctx.company,
        "language": _language(ctx.language),
        "facts": render_catalog(ctx.catalog()),
        "jd_skills": ", ".join(ctx.jd_skills) or "(none listed)",
    }


# ---------- rewrite this ----------


@dataclass(frozen=True)
class RewriteInputs:
    ctx: AssistContext
    key: str
    instruction: str


def build_rewrite_prompt(inputs: RewriteInputs) -> str:
    content = inputs.ctx.content
    current = dict(field_texts(content))[inputs.key]
    return load_prompt(
        "cv_rewrite",
        PROMPTS_DIR,
        **_base_values(inputs.ctx),
        cv_text=cv_text(content),
        field_label=field_label(content, inputs.key),
        current_text=current or "(empty)",
        field_rules=field_rules(content, inputs.key),
        instruction=inputs.instruction.strip() or "Make it stronger and closer to the job.",
    )


def rewrite_field(inputs: RewriteInputs) -> RewriteOptions:
    """Up to 3 options for one field. Options that fail the fact check are dropped;
    if all fail, Claude gets one retry with the reasons."""

    def check(out: RewriteOptions) -> None:
        bad = [
            f"option {n}: {'; '.join(problems)}"
            for n, o in enumerate(out.options, start=1)
            if (problems := proposal_problems(inputs.key, o.text, o.evidence, inputs.ctx))
        ]
        if len(bad) == len(out.options):
            raise ValueError("; ".join(bad))

    result = run_structured("cv_rewrite", build_rewrite_prompt(inputs), RewriteOptions, check=check)
    kept = [
        o
        for o in result.options
        if not proposal_problems(inputs.key, o.text, o.evidence, inputs.ctx)
    ]
    return RewriteOptions(options=kept)


# ---------- CV chat ----------


@dataclass(frozen=True)
class ChatInputs:
    ctx: AssistContext
    history: tuple[tuple[str, str], ...]  # (role, text), oldest first
    message: str


def build_chat_prompt(inputs: ChatInputs) -> str:
    content = inputs.ctx.content
    fields = "\n".join(f"{key} = {text}" for key, text in field_texts(content))
    history = "\n".join(
        f"{get_profile().first_name if role == 'user' else 'You'}: {text}"
        for role, text in inputs.history[-MAX_HISTORY:]
    )
    return load_prompt(
        "cv_chat",
        PROMPTS_DIR,
        **_base_values(inputs.ctx),
        fields=fields,
        history=history or "(new chat)",
        message=inputs.message.strip(),
    )


def chat_reply(inputs: ChatInputs) -> ChatReply:
    keys = {key for key, _ in field_texts(inputs.ctx.content)}

    def check(out: ChatReply) -> None:
        problems: list[str] = []
        for edit in out.edits:
            if edit.field not in keys:
                problems.append(f"'{edit.field}' is not a field you may change")
                continue
            problems += [
                f"{edit.field}: {p}"
                for p in proposal_problems(edit.field, edit.text, edit.evidence, inputs.ctx)
            ]
        if problems:
            raise ValueError("; ".join(problems))

    return run_structured("cv_chat", build_chat_prompt(inputs), ChatReply, check=check)


def edits_json(edits: Sequence[ProposedEdit]) -> list[dict[str, object]]:
    return [json.loads(e.model_dump_json()) | {"status": "proposed"} for e in edits]
