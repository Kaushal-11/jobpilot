from app.tools.latex.rules import Severity, check_resume, project_kind
from tests.latex_fixtures import compliant_cv, master_doc


def _summary(doc_violations: list) -> set[tuple[str, str]]:  # type: ignore[type-arg]
    return {(v.rule, v.location) for v in doc_violations}


def test_master_cv_violations_are_found() -> None:
    violations = check_resume(master_doc())
    errors = _summary([v for v in violations if v.severity is Severity.ERROR])
    assert errors == {
        ("placeholder", "project 'AgentOps Gateway: Monitored MCP Agent Service'"),
        # Slot 2 (InterviewKit, by position) needs 40-50 words.
        ("word-limit", "project 'InterviewKit AI-Based Interview System'"),
        ("has-number", "project 'InterviewKit AI-Based Interview System', bullet 1"),
        ("has-number", "experience 'Research Intern', bullet 1"),
        ("has-number", "experience 'Research Intern', bullet 2"),
    }
    warnings = [v for v in violations if v.severity is Severity.WARNING]
    assert {v.rule for v in warnings} == {"word-limit"}


def test_compliant_cv_passes_every_rule() -> None:
    assert check_resume(compliant_cv()) == []


def test_project_kinds() -> None:
    kinds = [project_kind(p) for p in master_doc().projects]
    assert kinds == ["placeholder", "project", "project"]


def test_repeated_verb() -> None:
    doc = compliant_cv().with_experience(3, bullets=["Built 2000+ logs.", "Shipped 2 APIs."])
    violations = check_resume(doc)
    assert [v.rule for v in violations] == ["unique-verb"]
    assert "built" in violations[0].message


def test_number_inside_a_name_does_not_count() -> None:
    doc = compliant_cv().with_experience(
        3, bullets=["Analyzed AI4Bharat and F5-TTS logs.", "Shipped 2 APIs."]
    )
    assert [v.rule for v in check_resume(doc)] == ["has-number"]


def test_jd_project_rules() -> None:
    doc = master_doc().with_project(
        0, name="Speech Search Engine,", bullets=["Indexed 10 hours of audio."]
    )
    from tests.latex_fixtures import INTERVIEWKIT_BULLETS, LAB_BULLETS, MEDIBOT_BULLETS

    doc = doc.with_project(1, bullets=INTERVIEWKIT_BULLETS).with_project(2, bullets=MEDIBOT_BULLETS)
    doc = doc.with_experience(2, bullets=LAB_BULLETS)
    messages = [v.message for v in check_resume(doc)]
    assert "5 words in bullets; must be 50-60." in messages
    assert "Has 1 bullets; needs 2." in messages


def test_limits_follow_the_slot_position() -> None:
    """Removing slot 1 moves MediBot up into slot 1, which needs 50-60 words."""
    doc = compliant_cv().without_project(0)
    messages = [v.message for v in check_resume(doc)]
    assert any("must be 50-60" in m for m in messages)


def test_writing_rules() -> None:
    doc = compliant_cv().with_experience(
        3,
        tech="Flask — Gymnasium",
        bullets=[
            "Leveraged 2000+ logs for a robust model.",
            "Shipped 2 APIs with README and documentation.",
        ],
    )
    rules = [v.rule for v in check_resume(doc)]
    assert rules.count("no-dashes") == 1
    assert rules.count("stock-words") == 2
    assert rules.count("technical-only") == 1


def test_seamless_model_name_is_allowed_but_not_as_opener() -> None:
    ok = compliant_cv()  # language-lab bullet 2 mentions "Seamless models"
    assert check_resume(ok) == []
    bad = ok.with_experience(3, bullets=["Seamless rollout of 2 APIs.", "Shipped 3 models."])
    assert any(v.rule == "stock-words" for v in check_resume(bad))


def test_seamless_model_name_may_open_a_tech_line() -> None:
    cv = compliant_cv().with_experience(3, tech="SeamlessM4T v2, PyTorch, Fairseq")
    assert not [v for v in check_resume(cv) if v.rule == "stock-words"]
    lower = compliant_cv().with_experience(3, tech="seamless integration, PyTorch")
    assert any(v.rule == "stock-words" for v in check_resume(lower))
