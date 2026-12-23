"""The tailoring loop: write, check, compile, and retry with the problems.

Each attempt is applied to a fresh copy of the master, then checked:
1. structure (only allowed content changed, format file and photo untouched),
2. Resume and Writing rules (unique verbs, numbers, word limits, no dashes ...),
3. fact check (numbers, tools, role line, references),
4. compile, exactly one page.
Problems go back to Claude for at most MAX_RETRIES more attempts. If problems remain,
the attempt with the fewest is kept and its problems are reported for review.
"""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from app.agent.tailor import (
    FactReport,
    TailoredCV,
    TailorInputs,
    apply_tailoring,
    build_fact_source,
    fact_check,
)
from app.models import Language
from app.profile import get_profile
from app.tools.latex.compile import (
    SUPPORT_FILES,
    CompileResult,
    prepare_job_cv,
)
from app.tools.latex.diff import diff_cv
from app.tools.latex.rules import Severity, check_resume
from app.tools.latex.structure import check_structure, check_support_files
from app.tools.latex.texdoc import TexDocument, TexEditError

MAX_RETRIES = 2

TailorFn = Callable[[TailorInputs], TailoredCV]
CompileFn = Callable[[Path], CompileResult]


def content_file_for(language: Language) -> str:
    """The master content file for a language (German falls back to the English CV)."""
    profile = get_profile()
    if language == Language.DE and profile.cv_file_de:
        return profile.cv_file_de
    return profile.cv_file


def slug(text: str, max_len: int = 40) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")[:max_len].strip("-")


def job_folder_name(job_id: int, company: str | None, role: str | None) -> str:
    parts = [str(job_id), slug(company or "company") or "company", slug(role or "role") or "role"]
    return "_".join(parts)


@dataclass
class Attempt:
    number: int
    problems: list[str]
    warnings: list[str]
    pages: int | None


@dataclass
class TailorResult:
    cv: TailoredCV
    doc: TexDocument
    tex_path: Path
    compile: CompileResult
    facts: FactReport
    problems: list[str]
    warnings: list[str]
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.problems

    def report(self, master: TexDocument, language: Language) -> dict[str, Any]:
        """JSON-ready summary saved on the job (`jobs.tailor_report`)."""
        return {
            "language": language.value,
            "tex_path": str(self.tex_path),
            "pdf_path": str(self.compile.pdf_path) if self.compile.pdf_path else None,
            "pages": self.compile.pages,
            "passed": self.passed,
            "problems": self.problems,
            "warnings": self.warnings,
            "attempts": [
                {"number": a.number, "problems": a.problems, "pages": a.pages}
                for a in self.attempts
            ],
            "cvrole": self.cv.cvrole,
            "fact_check": [
                {
                    "location": c.location,
                    "text": c.text,
                    "evidence": c.evidence,
                    "ok": c.ok,
                    "problems": c.problems,
                }
                for c in self.facts.bullets
            ],
            "diff": [
                {
                    "location": d.location,
                    "words_added": d.words_added,
                    "words_removed": d.words_removed,
                    "chunks": [{"op": c.op.value, "text": c.text} for c in d.chunks],
                }
                for d in diff_cv(master, self.doc)
            ],
        }


def _check_attempt(
    master: TexDocument,
    doc: TexDocument,
    facts: FactReport,
) -> tuple[list[str], list[str]]:
    problems = [f"structure: {p}" for p in check_structure(master, doc)]
    warnings: list[str] = []
    for v in check_resume(doc):
        line = f"{v.location}: {v.message}"
        (warnings if v.severity == Severity.WARNING else problems).append(line)
    problems += facts.problems
    return problems, warnings


def _compile_problems(result: CompileResult) -> list[str]:
    if not result.ok:
        return ["compile failed: " + "; ".join(result.errors[:3] or ["unknown error"])]
    if result.pages != 1:
        return [
            f"the CV is {result.pages} pages; it must be exactly 1. Shorten bullets and "
            "skill lists, staying inside the word limits"
        ]
    return []


def run_tailoring(
    inputs: TailorInputs,
    *,
    master_dir: Path,
    job_dir: Path,
    tailor: TailorFn,
    compile_fn: CompileFn,
) -> TailorResult:
    """Tailor, check and compile, with up to MAX_RETRIES retries. Never edits the master."""
    content_file = content_file_for(inputs.language)
    tex_path = prepare_job_cv(master_dir, job_dir, content_file)
    master = inputs.master
    source = build_fact_source(inputs.catalog(), inputs.context, master, inputs.gap)

    best: TailorResult | None = None
    attempts: list[Attempt] = []
    last_doc: TexDocument | None = None
    current = inputs
    for number in range(1, MAX_RETRIES + 2):
        cv = tailor(current)
        try:
            doc = apply_tailoring(master, cv)
            last_doc = doc
        except TexEditError as exc:  # tailor() checks this, but never trust one layer
            problems = [f"could not apply: {exc}"]
            attempts.append(Attempt(number, problems, [], None))
            current = replace(inputs, feedback=tuple(problems), previous=cv)
            continue

        facts = fact_check(cv, source, inputs.language, inputs.projects())
        problems, warnings = _check_attempt(master, doc, facts)
        doc.save(tex_path, protected_dir=master_dir)
        problems += check_support_files(master_dir, job_dir, SUPPORT_FILES)
        compiled = compile_fn(tex_path)
        problems += _compile_problems(compiled)

        attempts.append(Attempt(number, problems, warnings, compiled.pages))
        result = TailorResult(cv, doc, tex_path, compiled, facts, problems, warnings)
        if best is None or len(problems) < len(best.problems):
            best = result
        if not problems:
            break
        current = replace(inputs, feedback=tuple(problems), previous=cv)

    if best is None:
        reason = "; ".join(attempts[-1].problems)
        raise TexEditError(f"No tailoring attempt could be applied: {reason}")
    if best.doc is not last_doc:  # a later attempt was worse: put the best one back on disk
        best.doc.save(tex_path, protected_dir=master_dir)
        best.compile = compile_fn(tex_path)
    best.attempts = attempts
    return best
