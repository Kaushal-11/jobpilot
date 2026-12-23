"""Word-level diff between the master CV and a tailored CV, field by field.

Output is structured (not HTML) so the UI can render it however it likes.
"""

import difflib
from dataclasses import dataclass, field
from enum import StrEnum

from app.tools.latex.rules import PLACEHOLDER, project_kind
from app.tools.latex.texdoc import Entry, TexDocument
from app.tools.latex.text import latex_to_plain


class Op(StrEnum):
    EQUAL = "equal"
    INSERT = "insert"
    DELETE = "delete"


@dataclass(frozen=True)
class Chunk:
    op: Op
    text: str


@dataclass
class FieldDiff:
    location: str
    chunks: list[Chunk] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return any(c.op is not Op.EQUAL for c in self.chunks)

    @property
    def words_added(self) -> int:
        return sum(len(c.text.split()) for c in self.chunks if c.op is Op.INSERT)

    @property
    def words_removed(self) -> int:
        return sum(len(c.text.split()) for c in self.chunks if c.op is Op.DELETE)


def word_diff(old: str, new: str) -> list[Chunk]:
    """Diff two plain texts word by word, merging runs of the same operation."""
    a, b = old.split(), new.split()
    chunks: list[Chunk] = []

    def add(op: Op, words: list[str]) -> None:
        if not words:
            return
        if chunks and chunks[-1].op is op:
            chunks[-1] = Chunk(op, f"{chunks[-1].text} {' '.join(words)}")
        else:
            chunks.append(Chunk(op, " ".join(words)))

    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            add(Op.EQUAL, a[i1:i2])
        else:
            add(Op.DELETE, a[i1:i2])
            add(Op.INSERT, b[j1:j2])
    return chunks


def _bullet_texts(entry: Entry | None) -> list[str]:
    if entry is None or entry.bullets is None:
        return []
    return [b.plain for b in entry.bullets.items]


def _entry_fields(
    prefix: str, old: Entry | None, new: Entry | None, args: dict[str, int]
) -> list[FieldDiff]:
    fields: list[FieldDiff] = []
    for label, index in args.items():
        before = latex_to_plain(old.arg(index)) if old else ""
        after = latex_to_plain(new.arg(index)) if new else ""
        fields.append(FieldDiff(f"{prefix} / {label}", word_diff(before, after)))
    old_bullets, new_bullets = _bullet_texts(old), _bullet_texts(new)
    for n in range(max(len(old_bullets), len(new_bullets))):
        before = old_bullets[n] if n < len(old_bullets) else ""
        after = new_bullets[n] if n < len(new_bullets) else ""
        fields.append(FieldDiff(f"{prefix} / bullet {n + 1}", word_diff(before, after)))
    return fields


def _match_projects(
    master: TexDocument, tailored: TexDocument
) -> list[tuple[Entry | None, Entry | None]]:
    """Pair a project with the master's project of the same name; the rest by position.

    The placeholder is never paired by name, so it lines up with whatever replaced it.
    """

    def name(entry: Entry) -> str:
        return " ".join(latex_to_plain(entry.arg(0)).rstrip(",").casefold().split())

    pairs: list[tuple[Entry | None, Entry | None]] = []
    old_by_name = {name(p): p for p in master.projects if project_kind(p) != PLACEHOLDER}
    new_names = {name(p) for p in tailored.projects}
    used: set[int] = set()
    matched = {id(p) for p in old_by_name.values() if name(p) in new_names}
    unmatched_old = [p for p in master.projects if id(p) not in matched]
    for new in tailored.projects:
        old = old_by_name.get(name(new))
        if old is None:
            old = next((p for p in unmatched_old if id(p) not in used), None)
        if old is not None:
            used.add(id(old))
        pairs.append((old, new))
    pairs.extend((p, None) for p in master.projects if id(p) not in used)
    return pairs


def diff_cv(
    master: TexDocument, tailored: TexDocument, *, only_changed: bool = True
) -> list[FieldDiff]:
    """Diff every editable field: role, projects, experience tech and bullets, skills."""
    fields = [
        FieldDiff("Role", word_diff(latex_to_plain(master.role), latex_to_plain(tailored.role)))
    ]

    for old, new in _match_projects(master, tailored):
        title = (new or old).title if (new or old) else "project"  # type: ignore[union-attr]
        state = " (removed)" if new is None else " (new)" if old is None else ""
        fields += _entry_fields(f"Project '{title}'{state}", old, new, {"name": 0, "tech": 1})

    for old, new in zip(master.experiences, tailored.experiences, strict=False):
        prefix = f"Experience '{old.title}, {latex_to_plain(old.arg(1))}'"
        fields += _entry_fields(prefix, old, new, {"tech": 4})

    for old, new in zip(master.skills, tailored.skills, strict=False):
        fields.append(
            FieldDiff(
                f"Skills / {latex_to_plain(old.arg(0))}",
                word_diff(latex_to_plain(old.arg(1)), latex_to_plain(new.arg(1))),
            )
        )
    return [f for f in fields if f.changed] if only_changed else fields
