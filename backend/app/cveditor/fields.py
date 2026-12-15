"""The CV as editable fields, in plain text, and the way back into the LaTeX file.

The user edits plain text: `**term**` marks a highlight, and `%`, `&` or `_` are typed as
they are. Code escapes the text and writes it through `TexDocument`'s edit methods, so
only the fields the LaTeX rules allow can change. Fields that did not change are not
rewritten at all, so their LaTeX stays byte for byte as it was.

Field keys name one field each: `role`, `project.0.name`, `project.0.tech`,
`project.0.bullet.1`, `experience.2.tech`, `experience.2.bullet.0`, `skill.3`.
"""

import re
from collections.abc import Iterator

from pydantic import BaseModel, Field

from app.agent.tailor import FIXED_SKILL_LABELS, to_latex
from app.profile import get_profile
from app.tools.latex.rules import project_kind
from app.tools.latex.texdoc import TexDocument, TexEditError
from app.tools.latex.text import latex_to_plain

_HIGHLIGHT_CMD = r"\highlight{"
_MARKER = re.compile(r"\*\*(.+?)\*\*")


def locked_projects() -> frozenset[str]:
    """Names of the projects that always stay on the CV (from the profile)."""
    return frozenset(get_profile().locked_names)


class ProjectFields(BaseModel):
    kind: str = ""  # JD-specific, placeholder or a locked project's name (set by the server)
    name: str
    tech: str
    bullets: list[str]
    removed: bool = False  # only slot 1 (JD-specific or placeholder) may be removed


class ExperienceFields(BaseModel):
    role: str = ""  # role, org, dates and location are shown but never change
    org: str = ""
    dates: str = ""
    location: str = ""
    tech: str
    bullets: list[str]


class SkillFields(BaseModel):
    label: str
    items: str  # comma separated, as printed
    locked: bool = False  # spoken languages are personal details


class CvContent(BaseModel):
    role: str
    projects: list[ProjectFields]
    experiences: list[ExperienceFields]
    skills: list[SkillFields] = Field(default_factory=list)


# ---------- LaTeX -> editable text ----------


def _group_end(text: str, start: int) -> int:
    """Index of the `}` closing the group whose `{` is at text[start - 1]."""
    depth = 1
    i = start
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise TexEditError("Unbalanced braces in a highlight.")


def _segment(latex: str) -> str:
    """Plain text of a LaTeX piece, keeping a space at either edge where it had one."""
    text = latex_to_plain(latex)
    if not text:
        return " " if latex[:1].isspace() or latex[-1:].isspace() else ""
    lead = " " if latex[:1].isspace() else ""
    trail = " " if latex[-1:].isspace() else ""
    return f"{lead}{text}{trail}"


def to_editable(latex: str) -> str:
    """`\\highlight{RAG} at 93\\%` -> `**RAG** at 93%`.

    Each piece is converted once: converting the joined result again would read a
    plain `%` as a LaTeX comment and cut the rest of the line off."""
    out: list[str] = []
    i = 0
    while True:
        j = latex.find(_HIGHLIGHT_CMD, i)
        if j == -1:
            out.append(_segment(latex[i:]))
            break
        end = _group_end(latex, j + len(_HIGHLIGHT_CMD))
        out.append(_segment(latex[i:j]))
        inner = latex_to_plain(latex[j + len(_HIGHLIGHT_CMD) : end])
        out.append(f"**{inner}**" if inner else "")
        i = end + 1
    return " ".join("".join(out).split())


def plain(text: str) -> str:
    """The text as it reads in the PDF (highlight markers removed)."""
    return " ".join(_MARKER.sub(r"\1", text).split())


def highlight_count(text: str) -> int:
    return len(_MARKER.findall(text))


def _project_name(raw: str) -> str:
    return to_editable(raw).rstrip(",").strip()


def read_content(doc: TexDocument) -> CvContent:
    """Every editable field of a CV, plus the locked ones for display."""
    return CvContent(
        role=to_editable(doc.role),
        projects=[
            ProjectFields(
                kind=project_kind(p),
                name=_project_name(p.arg(0)),
                tech=to_editable(p.arg(1)),
                bullets=[to_editable(b.text) for b in p.bullets.items] if p.bullets else [],
            )
            for p in doc.projects
        ],
        experiences=[
            ExperienceFields(
                role=latex_to_plain(e.arg(0)).rstrip(",").strip(),
                org=latex_to_plain(e.arg(1)),
                dates=latex_to_plain(e.arg(2)),
                location=latex_to_plain(e.arg(3)),
                tech=to_editable(e.arg(4)),
                bullets=[to_editable(b.text) for b in e.bullets.items] if e.bullets else [],
            )
            for e in doc.experiences
        ],
        skills=[
            SkillFields(
                label=latex_to_plain(s.arg(0)),
                items=to_editable(s.arg(1)),
                locked=latex_to_plain(s.arg(0)) in FIXED_SKILL_LABELS,
            )
            for s in doc.skills
        ],
    )


# ---------- editable text -> LaTeX ----------


def _same(a: str, b: str) -> bool:
    return " ".join(a.split()) == " ".join(b.split())


def _clean_bullets(bullets: list[str]) -> list[str]:
    return [" ".join(b.split()) for b in bullets if b.strip()]


def _items(text: str) -> list[str]:
    return [i.strip() for i in text.split(",") if i.strip()]


def _bullets_latex(bullets: list[str]) -> list[str]:
    return [to_latex(b) for b in _clean_bullets(bullets)]


def apply_content(doc: TexDocument, content: CvContent) -> TexDocument:
    """Write the changed fields into `doc`. Raises TexEditError for anything not allowed."""
    current = read_content(doc)
    if len(content.experiences) != len(current.experiences):
        raise TexEditError(f"The CV has {len(current.experiences)} experience entries.")
    if len(content.projects) != len(current.projects):
        raise TexEditError(f"The CV has {len(current.projects)} projects.")
    if len(content.skills) != len(current.skills):
        raise TexEditError(f"The CV has {len(current.skills)} skill categories.")

    out = doc
    if not _same(content.role, current.role):
        out = out.with_role(to_latex(content.role))

    for i, (new, old) in enumerate(zip(content.experiences, current.experiences, strict=True)):
        tech = (
            None if _same(new.tech, old.tech) else ", ".join(to_latex(t) for t in _items(new.tech))
        )
        bullets = (
            None if _clean_bullets(new.bullets) == _clean_bullets(old.bullets) else new.bullets
        )
        if tech is not None or bullets is not None:
            out = out.with_experience(
                i, tech=tech, bullets=_bullets_latex(bullets) if bullets is not None else None
            )

    for i, (new_s, old_s) in enumerate(zip(content.skills, current.skills, strict=True)):
        if new_s.label != old_s.label:
            raise TexEditError(f"Skill categories stay as they are ('{old_s.label}').")
        if _same(new_s.items, old_s.items):
            continue
        if old_s.locked:
            raise TexEditError(f"'{old_s.label}' is a personal detail and stays as it is.")
        out = out.with_skill_items(doc.skills[i].arg(0), [to_latex(x) for x in _items(new_s.items)])

    removed: list[int] = []
    locked_names = locked_projects()
    for i, (new_p, old_p) in enumerate(zip(content.projects, current.projects, strict=True)):
        locked = old_p.kind in locked_names
        if new_p.removed:
            if locked:
                raise TexEditError(f"{old_p.kind} is always on the CV; it cannot be removed.")
            removed.append(i)
            continue
        if locked and not _same(new_p.name, old_p.name):
            raise TexEditError(f"The {old_p.kind} project keeps its name.")
        name = None
        if not _same(new_p.name, old_p.name):
            comma = "," if doc.projects[i].arg(0).rstrip().endswith(",") else ""
            name = to_latex(new_p.name.rstrip(",").strip()) + comma
        tech = None
        if not _same(new_p.tech, old_p.tech):
            tech = ", ".join(to_latex(t) for t in _items(new_p.tech))
        same_bullets = _clean_bullets(new_p.bullets) == _clean_bullets(old_p.bullets)
        bullets = None if same_bullets else _bullets_latex(new_p.bullets)
        if name is not None or tech is not None or bullets is not None:
            out = out.with_project(i, name=name, tech=tech, bullets=bullets)
    for i in sorted(removed, reverse=True):  # removing shifts the later indices
        out = out.without_project(i)
    return out


# ---------- field keys ----------


def field_texts(content: CvContent) -> Iterator[tuple[str, str]]:
    """(key, text) for every editable field, in CV order. Removed projects are skipped."""
    yield "role", content.role
    locked_names = locked_projects()
    for i, p in enumerate(content.projects):
        if p.removed:
            continue
        if p.kind not in locked_names:
            yield f"project.{i}.name", p.name
        yield f"project.{i}.tech", p.tech
        for j, b in enumerate(p.bullets):
            yield f"project.{i}.bullet.{j}", b
    for i, e in enumerate(content.experiences):
        yield f"experience.{i}.tech", e.tech
        for j, b in enumerate(e.bullets):
            yield f"experience.{i}.bullet.{j}", b
    for i, s in enumerate(content.skills):
        if not s.locked:
            yield f"skill.{i}", s.items


def field_label(content: CvContent, key: str) -> str:
    """A readable name for a field: "MediBot, bullet 2"."""
    parts = key.split(".")
    if parts[0] == "role":
        return "Role line"
    index = int(parts[1])
    if parts[0] == "skill":
        return f"Skills: {content.skills[index].label}"
    if parts[0] == "project":
        owner = content.projects[index].name.split(":")[0].split(" ")[0] or f"Project {index + 1}"
        if content.projects[index].kind == "JD-specific":
            owner = f"Slot 1 ({content.projects[index].name[:40]})"
    else:
        exp = content.experiences[index]
        owner = f"{exp.role}, {exp.org}"
    if parts[2] == "bullet":
        return f"{owner}, bullet {int(parts[3]) + 1}"
    return f"{owner}, {'name' if parts[2] == 'name' else 'tech line'}"


def get_field(content: CvContent, key: str) -> str:
    for k, text in field_texts(content):
        if k == key:
            return text
    raise KeyError(key)


def set_field(content: CvContent, key: str, text: str) -> CvContent:
    """A copy of `content` with one field replaced. KeyError for locked or unknown keys."""
    get_field(content, key)  # editable and present
    out = content.model_copy(deep=True)
    parts = key.split(".")
    if parts[0] == "role":
        out.role = text
        return out
    index = int(parts[1])
    if parts[0] == "skill":
        out.skills[index].items = text
        return out
    owner: ProjectFields | ExperienceFields = (
        out.projects[index] if parts[0] == "project" else out.experiences[index]
    )
    if parts[2] == "bullet":
        owner.bullets[int(parts[3])] = text
    elif parts[2] == "tech":
        owner.tech = text
    elif isinstance(owner, ProjectFields):
        owner.name = text
    return out
