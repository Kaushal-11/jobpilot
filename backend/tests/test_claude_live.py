"""Live checks against the real `claude -p`. Skipped by default; they use Pro-plan usage.

Run them yourself:  jp_env\\Scripts\\python -m pytest -m claude backend\\tests\\test_claude_live.py
Optional: set JOBPILOT_LIVE_JOB_URL to a public job posting to test intake end to end.
"""

import os
from pathlib import Path

import pytest

from app.agent.extract import extract_job
from app.models import Language
from app.tools.fetch import fetch_jd
from tests.jd_samples import JD_DE, JD_EN

pytestmark = pytest.mark.claude


def test_live_extract_english() -> None:
    result = extract_job(JD_EN)
    assert result.language == Language.EN
    assert "Lumora" in result.company
    assert any("PyTorch" in s for s in result.required_skills)


def test_live_extract_german() -> None:
    result = extract_job(JD_DE)
    assert result.language == Language.DE
    assert result.cover_letter_required is True


@pytest.mark.skipif(not os.environ.get("JOBPILOT_LIVE_JOB_URL"), reason="no live URL set")
def test_live_fetch() -> None:
    result = fetch_jd(os.environ["JOBPILOT_LIVE_JOB_URL"])
    assert result.ok, result.reason
    assert result.jd_text is not None and len(result.jd_text) > 200


def test_live_gap_analysis() -> None:
    """A real gap report on the sample JD passes every check done in code."""
    from app.agent.cv_context import load_cv_context
    from app.agent.gap import GapInputs, analyze_gaps, finalize
    from app.agent.schemas import JobExtract
    from tests.jd_samples import EXTRACT_EN

    context = load_cv_context()
    report = analyze_gaps(
        GapInputs(jd_text=JD_EN, extract=JobExtract.model_validate(EXTRACT_EN), context=context)
    )
    stored = finalize(report, context)
    assert len(stored.skills) == 7
    assert 0 <= stored.match_score <= 100
    assert len(stored.questions) <= 6
    print("\nscore:", stored.match_score)
    for s in stored.skills:
        print(f"  {s.status:8} {s.kind:9} {s.skill}  {s.evidence}")
    for q in stored.questions:
        print("  Q:", q.question)


def test_live_tailoring(tmp_path: Path) -> None:
    """Real tailoring of the sample JD: the loop must end with a passing, 1-page CV."""

    from app.agent.cv_context import load_cv_context
    from app.agent.gap import StoredGapReport
    from app.agent.schemas import JobExtract
    from app.agent.tailor import TailorInputs, tailor_cv
    from app.agent.tailor_run import run_tailoring
    from app.config import get_settings
    from app.tools.latex.compile import compile_cv
    from app.tools.latex.texdoc import TexDocument
    from tests.jd_samples import EXTRACT_EN, GAP_EN

    settings = get_settings()
    master = TexDocument.from_file(settings.master_cv_dir / "Alex_Example_CV.tex")
    inputs = TailorInputs(
        language=Language.EN,
        jd_text=JD_EN,
        extract=JobExtract.model_validate(EXTRACT_EN),
        gap=StoredGapReport.model_validate({**GAP_EN, "match_score": 77}),
        context=load_cv_context(),
        answers=(),
        master=master,
    )
    result = run_tailoring(
        inputs,
        master_dir=settings.master_cv_dir,
        job_dir=tmp_path / "job",
        tailor=tailor_cv,
        compile_fn=lambda tex: compile_cv(tex, latex_bin_dir=settings.latex_bin_dir),
    )
    print("\nattempts:", [(a.number, a.pages, a.problems) for a in result.attempts])
    print("warnings:", result.warnings)
    for check in result.facts.bullets:
        print(f"  {'ok ' if check.ok else 'BAD'} {check.location}: {check.text}")
    assert result.passed, result.problems
    assert result.compile.pages == 1


def test_live_contacts_search() -> None:
    """WebSearch for a fictional company: whatever comes back must pass validation.

    The sample company does not exist, so an honest answer has few or no people.
    """
    from app.agent.contacts import ContactInputs, find_contacts
    from app.agent.schemas import JobExtract
    from tests.jd_samples import EXTRACT_EN

    result = find_contacts(
        ContactInputs(JobExtract.model_validate(EXTRACT_EN), JD_EN, None, "lumora-audio.example")
    )
    print("\ndomain:", result.company_domain, result.domain_source_url)
    for p in result.people:
        print(f"  {p.name} | {p.title} | {p.linkedin_url} | {p.reason}")


def test_live_outreach() -> None:
    """Real cold email and one LinkedIn note: they must pass every writing check."""
    from app.agent.cv_context import cv_plain_text, fact_catalog, load_cv_context
    from app.agent.gap import StoredGapReport
    from app.agent.outreach import OutreachInputs, Recipient, outreach_problems, write_outreach
    from app.agent.schemas import JobExtract
    from app.agent.tailor import build_fact_source
    from app.config import get_settings
    from app.tools.latex.texdoc import TexDocument
    from tests.jd_samples import EXTRACT_EN, GAP_EN

    context = load_cv_context()
    master = TexDocument.from_file(get_settings().master_cv_dir / "Alex_Example_CV.tex")
    gap = StoredGapReport.model_validate({**GAP_EN, "match_score": 77})
    catalog = tuple(fact_catalog(context.facts, []))
    profile = "https://www.linkedin.com/in/tobias-brandt-x"
    inputs = OutreachInputs(
        language=Language.EN,
        jd_text=JD_EN,
        extract=JobExtract.model_validate(EXTRACT_EN),
        gap_summary=gap.summary,
        cv_text=cv_plain_text(master),
        catalog=catalog,
        source=build_fact_source(catalog, context, master, gap),
        hr=Recipient("Jana Weber", "Talent Acquisition", "jana.weber@lumora-audio.example"),
        people=(Recipient("Tobias Brandt", "Speech Team Lead", profile, "Leads speech team"),),
        linkedin_url=context.facts.person.links.get("linkedin"),
    )
    out = write_outreach(inputs)
    print("\nSubject:", out.email_subject, "\n", out.email_body)
    for n in out.notes:
        print(f"  note ({len(n.text)} chars): {n.text}")
    assert outreach_problems(out, inputs) == []
