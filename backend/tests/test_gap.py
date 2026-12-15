"""Gap analysis pieces: fact catalog, CV text, checks done in code, score and prompt."""

import json
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from pathlib import Path

import pytest

import app.llm.claude as claude_mod
from app.agent.cv_context import (
    CvContext,
    FactsNotConfirmedError,
    KnownAnswer,
    ProjectFile,
    cv_plain_text,
    fact_catalog,
    load_cv_context,
    load_project_files,
    render_projects,
)
from app.agent.gap import (
    GapInputs,
    GapReport,
    SkillVerdict,
    analyze_gaps,
    build_prompt,
    check_report,
    finalize,
    match_score,
)
from app.agent.schemas import JobExtract
from app.config import Settings, get_settings
from app.llm.claude import ClaudeOutputInvalid
from app.tools.facts import load_facts
from app.tools.latex.texdoc import TexDocument
from tests.claude_fakes import FakeClaude, cli_json
from tests.jd_samples import EXTRACT_EN, GAP_EN, JD_EN

SETTINGS = get_settings()
MASTER_CV = SETTINGS.master_cv_dir / "Alex_Example_CV.tex"


@pytest.fixture
def context() -> CvContext:
    return CvContext(
        facts=load_facts(SETTINGS.facts_path), cv_text="(cv)", projects=(), uncovered_projects=()
    )


@pytest.fixture
def extract() -> JobExtract:
    return JobExtract.model_validate(EXTRACT_EN)


def _refs(context: CvContext, answers: tuple[KnownAnswer, ...] = ()) -> set[str]:
    return {f.ref for f in fact_catalog(context.facts, answers)}


# ---------- fact catalog and CV text ----------


def test_catalog_has_stable_refs(context: CvContext) -> None:
    refs = _refs(context, (KnownAnswer(id=7, question="ONNX?", answer="Yes, for RoBERTa."),))
    assert {
        "person:languages",
        "education:0",
        "experience:nimbus",
        "experience:speech-lab",
        "projects:interviewkit",
        "projects:medibot",
        "skills:Programming Languages",
        "certifications:0",
        "publications:0",
        "hackathons:0",
        "answer:7",
    } <= refs


def test_catalog_text_carries_metrics_and_answers(context: CvContext) -> None:
    catalog = {
        f.ref: f.text
        for f in fact_catalog(context.facts, (KnownAnswer(7, "ONNX?", "Yes, for RoBERTa."),))
    }
    assert "0.23" in catalog["experience:speech-lab"]
    assert "Whisper" in catalog["experience:speech-lab"]
    assert catalog["answer:7"] == "Q: ONNX? A (Alex): Yes, for RoBERTa."


def test_catalog_never_mentions_placeholder(context: CvContext) -> None:
    text = " ".join(f.text for f in fact_catalog(context.facts))
    assert "AgentOps" not in text


def test_cv_plain_text_drops_placeholder() -> None:
    text = cv_plain_text(TexDocument.from_file(MASTER_CV))
    assert "AgentOps" not in text
    assert "InterviewKit" in text and "MediBot" in text
    assert "0.23 WER" in text
    assert "Role line: AI Engineer" in text
    assert "\\" not in text  # no LaTeX left


def test_project_files_are_read_fresh(tmp_path: Path) -> None:
    assert load_project_files(tmp_path / "missing") == []
    (tmp_path / "speech-search.md").write_text("# Speech search\nWhisper + FAISS", "utf-8")
    (tmp_path / "_template.md").write_text("ignore me", "utf-8")
    projects = load_project_files(tmp_path)
    assert [p.id for p in projects] == ["speech-search"]
    assert "project_id: speech-search" in render_projects(projects)
    assert "slot 1 must be removed" in render_projects([])


def test_load_context_reports_uncovered_projects(tmp_path: Path) -> None:
    (tmp_path / "speech-search.md").write_text("# Speech search", "utf-8")
    ctx = load_cv_context(SETTINGS.facts_path, MASTER_CV, tmp_path)
    assert ctx.uncovered_projects == ("speech-search.md",)
    assert "AgentOps" not in ctx.cv_text


def test_load_context_refuses_unconfirmed_facts(tmp_path: Path) -> None:
    text = SETTINGS.facts_path.read_text(encoding="utf-8").replace(
        "confirmed: true", "confirmed: false", 1
    )
    facts = tmp_path / "facts.yaml"
    facts.write_text(text, encoding="utf-8")
    with pytest.raises(FactsNotConfirmedError):
        load_cv_context(facts, MASTER_CV, tmp_path)


# ---------- checks done in code ----------


def test_sample_report_passes(context: CvContext, extract: JobExtract) -> None:
    check_report(GapReport.model_validate(GAP_EN), extract, _refs(context), set())


def _problems(
    report: Mapping[str, object],
    extract: JobExtract,
    refs: set[str],
    ids: AbstractSet[str] = frozenset(),
) -> str:
    with pytest.raises(ValueError) as info:
        check_report(GapReport.model_validate(report), extract, refs, set(ids))
    return str(info.value)


def test_unclassified_duplicate_and_unknown_skills(context: CvContext, extract: JobExtract) -> None:
    skills = list(GAP_EN["skills"])
    report = {
        **GAP_EN,
        "skills": [
            *skills[1:],  # first skill not classified
            skills[1],  # duplicate
            {"skill": "Kubernetes", "kind": "required", "status": "missing", "evidence": []},
        ],
    }
    text = _problems(report, extract, _refs(context))
    assert "'MSc in Computer Science, AI or a related field' (required) is not classified" in text
    assert "classified 2 times" in text
    assert "'Kubernetes' (required) is not in the JD skill list" in text


def test_skill_kind_must_match(context: CvContext, extract: JobExtract) -> None:
    skills = [dict(s) for s in GAP_EN["skills"]]  # type: ignore[call-overload]
    skills[3]["kind"] = "preferred"  # Python is required
    text = _problems({**GAP_EN, "skills": skills}, extract, _refs(context))
    assert "'Python' (required) is not classified" in text


def test_evidence_must_exist_and_matched_needs_evidence(
    context: CvContext, extract: JobExtract
) -> None:
    skills = [dict(s) for s in GAP_EN["skills"]]  # type: ignore[call-overload]
    skills[0]["evidence"] = ["experience:agentops"]
    skills[2]["evidence"] = []
    text = _problems({**GAP_EN, "skills": skills}, extract, _refs(context))
    assert "unknown references ['experience:agentops']" in text
    assert "'Whisper fine-tuning' is matched but has no evidence" in text


def test_slot1_must_be_a_real_project(context: CvContext, extract: JobExtract) -> None:
    report = {**GAP_EN, "slot1": {"project_id": "agentops-gateway", "reason": "fits"}}
    text = _problems(report, extract, _refs(context), {"speech-search"})
    assert "project_id 'agentops-gateway' does not exist" in text
    check_report(
        GapReport.model_validate(
            {**GAP_EN, "slot1": {"project_id": "speech-search", "reason": "x"}}
        ),
        extract,
        _refs(context),
        {"speech-search"},
    )


def test_edit_targets_and_evidence(context: CvContext, extract: JobExtract) -> None:
    report = {
        **GAP_EN,
        "suggested_edits": [
            {"target": "education:0", "change": "Rename the degree", "evidence": []},
            {"target": "skills:Concepts", "change": "Move NLP first", "evidence": ["skills:Nope"]},
        ],
    }
    text = _problems(report, extract, _refs(context))
    assert "target 'education:0' is not editable" in text
    assert "unknown references ['skills:Nope']" in text


def test_too_many_questions_rejected() -> None:
    q = {"question": "q?", "why": "w", "skill": None}
    with pytest.raises(ValueError):
        GapReport.model_validate({**GAP_EN, "questions": [q] * 7})


# ---------- score ----------


def _v(kind: str, status: str) -> SkillVerdict:
    return SkillVerdict(skill=f"{kind}-{status}", kind=kind, status=status)


@pytest.mark.parametrize(
    ("verdicts", "score"),
    [
        ([], 0),
        ([_v("required", "matched")], 100),
        ([_v("required", "missing")], 0),
        ([_v("required", "partial")], 50),
        ([_v("preferred", "matched"), _v("preferred", "missing")], 50),
        ([_v("required", "matched"), _v("preferred", "missing")], 80),
        ([_v("required", "missing"), _v("preferred", "matched")], 20),
    ],
)
def test_match_score(verdicts: list[SkillVerdict], score: int) -> None:
    assert match_score(verdicts) == score


def test_finalize_forces_slot1_removal_without_projects(context: CvContext) -> None:
    report = GapReport.model_validate(
        {**GAP_EN, "slot1": {"project_id": "speech-search", "reason": "best fit"}}
    )
    stored = finalize(report, context)
    assert stored.slot1.project_id is None
    assert "cv/projects/ is empty" in stored.slot1.reason
    assert stored.match_score == 77


def test_finalize_warns_about_uncovered_projects(context: CvContext) -> None:
    ctx = CvContext(
        facts=context.facts,
        cv_text="",
        projects=(ProjectFile("speech-search", "speech-search.md", "x"),),
        uncovered_projects=("speech-search.md",),
    )
    stored = finalize(GapReport.model_validate(GAP_EN), ctx)
    assert any("speech-search.md" in w for w in stored.warnings)


# ---------- prompt and the Claude call ----------


def test_prompt_contains_everything(context: CvContext, extract: JobExtract) -> None:
    inputs = GapInputs(jd_text=JD_EN, extract=extract, context=context)
    prompt = build_prompt(inputs)
    assert "[experience:speech-lab]" in prompt
    assert '"skill": "Whisper fine-tuning"' in prompt
    assert "No invented facts" in prompt  # resume rules included
    assert "slot 1 must be removed" in prompt
    assert "Lumora Audio GmbH" in prompt
    assert "{{" not in prompt


def test_analyze_retries_with_check_errors(
    context: CvContext, extract: JobExtract, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claude_mod, "get_settings", lambda: Settings(claude_workdir=tmp_path / "w"))
    bad = {**GAP_EN, "skills": list(GAP_EN["skills"])[1:]}
    fake = FakeClaude([cli_json(json.dumps(bad)), cli_json(json.dumps(GAP_EN))])
    monkeypatch.setattr(claude_mod, "_subprocess_runner", fake)

    report = analyze_gaps(GapInputs(jd_text=JD_EN, extract=extract, context=context))
    assert len(report.skills) == 7
    assert "is not classified" in fake.calls[1]["stdin"]
    cmd = fake.calls[0]["cmd"]
    assert cmd[cmd.index("--tools") + 1] == ""


def test_analyze_fails_after_second_bad_report(
    context: CvContext, extract: JobExtract, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claude_mod, "get_settings", lambda: Settings(claude_workdir=tmp_path / "w"))
    bad = json.dumps({**GAP_EN, "skills": []})
    monkeypatch.setattr(claude_mod, "_subprocess_runner", FakeClaude([cli_json(bad)] * 2))
    with pytest.raises(ClaudeOutputInvalid):
        analyze_gaps(GapInputs(jd_text=JD_EN, extract=extract, context=context))
