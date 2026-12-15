"""Parser and writer for the CV content file (`cv_file` in cv/profile.yaml).

The file is a sequence of known macros (`\\project{..}{..}`, `\\experience{..}x5`, ...)
followed, for projects and experience, by a `bullets` environment. The parser records
the exact character span of every argument and bullet. Edits replace only those spans,
so all other bytes (layout commands, comments, spacing, section order) stay identical.

Only the edits allowed by CLAUDE.md's LaTeX rules exist as methods. Every edit returns
a new `TexDocument`; documents are never changed in place.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from app.tools.latex.text import (
    FragmentError,
    _read_command,
    _skip_comment,
    latex_to_plain,
    validate_fragment,
)

# Macro name -> number of brace arguments, as defined in cv-format.tex.
ARG_COUNTS: dict[str, int] = {
    "newcommand": 2,
    "cvsection": 2,
    "education": 4,
    "project": 2,
    "experience": 5,
    "skill": 2,
    "certification": 3,
    "publication": 5,
    "hackathon": 4,
}
BULLET_OWNERS: frozenset[str] = frozenset({"project", "experience"})

_BEGIN_BULLETS = r"\begin{bullets}"
_END_BULLETS_ARG = "{bullets}"


class TexParseError(ValueError):
    """The content file does not have the structure the tools expect."""


class TexEditError(ValueError):
    """An edit is not allowed by the LaTeX rules, or its text is unsafe."""


@dataclass(frozen=True)
class Span:
    start: int
    end: int


@dataclass(frozen=True)
class Arg:
    span: Span
    text: str


@dataclass(frozen=True)
class Bullet:
    span: Span
    text: str

    @property
    def plain(self) -> str:
        return latex_to_plain(self.text)


@dataclass(frozen=True)
class BulletList:
    span: Span  # from `\begin{bullets}` to the end of `\end{bullets}`
    inner: Span  # between `\begin{bullets}` and `\end{bullets}`
    items: tuple[Bullet, ...]


@dataclass(frozen=True)
class Entry:
    macro: str
    span: Span  # from the backslash to the closing brace of the last argument
    args: tuple[Arg, ...]
    bullets: BulletList | None

    @property
    def end(self) -> int:
        """End of the entry including its bullets."""
        return self.bullets.span.end if self.bullets else self.span.end

    def arg(self, index: int) -> str:
        return self.args[index].text

    @property
    def title(self) -> str:
        """Short readable label, used in error messages and diffs."""
        return latex_to_plain(self.args[0].text).rstrip(",").strip()


def _line_of(source: str, pos: int) -> int:
    return source.count("\n", 0, pos) + 1


class _Parser:
    def __init__(self, source: str) -> None:
        self.src = source
        self.n = len(source)

    def error(self, pos: int, message: str) -> TexParseError:
        return TexParseError(f"Line {_line_of(self.src, pos)}: {message}")

    def skip_space_and_comments(self, i: int) -> int:
        while i < self.n:
            if self.src[i] in " \t\r\n":
                i += 1
            elif self.src[i] == "%":
                i = _skip_comment(self.src, i)
            else:
                break
        return i

    def read_group(self, i: int) -> tuple[Span, int]:
        """Read `{...}` starting at i. Return the inner span and the index after `}`."""
        depth = 1
        j = i + 1
        while j < self.n:
            ch = self.src[j]
            if ch == "\\":
                j += 2 if j + 1 < self.n and not self.src[j + 1].isalpha() else 1
                continue
            if ch == "%":
                j = _skip_comment(self.src, j)
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return Span(i + 1, j), j + 1
            j += 1
        raise self.error(i, "unclosed '{'.")

    def read_bullets(self, i: int) -> tuple[BulletList, int]:
        inner_start = i + len(_BEGIN_BULLETS)
        item_marks: list[tuple[int, int]] = []  # (position of \item, index after it)
        j = inner_start
        while j < self.n:
            ch = self.src[j]
            if ch == "%":
                j = _skip_comment(self.src, j)
                continue
            if ch == "\\":
                name, k = _read_command(self.src, j)
                if name == "item":
                    item_marks.append((j, k))
                elif name == "end" and self.src.startswith(_END_BULLETS_ARG, k):
                    end_pos = j
                    close = k + len(_END_BULLETS_ARG)
                    break
                elif name == "begin":
                    raise self.error(j, "nested environments inside bullets are not supported.")
                j = k
                continue
            j += 1
        else:
            raise self.error(i, "\\begin{bullets} without \\end{bullets}.")

        if not item_marks:
            raise self.error(i, "bullets environment has no \\item.")
        before_first = self.src[inner_start : item_marks[0][0]]
        if latex_to_plain(before_first):
            raise self.error(inner_start, "text before the first \\item.")

        items: list[Bullet] = []
        stops = [mark[0] for mark in item_marks[1:]] + [end_pos]
        for (_, after), stop in zip(item_marks, stops, strict=True):
            start = after
            while start < stop and self.src[start] in " \t\r\n":
                start += 1
            end = stop
            while end > start and self.src[end - 1] in " \t\r\n":
                end -= 1
            items.append(Bullet(Span(start, end), self.src[start:end]))
        return BulletList(Span(i, close), Span(inner_start, end_pos), tuple(items)), close

    def parse(self) -> list[Entry]:
        entries: list[Entry] = []
        i = 0
        while i < self.n:
            ch = self.src[i]
            if ch == "%":
                i = _skip_comment(self.src, i)
                continue
            if ch != "\\":
                i += 1
                continue
            name, j = _read_command(self.src, i)
            if name == "begin" and self.src.startswith(_END_BULLETS_ARG, j):
                raise self.error(i, "bullets environment without a \\project or \\experience.")
            if name not in ARG_COUNTS:
                i = j
                continue
            args: list[Arg] = []
            k = j
            for _ in range(ARG_COUNTS[name]):
                k = self.skip_space_and_comments(k)
                if k >= self.n or self.src[k] != "{":
                    raise self.error(i, f"\\{name} needs {ARG_COUNTS[name]} arguments.")
                span, k = self.read_group(k)
                args.append(Arg(span, self.src[span.start : span.end]))
            macro_span = Span(i, k)
            bullets: BulletList | None = None
            if name in BULLET_OWNERS:
                m = self.skip_space_and_comments(k)
                if self.src.startswith(_BEGIN_BULLETS, m):
                    bullets, k = self.read_bullets(m)
            entries.append(Entry(name, macro_span, tuple(args), bullets))
            i = k
        return entries


def parse_entries(source: str) -> list[Entry]:
    return _Parser(source).parse()


def _splice(source: str, replacements: Sequence[tuple[Span, str]]) -> str:
    ordered = sorted(replacements, key=lambda r: r[0].start)
    for (a, _), (b, _) in pairwise(ordered):
        if a.end > b.start:
            raise TexEditError("Internal error: overlapping edits.")
    out = source
    for span, text in reversed(ordered):
        out = out[: span.start] + text + out[span.end :]
    return out


def line_start(source: str, pos: int) -> int:
    return source.rfind("\n", 0, pos) + 1


def _check(text: str, what: str, *, allow_empty: bool = False) -> None:
    try:
        validate_fragment(text, what=what, allow_empty=allow_empty)
    except FragmentError as exc:
        raise TexEditError(str(exc)) from exc


class TexDocument:
    """A parsed CV content file. Edits return new documents."""

    def __init__(self, source: str) -> None:
        self.source = source
        self.entries: tuple[Entry, ...] = tuple(parse_entries(source))
        self._newline = "\r\n" if "\r\n" in source else "\n"

    # ---------- reading ----------

    @classmethod
    def from_file(cls, path: Path) -> TexDocument:
        with path.open(encoding="utf-8", newline="") as fh:
            return cls(fh.read())

    def of(self, macro: str) -> list[Entry]:
        return [e for e in self.entries if e.macro == macro]

    @property
    def projects(self) -> list[Entry]:
        return self.of("project")

    @property
    def experiences(self) -> list[Entry]:
        return self.of("experience")

    @property
    def skills(self) -> list[Entry]:
        return self.of("skill")

    def newcommand(self, name: str) -> Entry:
        for entry in self.of("newcommand"):
            if entry.arg(0).strip() == f"\\{name}":
                return entry
        raise KeyError(f"\\newcommand{{\\{name}}} not found.")

    @property
    def role(self) -> str:
        return self.newcommand("cvrole").arg(1)

    def skill_items(self, label: str) -> list[str]:
        return [item.strip() for item in self._skill(label).arg(1).split(",") if item.strip()]

    def _skill(self, label: str) -> Entry:
        for entry in self.skills:
            if entry.arg(0) == label:
                return entry
        known = ", ".join(e.arg(0) for e in self.skills)
        raise TexEditError(f"No skill category '{label}'. Categories: {known}.")

    # ---------- writing ----------

    def save(self, path: Path, *, protected_dir: Path | None = None) -> None:
        """Write the document. Refuses to write inside `protected_dir` (the master CV)."""
        if protected_dir is not None and path.resolve().is_relative_to(protected_dir.resolve()):
            raise TexEditError(f"Refusing to write inside the protected folder {protected_dir}.")
        with path.open("w", encoding="utf-8", newline="") as fh:
            fh.write(self.source)

    def _with(self, replacements: Sequence[tuple[Span, str]]) -> TexDocument:
        return TexDocument(_splice(self.source, replacements))

    def _bullets_text(self, bullet_list: BulletList, bullets: Sequence[str], what: str) -> str:
        if not bullets:
            raise TexEditError(f"{what} needs at least one bullet.")
        for n, bullet in enumerate(bullets, start=1):
            _check(bullet.strip(), f"{what} bullet {n}")
        first_item = bullet_list.items[0].span.start
        item_line = line_start(self.source, first_item)
        indent = self.source[item_line:first_item].split("\\item")[0]
        end_line = line_start(self.source, bullet_list.inner.end)
        end_indent = self.source[end_line : bullet_list.inner.end]
        nl = self._newline
        body = "".join(f"{indent}\\item {b.strip()}{nl}" for b in bullets)
        return f"{nl}{body}{end_indent}"

    def _entry(self, entries: list[Entry], index: int, kind: str) -> Entry:
        if not 0 <= index < len(entries):
            raise TexEditError(f"There is no {kind} at index {index} (have {len(entries)}).")
        return entries[index]

    def with_role(self, role: str) -> TexDocument:
        """Set `\\cvrole`. An empty role hides it, as the format file allows."""
        _check(role, "role", allow_empty=True)
        return self._with([(self.newcommand("cvrole").args[1].span, role.strip())])

    def with_project(
        self,
        index: int,
        *,
        name: str | None = None,
        tech: str | None = None,
        bullets: Sequence[str] | None = None,
    ) -> TexDocument:
        project = self._entry(self.projects, index, "project")
        edits: list[tuple[Span, str]] = []
        if name is not None:
            _check(name, "project name")
            edits.append((project.args[0].span, name.strip()))
        if tech is not None:
            _check(tech, "project tech line")
            edits.append((project.args[1].span, tech.strip()))
        if bullets is not None:
            if project.bullets is None:
                raise TexEditError(f"Project '{project.title}' has no bullets environment.")
            text = self._bullets_text(project.bullets, bullets, f"project '{project.title}'")
            edits.append((project.bullets.inner, text))
        return self._with(edits)

    def without_project(self, index: int) -> TexDocument:
        """Remove a whole project entry (macro and bullets) and the blank line after it."""
        project = self._entry(self.projects, index, "project")
        start = line_start(self.source, project.span.start)
        end = project.end
        while end < len(self.source) and self.source[end] in " \t\r\n":
            end += 1
        end = line_start(self.source, end)
        return self._with([(Span(start, end), "")])

    def with_experience(
        self, index: int, *, tech: str | None = None, bullets: Sequence[str] | None = None
    ) -> TexDocument:
        """Change an experience's tech line and bullets. Role, org, dates, location are fixed."""
        exp = self._entry(self.experiences, index, "experience")
        edits: list[tuple[Span, str]] = []
        if tech is not None:
            _check(tech, "experience tech line")
            edits.append((exp.args[4].span, tech.strip()))
        if bullets is not None:
            if exp.bullets is None:
                raise TexEditError(f"Experience '{exp.title}' has no bullets environment.")
            edits.append((exp.bullets.inner, self._bullets_text(exp.bullets, bullets, exp.title)))
        return self._with(edits)

    def with_skill_items(self, label: str, items: Sequence[str]) -> TexDocument:
        """Replace the items of an existing skill category. Labels and order are fixed."""
        entry = self._skill(label)
        if not items:
            raise TexEditError(f"Skill category '{label}' needs at least one item.")
        for item in items:
            if "," in item:
                raise TexEditError(f"Skill item '{item}' must not contain a comma.")
            _check(item.strip(), f"skill item in '{label}'")
        return self._with([(entry.args[1].span, ", ".join(i.strip() for i in items))])
