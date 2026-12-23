"""Tailoring pieces: fact check, plain text -> LaTeX, applying to the master, cover letter."""

import json
from pathlib import Path
from typing import Any

import pytest

import app.llm.claude as claude_mod
from app.agent.cover_letter import CoverLetter, letter_problems
from app.agent.cv_context import CvContext, KnownAnswer, fact_catalog
from app.agent.factcheck import (
    FactSource,
    check_cited_text,
    check_role,
    check_tools,
    normalize_number,
    numbers_in,
)
from app.agent.gap import StoredGapReport
from app.agent.schemas import JobExtract
from app.agent.tailor import (
    TailoredCV,
    TailorInputs,
    apply_tailoring,
    build_fact_source,
    build_prompt,
    editable_skill_labels,
    fact_check,
    project_problems,
    tailor_cv,
    to_latex,
)
from app.agent.tailor_run import _check_attempt, content_file_for, job_folder_name, slug
from app.config import Settings, get_settings
from app.llm.claude import ClaudeOutputInvalid
from app.models import Language
from app.tools.facts import load_facts
from app.tools.latex.compile import compile_cv, find_latexmk, prepare_job_cv
from app.tools.latex.structure import check_structure
from app.tools.latex.texdoc import TexDocument, TexEditError
from tests.claude_fakes import FakeClaude, cli_json
from tests.jd_samples import EXTRACT_EN, GAP_EN, JD_EN, TAILORED_EN
from tests.latex_fixtures import CONTENT_FILE_DE

SETTINGS = get_settings()
EN = Language.EN
DE = Language.DE


@pytest.fixture(scope="module")
def master() -> TexDocument:
    return TexDocument.from_file(SETTINGS.master_cv_dir / "Alex_Example_CV.tex")


@pytest.fixture(scope="module")
def master_de() -> TexDocument:
    return TexDocument.from_file(SETTINGS.master_cv_dir / CONTENT_FILE_DE)


@pytest.fixture(scope="module")
def context() -> CvContext:
    return CvContext(facts=load_facts(SETTINGS.facts_path), cv_text="")


@pytest.fixture(scope="module")
def gap() -> StoredGapReport:
    return StoredGapReport.model_validate({**GAP_EN, "match_score": 77})


@pytest.fixture
def source(context: CvContext, master: TexDocument, gap: StoredGapReport) -> FactSource:
    answers = (KnownAnswer(3, "Used ONNX?", "Yes, ONNX export of the RoBERTa classifier, 41 ms"),)
    return build_fact_source(fact_catalog(context.facts, answers), context, master, gap)


SAMPLE_PROJECTS: list[dict[str, Any]] = TAILORED_EN["projects"]  # type: ignore[assignment]
PROJECTS = {
    "interviewkit": "InterviewKit AI-Based Interview System",
    "medibot": "MediBot Personalized Medical Chatbot",
}


def _cv(**changes: object) -> TailoredCV:
    return TailoredCV.model_validate({**TAILORED_EN, **changes})


# ---------- numbers ----------


@pytest.mark.parametrize(
    ("token", "language", "expected"),
    [
        ("1.200", DE, "1200"),
        ("1,200", EN, "1200"),
        ("0,23", DE, "0.23"),
        ("97,4", DE, "97.4"),
        ("97.40", EN, "97.4"),
        ("100", EN, "100"),
        ("2000.", EN, "2000"),
    ],
)
def test_normalize_number(token: str, language: Language, expected: str) -> None:
    assert normalize_number(token, language) == expected


def test_numbers_in_skips_names() -> None:
    text = "Qwen3-4B on AI4Bharat with CosyVoice2 and F5-TTS reached 99.4% and 100+ users"
    assert numbers_in(text, EN) == {"4", "99.4", "100"}


def test_german_numbers_match_english_facts(source: FactSource) -> None:
    text = "Feinabstimmung von Whisper-Small auf 0,23 WER mit einem 9-stündigen Benchmark"
    result = check_cited_text("x", text, ["experience:speech-lab"], source, DE)
    assert result.ok, result.problems


def test_number_must_be_in_cited_fact(source: FactSource) -> None:
    result = check_cited_text("x", "Cut WER to 0.23", ["experience:nimbus"], source, EN)
    assert result.problems == [
        "numbers ['0.23']: they are not in the cited facts; cite the right fact or drop the numbers"
    ]


def test_answer_numbers_count_as_facts(source: FactSource) -> None:
    result = check_cited_text("x", "Exported to ONNX at 41 ms", ["answer:3"], source, EN)
    assert result.ok


def test_unknown_reference(source: FactSource) -> None:
    result = check_cited_text("x", "Built it", ["projects:agentops"], source, EN)
    assert "unknown references ['projects:agentops']" in result.problems[0]


# ---------- tools and role ----------


def test_tools_from_facts_answers_and_master(source: FactSource) -> None:
    assert check_tools("t", ["PyTorch", "pytorch", "ONNX", "GNUradio", "Whisper"], source) == []


def test_invented_tool_and_placeholder_stack_rejected(source: FactSource) -> None:
    problems = check_tools("t", ["Kubernetes", "TypeScript", "MCP"], source)
    assert problems == [
        "t: ['Kubernetes', 'TypeScript', 'MCP'] not in facts.yaml or your answers; remove them"
    ]


def test_german_master_tools_are_allowed(
    context: CvContext, master_de: TexDocument, gap: StoredGapReport
) -> None:
    src = build_fact_source(fact_catalog(context.facts), context, master_de, gap)
    assert check_tools("t", ["Automatische Spracherkennung", "Lebenslauf-Parsing"], src) == []


def test_role_must_be_master_or_gap(source: FactSource) -> None:
    assert check_role("AI Engineer", source) == []
    assert check_role("machine learning engineer", source) == []
    assert "not allowed" in check_role("Head of AI", source)[0]


# ---------- plain text -> LaTeX ----------


def test_to_latex_escapes_and_highlights() -> None:
    assert to_latex("Cut cost 30% & latency_p95 by **2x**") == (
        r"Cut cost 30\% \& latency\_p95 by \highlight{2x}"
    )


def test_job_folder_name() -> None:
    assert slug("Fernwerk Systems AG (Nürnberg)") == "fernwerk-systems-ag-nurnberg"
    assert job_folder_name(4, "Lumora Audio GmbH", "ML Engineer, Speech (f/m/d)") == (
        "4_lumora-audio-gmbh_ml-engineer-speech-f-m-d"
    )
    assert job_folder_name(5, None, "") == "5_company_role"
    assert content_file_for(DE) == CONTENT_FILE_DE


# ---------- applying to the master ----------


def test_sample_applies_and_passes_every_check(master: TexDocument, source: FactSource) -> None:
    cv = _cv()
    doc = apply_tailoring(master, cv)
    problems, warnings = _check_attempt(master, doc, fact_check(cv, source, EN, PROJECTS))
    assert problems == []
    assert warnings == []
    assert "AgentOps" not in doc.source
    # Two picks fill slots 1 and 2; the master's third slot is removed.
    assert [p.title for p in doc.projects] == [
        "InterviewKit AI-Based Interview System",
        "MediBot Personalized Medical Chatbot",
    ]
    assert doc.role == "Machine Learning Engineer"
    # Untouched categories and fixed fields stay byte for byte.
    assert doc.skill_items("Programming Languages") == master.skill_items("Programming Languages")
    texts = [[a.text for a in e.args] for e in doc.of("education")]
    assert texts == [[a.text for a in e.args] for e in master.of("education")]


def test_projects_fill_the_slots_in_order(master: TexDocument) -> None:
    medibot, interviewkit = SAMPLE_PROJECTS[1], SAMPLE_PROJECTS[0]
    doc = apply_tailoring(master, _cv(projects=[medibot]))
    assert [p.title for p in doc.projects] == ["MediBot Personalized Medical Chatbot"]
    assert doc.projects[0].arg(0).endswith(",")  # the slot's punctuation stays
    assert check_structure(master, doc) == []
    doc = apply_tailoring(master, _cv(projects=[medibot, interviewkit, medibot]))
    assert len(doc.projects) == 3
    assert apply_tailoring(master, _cv(projects=[])).projects == []
    with pytest.raises(TexEditError, match="at most 3"):
        apply_tailoring(master, _cv(projects=[medibot] * 4))


def test_project_checks(source: FactSource) -> None:
    good = SAMPLE_PROJECTS
    fake = {**good[0], "project_id": "agentops-gateway", "name": "AgentOps Gateway"}
    renamed = {**good[1], "name": "HealthBot Chat"}
    borrowed = {
        **good[0],
        "bullets": [{"text": "Fine-tuned 1 model.", "evidence": ["experience:speech-lab"]}],
    }
    text = "\n".join(fact_check(_cv(projects=[fake, renamed]), source, EN, PROJECTS).problems)
    assert "project_id 'agentops-gateway' is not a project in the facts" in text
    assert "name it 'MediBot Personalized Medical Chatbot'" in text
    text = "\n".join(fact_check(_cv(projects=[borrowed, good[0]]), source, EN, PROJECTS).problems)
    assert "may only use [projects:interviewkit]" in text
    assert "the project appears twice" in text
    german = {**good[1], "name": "MediBot Personalisierter medizinischer Chatbot"}
    assert project_problems(_cv(projects=[german]), PROJECTS) == []


def test_wrong_experience_count_rejected(master: TexDocument) -> None:
    with pytest.raises(TexEditError, match="exactly 4"):
        apply_tailoring(master, _cv(experiences=TAILORED_EN["experiences"][:3]))  # type: ignore[index]


def test_unknown_skill_category_rejected(master: TexDocument) -> None:
    with pytest.raises(TexEditError, match="unknown categories"):
        apply_tailoring(master, _cv(skills={"Cloud": ["AWS"]}))


def test_spoken_languages_are_not_editable(master: TexDocument, master_de: TexDocument) -> None:
    assert "Spoken Languages" not in editable_skill_labels(master)
    assert "Sprachen" not in editable_skill_labels(master_de)
    with pytest.raises(TexEditError):
        apply_tailoring(master, _cv(skills={"Spoken Languages": ["German (C2)"]}))


def test_german_master_applies(master_de: TexDocument) -> None:
    cv = _cv(cvrole="KI-Ingenieur", skills={"Technologien & Frameworks": ["PyTorch", "Git"]})
    doc = apply_tailoring(master_de, cv)
    assert check_structure(master_de, doc) == []
    assert doc.skill_items("Technologien \\& Frameworks") == ["PyTorch", "Git"]
    assert "Berlin, Deutschland" in doc.source  # personal details untouched


def test_fact_check_flags_invention_and_too_many_highlights(source: FactSource) -> None:
    cv = _cv().model_copy(deep=True)
    cv.experiences[0].tech.append("Kubernetes")
    cv.experiences[0].bullets[0].text = "**Simulated** a **100+** hour **corpus** with **noise**"
    cv.cvrole = "Head of AI"
    report = fact_check(cv, source, EN, PROJECTS)
    text = "\n".join(report.problems)
    assert "Kubernetes" in text
    assert "Head of AI" in text
    assert "at most 4 **highlights**" in text


# ---------- job folder ----------


def test_prepare_german_job_cv(tmp_path: Path) -> None:
    tex = prepare_job_cv(SETTINGS.master_cv_dir, tmp_path / "job", CONTENT_FILE_DE)
    assert tex.name == CONTENT_FILE_DE
    assert sorted(p.name for p in tex.parent.iterdir()) == sorted(
        [CONTENT_FILE_DE, "cv-format.tex", "photo.png"]
    )


# ---------- prompt and Claude call ----------


def _inputs(
    context: CvContext, master: TexDocument, gap: StoredGapReport, **kw: object
) -> TailorInputs:
    return TailorInputs(
        language=kw.pop("language", EN),  # type: ignore[arg-type]
        jd_text=JD_EN,
        extract=JobExtract.model_validate(EXTRACT_EN),
        gap=gap,
        context=context,
        answers=(),
        master=master,
        **kw,  # type: ignore[arg-type]
    )


def test_prompt_contents(context: CvContext, master: TexDocument, gap: StoredGapReport) -> None:
    prompt = build_prompt(_inputs(context, master, gap))
    assert "No invented facts" in prompt and "em dashes" in prompt  # both rule files
    assert "[experience:nimbus]" in prompt
    assert '"Machine Learning Engineer"' in prompt  # allowed role
    assert "1. project_id interviewkit (InterviewKit AI-Based Interview System)" in prompt
    assert "slot 1: 50-60 words as two bullets; slot 2: 40-50 words" in prompt
    assert '"Technologies & Frameworks"' in prompt
    assert "Spoken Languages" not in prompt.split("## What to write")[1]
    # The rules name AgentOps to forbid it; none of its content may appear.
    assert "AWS App Runner" not in prompt and "4.2 s" not in prompt
    assert "(first attempt)" in prompt
    assert "{{" not in prompt


def test_prompt_for_german_and_retry(
    context: CvContext, master_de: TexDocument, gap: StoredGapReport
) -> None:
    prompt = build_prompt(
        _inputs(
            context,
            master_de,
            gap,
            language=DE,
            feedback=("experience 1 bullet 2: numbers ['50']",),
            previous=_cv(),
        )
    )
    assert "German" in prompt and "0,23" in prompt
    assert "numbers ['50']" in prompt
    assert "Previous attempt" in prompt


def test_tailor_cv_retries_unapplicable_output(
    context: CvContext,
    master: TexDocument,
    gap: StoredGapReport,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(claude_mod, "get_settings", lambda: Settings(claude_workdir=tmp_path))
    bad = {**TAILORED_EN, "skills": {"Cloud": ["AWS"]}}
    fake = FakeClaude([cli_json(json.dumps(bad)), cli_json(json.dumps(TAILORED_EN))])
    monkeypatch.setattr(claude_mod, "_subprocess_runner", fake)
    cv = tailor_cv(_inputs(context, master, gap))
    assert cv.cvrole == "Machine Learning Engineer"
    assert "unknown categories" in fake.calls[1]["stdin"]

    fake2 = FakeClaude([cli_json(json.dumps(bad))] * 2)
    monkeypatch.setattr(claude_mod, "_subprocess_runner", fake2)
    with pytest.raises(ClaudeOutputInvalid):
        tailor_cv(_inputs(context, master, gap))


# ---------- cover letter ----------

LETTER_EN = (
    "Dear Ms Weber,\n\nI am applying for the Machine Learning Engineer, Speech role. At the "
    "speech lab I fine-tuned Whisper-Small to 0.23 WER on military radio speech and built a "
    "100+ hour simulated corpus. Your posting asks for 2+ years of PyTorch, which I have used "
    "in every internship.\n\nKind regards,\nAlex Example"
)


def test_clean_letter_passes(source: FactSource) -> None:
    letter = CoverLetter(subject="Application", text=LETTER_EN)
    assert letter_problems(letter, source, EN, JD_EN) == []


def test_letter_problems(source: FactSource) -> None:
    text = LETTER_EN.replace("0.23 WER", "0.15 WER — a seamless result") + " word" * 300
    problems = letter_problems(CoverLetter(subject="Application", text=text), source, EN, JD_EN)
    joined = "\n".join(problems)
    assert "keep it under 300" in joined
    assert "dash" in joined
    assert "seamless" in joined
    assert "0.15" in joined


def test_german_letter_needs_sie(source: FactSource) -> None:
    text = (
        "Hallo Team,\n\nich freue mich, dir meine Bewerbung zu senden. Ich habe Whisper-Small "
        "auf 0,23 WER angepasst und arbeite gern mit Ihnen und deinem Team an Sprach-KI.\n\n"
        "Mit freundlichen Grüßen\nAlex Example"
    )
    problems = letter_problems(CoverLetter(subject="Bewerbung", text=text), source, DE)
    assert problems == ["letter: uses informal address ['deinem', 'dir']; write with formal 'Sie'"]


# ---------- real compile (needs latexmk) ----------


def _has_latexmk() -> bool:
    try:
        find_latexmk(SETTINGS.latex_bin_dir)
    except Exception:
        return False
    return True


@pytest.mark.latex
@pytest.mark.skipif(not _has_latexmk(), reason="latexmk not installed")
def test_sample_cv_compiles_to_one_page(master: TexDocument, tmp_path: Path) -> None:
    tex = prepare_job_cv(SETTINGS.master_cv_dir, tmp_path)
    apply_tailoring(master, _cv()).save(tex, protected_dir=SETTINGS.master_cv_dir)
    result = compile_cv(
        tex, latex_bin_dir=SETTINGS.latex_bin_dir, timeout_s=SETTINGS.latex_timeout_s
    )
    assert result.ok, result.errors
    assert result.pages == 1


def test_letter_may_name_the_seamless_model(source: FactSource) -> None:
    named = LETTER_EN + "\n\nI adapted SeamlessM4T v2 for speech translation at Sample University."
    problems = letter_problems(CoverLetter(subject="Application", text=named), source, EN, JD_EN)
    assert not any("avoid the word" in p for p in problems)
    opener = LETTER_EN + "\n\nSeamless teamwork matters to me."
    problems = letter_problems(CoverLetter(subject="Application", text=opener), source, EN, JD_EN)
    assert any("avoid the word 'Seamless'" in p for p in problems)
