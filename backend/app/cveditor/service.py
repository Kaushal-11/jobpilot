"""Opening a job's CV for editing, saving versions, compiling, and restoring.

The job's own copy of the content file (`tailor_report.tex_path`) is the live CV.
`cv/master/` and `cv/facts.yaml` are never written. Every save makes a new numbered
version in `cv_versions`, so nothing the user or the agent wrote is ever lost.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from app.agent import runner
from app.agent.cv_context import ContextLoader, fact_catalog, load_cv_context
from app.agent.gap import StoredGapReport
from app.agent.nodes import _compile_with_settings, known_answers
from app.agent.tailor import build_fact_source
from app.agent.tailor_run import CompileFn, content_file_for
from app.config import get_settings
from app.cveditor.assist import (
    AssistContext,
    ChatInputs,
    ChatReply,
    RewriteInputs,
    RewriteOptions,
    chat_reply,
    rewrite_field,
)
from app.cveditor.checks import CheckContext, CheckReport, check_draft, issues_text
from app.cveditor.fields import (
    CvContent,
    apply_content,
    field_label,
    field_texts,
    plain,
    read_content,
)
from app.models import CvSource, CvVersion, Job, Language
from app.models._common import utcnow
from app.services.status import record_event
from app.tools.latex.compile import CompileResult
from app.tools.latex.diff import diff_cv
from app.tools.latex.structure import check_structure
from app.tools.latex.texdoc import TexDocument, TexEditError

STEP = "cv_editor"


class NotEditableError(Exception):
    """The job has no tailored CV yet, or the agent is working on it right now."""


@dataclass
class CvEditorDeps:
    master_dir: Path = field(default_factory=lambda: get_settings().master_cv_dir)
    load_context: ContextLoader = load_cv_context
    compile: CompileFn = field(default_factory=lambda: _compile_with_settings)
    rewrite: Callable[[RewriteInputs], RewriteOptions] = rewrite_field
    chat: Callable[[ChatInputs], ChatReply] = chat_reply
    is_running: Callable[[int], bool] = runner.is_running


@dataclass(frozen=True)
class JobCv:
    job_id: int
    tex_path: Path
    master: TexDocument
    current: TexDocument
    language: Language


def open_cv(job: Job, deps: CvEditorDeps) -> JobCv:
    assert job.id is not None
    report = job.tailor_report or {}
    tex = report.get("tex_path")
    if not tex or not Path(tex).is_file() or not job.gap_report:
        raise NotEditableError("This job has no tailored CV yet. Run the agent up to tailoring.")
    if deps.is_running(job.id):
        raise NotEditableError("The agent is working on this job. Edit the CV when it pauses.")
    language = Language(report.get("language") or (job.language or Language.EN))
    master = TexDocument.from_file(deps.master_dir / content_file_for(language))
    return JobCv(job.id, Path(tex), master, TexDocument.from_file(Path(tex)), language)


# ---------- history ----------


def versions(session: Session, job_id: int) -> list[CvVersion]:
    return list(
        session.exec(
            select(CvVersion).where(CvVersion.job_id == job_id).order_by(col(CvVersion.number))
        ).all()
    )


def get_version(session: Session, job_id: int, number: int) -> CvVersion | None:
    return session.exec(
        select(CvVersion).where(CvVersion.job_id == job_id, CvVersion.number == number)
    ).first()


def ensure_history(session: Session, job: Job, cv: JobCv) -> CvVersion:
    """The latest version, adding one when the file changed outside the editor
    (the first time the editor opens, or after tailoring ran again)."""
    history = versions(session, cv.job_id)
    if history and history[-1].tex == cv.current.source:
        return history[-1]
    report = job.tailor_report or {}
    version = CvVersion(
        job_id=cv.job_id,
        number=(history[-1].number + 1) if history else 1,
        source=CvSource.AGENT,
        note="Tailored by the agent." if not history else "Changed outside the editor.",
        tex=cv.current.source,
        pages=report.get("pages"),
        passed=bool(report.get("passed")),
        problems=list(report.get("problems") or []),
    )
    session.add(version)
    session.commit()
    session.refresh(version)
    return version


# ---------- facts and checks ----------


def _gap(job: Job) -> StoredGapReport:
    return StoredGapReport.model_validate(job.gap_report)


def check_context(session: Session, job: Job, cv: JobCv, deps: CvEditorDeps) -> CheckContext:
    assert job.id is not None
    context = deps.load_context()
    catalog = fact_catalog(context.facts, known_answers(session, job.id))
    source = build_fact_source(catalog, context, cv.master, _gap(job))
    return CheckContext(master=cv.master, source=source, language=cv.language)


def assist_context(
    session: Session, job: Job, cv: JobCv, content: CvContent, deps: CvEditorDeps
) -> AssistContext:
    assert job.id is not None
    context = deps.load_context()
    catalog = tuple(fact_catalog(context.facts, known_answers(session, job.id)))
    source = build_fact_source(catalog, context, cv.master, _gap(job))
    extract = job.jd_extract or {}
    skills = [*extract.get("required_skills", []), *extract.get("preferred_skills", [])]
    return AssistContext(
        role=job.role or extract.get("role") or "the role",
        company=job.company or extract.get("company") or "the company",
        language=cv.language,
        jd_skills=tuple(str(s) for s in skills),
        facts=catalog,
        tools=source.tools,
        roles=source.roles,
        content=content,
    )


# ---------- saving ----------


def _compile_problems(result: CompileResult) -> list[str]:
    if not result.ok:
        return ["Compile failed: " + "; ".join(result.errors[:3] or ["unknown error"])]
    if result.pages != 1:
        return [f"The CV is {result.pages} pages; it must be exactly 1."]
    return []


def _fact_check_entries(
    content: CvContent, report: CheckReport, old: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """One entry per bullet for the CV tab. A bullet the agent wrote keeps its evidence."""
    evidence = {str(e.get("text", "")): list(e.get("evidence", [])) for e in old}
    out: list[dict[str, Any]] = []
    for key, text in field_texts(content):
        if ".bullet." not in key:
            continue
        readable = plain(text)
        problems = [i.message for i in report.fields[key].issues if i.rule == "fact"]
        out.append(
            {
                "location": field_label(content, key),
                "text": readable,
                "evidence": evidence.get(readable, ["edited by you for this job"]),
                "ok": not problems,
                "problems": problems,
            }
        )
    return out


def store(
    session: Session,
    job: Job,
    cv: JobCv,
    doc: TexDocument,
    *,
    source: CvSource,
    note: str | None,
    deps: CvEditorDeps,
) -> tuple[CvVersion, CheckReport, CompileResult]:
    """Write `doc` as the job's CV, compile it, save a version and update the CV report."""
    structure = check_structure(cv.master, doc)
    if structure:
        raise TexEditError("; ".join(structure))
    ensure_history(session, job, cv)
    content = read_content(doc)
    ctx = check_context(session, job, cv, deps)
    report = check_draft(doc, content, ctx)
    labels = [(k, field_label(content, k)) for k, _ in field_texts(content)]

    doc.save(cv.tex_path, protected_dir=deps.master_dir)
    compiled = deps.compile(cv.tex_path)
    problems = issues_text(report, labels) + _compile_problems(compiled)

    history = versions(session, cv.job_id)
    version = CvVersion(
        job_id=cv.job_id,
        number=history[-1].number + 1 if history else 1,
        source=source,
        note=(note or "").strip()[:300] or None,
        tex=doc.source,
        pages=compiled.pages,
        passed=not problems,
        problems=problems,
    )
    session.add(version)

    old = dict(job.tailor_report or {})
    job.tailor_report = old | {
        "pdf_path": str(compiled.pdf_path) if compiled.pdf_path else None,
        "pages": compiled.pages,
        "passed": not problems,
        "problems": problems,
        "warnings": report.warnings,
        "cvrole": plain(content.role),
        "fact_check": _fact_check_entries(content, report, list(old.get("fact_check") or [])),
        "diff": diff_json(cv.master, doc),
        "edited": {"version": version.number, "source": source.value, "at": utcnow().isoformat()},
    }
    job.updated_at = utcnow()
    session.add(job)
    pages = f"{compiled.pages} page{'s' if compiled.pages != 1 else ''}"
    state = "all checks passed" if not problems else f"{len(problems)} problem(s)"
    record_event(
        session,
        job,
        job.status,
        step=STEP,
        message=f"CV v{version.number} saved ({source.value}): {pages}, {state}.",
    )
    session.commit()
    session.refresh(version)
    return version, report, compiled


def save_content(
    session: Session,
    job: Job,
    cv: JobCv,
    content: CvContent,
    *,
    source: CvSource,
    note: str | None,
    deps: CvEditorDeps,
) -> tuple[CvVersion, CheckReport, CompileResult]:
    doc = apply_content(cv.current, content)
    if doc.source == cv.current.source:
        raise TexEditError("Nothing changed.")
    return store(session, job, cv, doc, source=source, note=note, deps=deps)


def restore(
    session: Session, job: Job, cv: JobCv, number: int, deps: CvEditorDeps
) -> tuple[CvVersion, CheckReport, CompileResult]:
    old = get_version(session, cv.job_id, number)
    if old is None:
        raise KeyError(number)
    return store(
        session,
        job,
        cv,
        TexDocument(old.tex),
        source=CvSource.RESTORE,
        note=f"Restored v{number}.",
        deps=deps,
    )


def diff_json(old: TexDocument, new: TexDocument) -> list[dict[str, Any]]:
    return [
        {
            "location": d.location,
            "words_added": d.words_added,
            "words_removed": d.words_removed,
            "chunks": [{"op": c.op.value, "text": c.text} for c in d.chunks],
        }
        for d in diff_cv(old, new)
    ]
