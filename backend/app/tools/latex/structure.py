"""Guard that a tailored CV changed only content, never formatting.

Approach: build a "skeleton" of each file, which is the full source with every
editable span replaced by a placeholder and project entries cut out. The skeletons
must be identical byte for byte, so any change to layout commands, protected
arguments, comments, spacing or section order is caught. Projects are checked
separately because a project slot may be removed, never added or moved.
"""

import difflib
import filecmp
from pathlib import Path

from app.tools.latex.texdoc import Entry, Span, TexDocument, line_start

_HOLE = "\x00"


def _project_block(doc: TexDocument, entry: Entry) -> Span:
    """The project's lines plus the blank lines after it (what without_project removes)."""
    start = line_start(doc.source, entry.span.start)
    end = entry.end
    while end < len(doc.source) and doc.source[end] in " \t\r\n":
        end += 1
    return Span(start, line_start(doc.source, end))


def skeleton(doc: TexDocument) -> str:
    cuts: list[tuple[Span, str]] = []
    for entry in doc.entries:
        if entry.macro == "project":
            cuts.append((_project_block(doc, entry), ""))
        elif entry.macro == "newcommand" and entry.arg(0).strip() == r"\cvrole":
            cuts.append((entry.args[1].span, _HOLE))
        elif entry.macro == "experience":
            cuts.append((entry.args[4].span, _HOLE))
            if entry.bullets is not None:
                cuts.append((entry.bullets.inner, _HOLE))
        elif entry.macro == "skill":
            cuts.append((entry.args[1].span, _HOLE))
    out = doc.source
    for span, text in sorted(cuts, key=lambda c: c[0].start, reverse=True):
        out = out[: span.start] + text + out[span.end :]
    return out


def _first_difference(a: str, b: str) -> str:
    diff = difflib.unified_diff(
        a.splitlines(), b.splitlines(), "master", "tailored", n=0, lineterm=""
    )
    lines = [line for line in diff if line[:1] in "+-" and line[:3] not in ("---", "+++")]
    shown = "\n".join(lines[:6]).replace(_HOLE, "<editable>")
    return shown or "(whitespace or line endings differ)"


def _section_of_each_project(doc: TexDocument) -> list[str]:
    sections: list[str] = []
    current = ""
    for entry in doc.entries:
        if entry.macro == "cvsection":
            current = entry.arg(1).strip()
        elif entry.macro == "project":
            sections.append(current)
    return sections


def check_structure(master: TexDocument, tailored: TexDocument) -> list[str]:
    """Return a list of problems. An empty list means only allowed content changed."""
    problems: list[str] = []

    master_skeleton = skeleton(master)
    tailored_skeleton = skeleton(tailored)
    if master_skeleton != tailored_skeleton:
        problems.append(
            "Protected text or formatting changed:\n"
            + _first_difference(master_skeleton, tailored_skeleton)
        )

    if len(tailored.projects) > len(master.projects):
        problems.append(
            f"The tailored CV has {len(tailored.projects)} projects; the master has "
            f"{len(master.projects)}. Project slots can be removed, not added."
        )
    master_sections = set(_section_of_each_project(master))
    for entry, section in zip(tailored.projects, _section_of_each_project(tailored), strict=True):
        if section not in master_sections:
            problems.append(f"Project '{entry.title}' was moved out of the projects section.")
        if entry.bullets is None:
            problems.append(f"Project '{entry.title}' has no bullets.")

    for entry in tailored.experiences:
        if entry.bullets is None:
            problems.append(f"Experience '{entry.title}' has no bullets.")
    return problems


def check_support_files(master_dir: Path, job_dir: Path, names: tuple[str, ...]) -> list[str]:
    """The format file and photo in the job folder must be exact copies of the master."""
    problems = []
    for name in names:
        copy = job_dir / name
        if not copy.exists():
            problems.append(f"{name} is missing from {job_dir}.")
        elif not filecmp.cmp(master_dir / name, copy, shallow=False):
            problems.append(f"{name} differs from the master copy. It must never be edited.")
    return problems
