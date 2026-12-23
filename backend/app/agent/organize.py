""" "Organize with Claude" on the Knowledge page: tidy what the user wrote into facts.

The user pastes a point or a whole paragraph about an experience, project or note.
Claude splits it into short, one-fact points and lists the tools it names. It may
reword, never add: code checks that every number in the result was in the user's text
(one retry, then the step fails), and drops tools the text does not name. Nothing is
saved here; the page shows the result for the user to accept or edit.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.agent.factcheck import numbers_in
from app.llm.claude import ProcessRunner, run_structured
from app.llm.prompts import load_prompt
from app.models import Language

MAX_TEXT = 8000
Kind = Literal["experience", "project", "note"]
Point = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]


class Organized(BaseModel):
    model_config = ConfigDict(extra="ignore")

    points: list[Point] = Field(min_length=1, max_length=40)
    tools: list[Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]] = []


@dataclass(frozen=True)
class OrganizeInputs:
    text: str
    kind: Kind
    title: str = ""  # role and organisation, project name or note title


def new_numbers(source: str, points: list[str]) -> list[str]:
    """Numbers in the points that the user's text does not contain."""
    known = numbers_in(source, Language.EN)
    return sorted(numbers_in(" ".join(points), Language.EN) - known)


def named_in(source: str, tool: str) -> bool:
    key = " ".join(tool.casefold().split())
    if len(key) < 2:
        return False
    text = " ".join(source.casefold().split())
    return re.search(rf"(?<![\w]){re.escape(key)}(?![\w])", text) is not None


def build_prompt(inputs: OrganizeInputs) -> str:
    what = {"experience": "a job or internship", "project": "a project", "note": "a note"}
    return load_prompt(
        "organize_facts",
        what=what[inputs.kind],
        title=inputs.title.strip() or "(no title)",
        text=inputs.text.strip(),
    )


def organize_text(inputs: OrganizeInputs, runner: ProcessRunner | None = None) -> Organized:
    def check(out: Organized) -> None:
        added = new_numbers(inputs.text, out.points)
        if added:
            raise ValueError(
                f"These numbers are not in the text: {', '.join(added)}. Use only numbers "
                "that the text contains, written the same way."
            )

    out = run_structured(
        "organize_facts", build_prompt(inputs), Organized, runner=runner, check=check
    )
    seen: set[str] = set()
    tools = []
    for tool in out.tools:
        if tool and named_in(inputs.text, tool) and tool.casefold() not in seen:
            seen.add(tool.casefold())
            tools.append(tool)
    return out.model_copy(update={"tools": tools})


OrganizeFn = Callable[[OrganizeInputs], Organized]
