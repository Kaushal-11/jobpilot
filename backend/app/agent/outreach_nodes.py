"""Agent 1 nodes after tailoring: contacts, drafts and review.

- contacts: company domain and LinkedIn profiles (Claude + WebSearch), then verified HR
  emails from Hunter. Hunter problems (no key, quota reached, errors) are reported on
  the job and in the timeline; they never fail the job.
- drafts: cold email and LinkedIn notes, then a Gmail draft through n8n. Never sends.
- review: interrupt. The user approves (-> done) or reruns gap analysis, tailoring or
  contacts, which jumps the graph back to that node.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from langgraph.graph import END
from langgraph.types import Command, interrupt
from sqlmodel import Session, col, delete, select

from app.agent.contacts import (
    ContactInputs,
    domain_from_jd,
    rank_hr_titles,
)
from app.agent.cv_context import cv_plain_text, fact_catalog
from app.agent.gap import StoredGapReport
from app.agent.nodes import (
    AgentDeps,
    NodeFn,
    StepFailed,
    call_claude,
    fail_step,
    known_answers,
    load_job,
    move_to,
)
from app.agent.outreach import (
    OutreachInputs,
    Recipient,
    email_markdown,
    notes_markdown,
)
from app.agent.schemas import JobExtract
from app.agent.state import JobState
from app.agent.tailor import build_fact_source
from app.agent.tailor_run import content_file_for
from app.models import (
    Contact,
    ContactKind,
    Draft,
    DraftKind,
    DraftStatus,
    Job,
    JobStatus,
    Language,
    RerunStep,
)
from app.models._common import utcnow
from app.services.status import record_event, transition_job
from app.tools.gmail_bridge import DraftOutcome, GmailDraftRequest
from app.tools.hunter import HunterEmail, HunterError, HunterQuotaReached
from app.tools.latex.texdoc import TexDocument

S = JobStatus
MAX_HR_CONTACTS = 3
HUNTER_REUSE = timedelta(days=90)
RERUN_STATUS: dict[RerunStep, JobStatus] = {
    RerunStep.GAP_ANALYSIS: S.ANALYZING,
    RerunStep.TAILOR: S.TAILORING,
    RerunStep.CONTACTS: S.CONTACTS,
}


@dataclass(frozen=True)
class HrEmail:
    """A verified HR email for the contacts table, from Hunter or reused from an earlier job."""

    email: str
    name: str | None
    title: str | None
    reason: str
    source_url: str | None


def _from_hunter(e: HunterEmail) -> HrEmail:
    reason = ", ".join(p for p in (e.position, e.department) if p) or "HR contact"
    return HrEmail(
        e.email, e.name, e.position, f"Hunter: {reason} (confidence {e.confidence}).", e.source_url
    )


def _reusable(session: Session, domain: str, now: datetime) -> tuple[list[HrEmail], str] | None:
    """Hunter results for `domain` from any job (this one included) in the last 90 days."""
    jobs = session.exec(
        select(Job).where(col(Job.contacts_report).is_not(None)).order_by(col(Job.id).desc())
    ).all()
    for job in jobs:
        report = job.contacts_report or {}
        hunter = report.get("hunter") or {}
        searched_at = hunter.get("searched_at")
        if report.get("domain") != domain or hunter.get("status") not in ("ok", "reused"):
            continue
        if not searched_at or now - datetime.fromisoformat(searched_at) > HUNTER_REUSE:
            continue
        rows = session.exec(
            select(Contact)
            .where(Contact.job_id == job.id, Contact.verified, Contact.kind == ContactKind.HR_EMAIL)
            .order_by(col(Contact.id))
        ).all()
        found = [
            HrEmail(c.email, c.name, c.title, c.reason or "HR contact", c.source_url)
            for c in rows
            if c.email
        ]
        return found, searched_at
    return None


def _hunter_lookup(
    deps: AgentDeps, session: Session, domain: str | None, *, jd_has_email: bool
) -> tuple[list[HrEmail], dict[str, Any]]:
    """Verified HR emails, plus a status for the report. Never raises.

    The free plan has 50 searches a month, so this spends at most one per company:
    - none when the same domain was searched in the last 90 days (also on reruns);
    - none when the JD names an application email and `hunter_skip_if_jd_email` is set;
    - otherwise one domain search. The free /account check comes first.
    By default it also runs when the JD gives an email: that email stays the recipient,
    and Hunter adds named HR people the user can write to or look up.
    """
    if domain is None:
        return [], {"status": "skipped", "message": "No company domain found."}
    if jd_has_email and deps.hunter_skip_if_jd_email:
        return [], {
            "status": "skipped",
            "message": "The JD names an application email, so no Hunter search was used.",
        }
    now = utcnow()
    cached = _reusable(session, domain, now)
    if cached is not None:
        emails, searched_at = cached
        return emails, {
            "status": "reused",
            "message": f"Reused the Hunter search for {domain} from {searched_at[:10]}.",
            "kept": len(emails),
            "searched_at": searched_at,
        }
    client = deps.hunter()
    if client is None:
        return [], {
            "status": "skipped",
            "message": "No Hunter API key. Add JOBPILOT_HUNTER_API_KEY to .env.",
        }
    with client:
        try:
            result = client.hr_emails(domain)
        except HunterQuotaReached as exc:
            return [], {"status": "quota_reached", "message": str(exc)}
        except HunterError as exc:
            return [], {"status": "error", "message": str(exc)}

    unique: dict[str, HunterEmail] = {}
    for email in result.emails:
        unique.setdefault(email.email, email)
    ranked = list(unique.values())
    ranked = [ranked[i] for i in rank_hr_titles([e.position for e in ranked])][:MAX_HR_CONTACTS]
    return [_from_hunter(e) for e in ranked], {
        "status": "ok",
        "kept": len(ranked),
        "dropped_unverified": result.dropped,
        "searches_left": result.searches_left,
        "searched_at": now.isoformat(),
    }


def _jd_emails(extract: JobExtract, job: Job) -> list[Contact]:
    """Addresses the JD itself names for applications (the company's own instruction)."""
    assert job.id is not None
    return [
        Contact(
            job_id=job.id,
            kind=ContactKind.HR_EMAIL,
            name=h.name,
            title=h.title,
            email=h.email.lower(),
            reason="Named in the job description as the contact for this role.",
            source_url=job.url,
            verified=False,
        )
        for h in extract.contact_hints
        if h.email
    ]


def _clear_outreach(session: Session, job_id: int) -> None:
    """A rerun replaces the agent's contacts and drafts."""
    session.exec(delete(Draft).where(col(Draft.job_id) == job_id))
    session.exec(delete(Contact).where(col(Contact.job_id) == job_id))


def _contacts_message(report: dict[str, Any], hr: int, people: int) -> str:
    hunter = report["hunter"]
    parts = [f"{hr} HR email(s), {people} LinkedIn profile(s)."]
    if hunter["status"] != "ok" and hunter.get("message"):
        parts.append(f"Hunter: {hunter['message']}")
    elif hunter.get("searches_left") is not None:
        parts.append(f"Hunter searches left this month: {hunter['searches_left']}.")
    return " ".join(parts)


def _primary_hr(contacts: Sequence[Contact]) -> Contact | None:
    """Who the email goes to: the JD's own application address first (the company asked
    for it), otherwise the best-ranked Hunter-verified HR person."""
    hr = [c for c in contacts if c.kind == ContactKind.HR_EMAIL and c.email]
    hr.sort(key=lambda c: c.verified)  # JD-named (unverified) first; stable otherwise
    return hr[0] if hr else None


def make_outreach_nodes(deps: AgentDeps) -> dict[str, NodeFn]:
    def contacts(state: JobState) -> JobState:
        job_id = state["job_id"]
        with deps.session_factory() as session:
            job = load_job(session, job_id)
            move_to(session, job, S.CONTACTS, step="contacts", message="Finding contacts.")
            if not job.jd_text or not job.jd_extract:
                raise fail_step(session, job, "contacts", "job has no JD text or extract")
            extract = JobExtract.model_validate(job.jd_extract)
            known = domain_from_jd(extract, job.jd_text)
            search = call_claude(
                session,
                job,
                "contacts",
                deps.find_contacts,
                ContactInputs(extract, job.jd_text, job.url, known),
            )
            domain = known or search.company_domain
            domain_source = (job.url or "job description") if known else search.domain_source_url
            jd_has_email = known is not None or any(h.email for h in extract.contact_hints)
            emails, hunter = _hunter_lookup(deps, session, domain, jd_has_email=jd_has_email)

            _clear_outreach(session, job_id)
            rows: list[Contact] = []
            for e in emails:
                rows.append(
                    Contact(
                        job_id=job_id,
                        kind=ContactKind.HR_EMAIL,
                        name=e.name,
                        title=e.title,
                        email=e.email,
                        reason=e.reason,
                        source_url=e.source_url,
                        verified=True,
                    )
                )
            hunter_addresses = {e.email for e in emails}
            rows += [c for c in _jd_emails(extract, job) if c.email not in hunter_addresses]
            rows += [
                Contact(
                    job_id=job_id,
                    kind=ContactKind.LINKEDIN,
                    name=p.name,
                    title=p.title,
                    linkedin_url=p.linkedin_url,
                    reason=p.reason,
                    source_url=p.source_url,
                )
                for p in search.people
            ]
            session.add_all(rows)
            report = {
                "domain": domain,
                "domain_source_url": domain_source,
                "hunter": hunter,
                "people_found": len(search.people),
            }
            job.contacts_report = report
            job.updated_at = utcnow()
            session.add(job)
            hr_count = sum(1 for r in rows if r.kind == ContactKind.HR_EMAIL)
            record_event(
                session,
                job,
                job.status,
                step="contacts",
                message=_contacts_message(report, hr_count, len(search.people)),
            )
            session.commit()
        return {}

    def drafts(state: JobState) -> JobState:
        job_id = state["job_id"]
        with deps.session_factory() as session:
            job = load_job(session, job_id)
            move_to(session, job, S.CONTACTS, step="drafts", message="Retrying drafts.")
            report = job.tailor_report or {}
            if not job.jd_text or not job.jd_extract or not job.gap_report or not report:
                raise fail_step(session, job, "drafts", "job has not been tailored yet")
            language = job.language or Language.EN
            try:
                context = deps.load_context()
                master = TexDocument.from_file(deps.master_dir / content_file_for(language))
                tailored = TexDocument.from_file(Path(report["tex_path"]))
            except (OSError, ValueError) as exc:
                raise fail_step(session, job, "drafts", str(exc)) from exc

            contacts = list(
                session.exec(
                    select(Contact).where(Contact.job_id == job_id).order_by(col(Contact.id))
                ).all()
            )
            primary = _primary_hr(contacts)
            people = [c for c in contacts if c.kind == ContactKind.LINKEDIN and c.linkedin_url]
            gap = StoredGapReport.model_validate(job.gap_report)
            catalog = tuple(fact_catalog(context.facts, known_answers(session, job_id)))
            inputs = OutreachInputs(
                language=language,
                jd_text=job.jd_text,
                extract=JobExtract.model_validate(job.jd_extract),
                gap_summary=gap.summary,
                cv_text=cv_plain_text(tailored),
                catalog=catalog,
                source=build_fact_source(catalog, context, master, gap),
                hr=Recipient(primary.name, primary.title, primary.email or "") if primary else None,
                people=tuple(
                    Recipient(p.name, p.title, p.linkedin_url or "", p.reason) for p in people
                ),
                linkedin_url=context.facts.person.links.get("linkedin"),
            )
            out = call_claude(session, job, "drafts", deps.write_outreach, inputs)

            session.exec(delete(Draft).where(col(Draft.job_id) == job_id))
            email = Draft(
                job_id=job_id,
                contact_id=primary.id if primary else None,
                kind=DraftKind.EMAIL,
                recipient=primary.email if primary else None,
                subject=out.email_subject,
                body=out.email_body,
            )
            pdf = Path(report["pdf_path"]) if report.get("pdf_path") else None
            if primary is None or not primary.email:
                email.status_message = "No HR email found. Copy the text and add a recipient."
            elif pdf is None:
                email.status_message = "The CV PDF is missing, so no Gmail draft was created."
            else:
                result = deps.create_draft(
                    GmailDraftRequest(primary.email, out.email_subject, out.email_body, pdf)
                )
                email.status = {
                    DraftOutcome.CREATED: DraftStatus.CREATED,
                    DraftOutcome.PENDING: DraftStatus.PENDING,
                    DraftOutcome.FAILED: DraftStatus.FAILED,
                }[result.outcome]
                email.gmail_draft_id = result.draft_id
                email.status_message = result.message or "Gmail draft created. Not sent."
            session.add(email)
            by_url = {p.linkedin_url: p for p in people}
            for note in out.notes:
                contact = by_url.get(note.linkedin_url)
                session.add(
                    Draft(
                        job_id=job_id,
                        contact_id=contact.id if contact else None,
                        kind=DraftKind.LINKEDIN_NOTE,
                        recipient=note.linkedin_url,
                        body=note.text,
                    )
                )
            if job.output_dir:
                folder = Path(job.output_dir)
                (folder / "email.md").write_text(
                    email_markdown(out, email.recipient), encoding="utf-8"
                )
                (folder / "linkedin_notes.md").write_text(
                    notes_markdown(out, inputs.people), encoding="utf-8"
                )
            job.updated_at = utcnow()
            session.add(job)
            transition_job(
                session,
                job,
                S.REVIEW,
                step="drafts",
                message=f"Email ({email.status.value}) and {len(out.notes)} LinkedIn note(s) "
                "ready. Waiting for your review.",
            )
        return {}

    def review(state: JobState) -> Command[str]:
        job_id = state["job_id"]
        # Nothing before interrupt() may have side effects: this line reruns on resume.
        decision = interrupt({"kind": "review", "job_id": job_id})
        action = decision.get("action") if isinstance(decision, dict) else None
        with deps.session_factory() as session:
            job = load_job(session, job_id)
            if action == "approve":
                move_to(session, job, S.DONE, step="review", message="Approved.")
                return Command(goto=END)
            if action == "rerun":
                step = RerunStep(decision["step"])
                transition_job(
                    session,
                    job,
                    RERUN_STATUS[step],
                    step="review",
                    message=f"Rerun from {step.value}.",
                )
                return Command(goto=step.value)
        raise StepFailed(job_id, "review", f"unknown review decision: {decision!r}")

    return {"contacts": contacts, "drafts": drafts, "review": review}
