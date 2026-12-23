"""CV editor: fields and round trip, live checks, rewrite and chat, versions, the API."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

import app.llm.claude as claude_mod
from app.agent.cv_context import CvContext, fact_catalog
from app.agent.gap import StoredGapReport
from app.agent.tailor import build_fact_source
from app.api.cv import cv_editor_deps
from app.config import Settings
from app.cveditor.assist import (
    AssistContext,
    ChatInputs,
    ChatReply,
    ProposedEdit,
    RewriteInputs,
    RewriteOption,
    RewriteOptions,
    build_chat_prompt,
    build_rewrite_prompt,
    chat_reply,
    field_rules,
    proposal_problems,
    rewrite_field,
)
from app.cveditor.checks import CheckContext, check_draft, check_fields
from app.cveditor.fields import (
    apply_content,
    field_label,
    get_field,
    read_content,
    set_field,
    to_editable,
)
from app.cveditor.service import CvEditorDeps
from app.llm.claude import ClaudeOutputInvalid, ClaudeUsageLimit
from app.main import create_app
from app.models import CvMessage, CvVersion, Job, JobCreate, JobEvent, Language
from app.services.jobs import create_job
from app.tools.facts import load_facts
from app.tools.latex.compile import FORMAT_FILE, PHOTO_FILE, CompileResult
from app.tools.latex.texdoc import TexDocument, TexEditError
from tests.claude_fakes import FakeClaude, cli_json
from tests.conftest import override_all
from tests.jd_samples import EXTRACT_EN, GAP_EN
from tests.latex_fixtures import MASTER_DIR, MASTER_TEX, compliant_cv, master_doc

FACTS_PATH = MASTER_DIR.parent / "facts.yaml"


@pytest.fixture(scope="module")
def context() -> CvContext:
    return CvContext(facts=load_facts(FACTS_PATH), cv_text="")


@pytest.fixture(scope="module")
def ctx(context: CvContext) -> CheckContext:
    master = master_doc()
    gap = StoredGapReport.model_validate({**GAP_EN, "match_score": 77})
    source = build_fact_source(fact_catalog(context.facts), context, master, gap)
    return CheckContext(master=master, source=source, language=Language.EN)


def _assist(ctx: CheckContext, context: CvContext, doc: TexDocument | None = None) -> AssistContext:
    return AssistContext(
        role="ML Engineer",
        company="Lumora",
        language=Language.EN,
        jd_skills=("PyTorch", "ASR"),
        facts=tuple(fact_catalog(context.facts)),
        tools=ctx.source.tools,
        roles=ctx.source.roles,
        content=read_content(doc or compliant_cv()),
    )


# ---------- fields ----------


@pytest.mark.parametrize("name", ["Alex_Example_CV.tex", "Alex_Example_Lebenslauf.tex"])
def test_reading_and_writing_back_changes_nothing(name: str) -> None:
    doc = TexDocument.from_file(MASTER_DIR / name)
    assert apply_content(doc, read_content(doc)).source == doc.source


def test_editable_text_shows_highlights_and_plain_symbols() -> None:
    assert to_editable(r"Cut WER to \highlight{0.23}, at 93\% \& more") == (
        "Cut WER to **0.23**, at 93% & more"
    )
    assert to_editable(r"(\highlight{RAG}) search") == "(**RAG**) search"
    # A highlighted percentage must not cut off the rest of the line.
    assert to_editable(r"tone at \highlight{73\%} accuracy, 5 users") == (
        "tone at **73%** accuracy, 5 users"
    )
    assert to_editable(r"at \highlight{73\%}") == "at **73%**"


def test_one_edited_bullet_changes_only_that_bullet() -> None:
    doc = compliant_cv()
    content = read_content(doc)
    content = set_field(content, "project.0.bullet.0", "Built **RAG** search at 93% & 5 users")
    out = apply_content(doc, content)
    assert out.projects[0].bullets is not None
    assert out.projects[0].bullets.items[0].text == (
        r"Built \highlight{RAG} search at 93\% \& 5 users"
    )
    before, after = doc.source.splitlines(), out.source.splitlines()
    assert sum(1 for a, b in zip(before, after, strict=True) if a != b) == 1


def test_projects_can_change_and_languages_cannot() -> None:
    doc = compliant_cv()
    content = read_content(doc)
    assert content.projects[0].kind == "project"
    renamed = content.model_copy(deep=True)
    renamed.projects[0].name = "InterviewKit 2"
    assert apply_content(doc, renamed).projects[0].title == "InterviewKit 2"
    assert get_field(content, "project.0.name") == "InterviewKit AI-Based Interview System"
    dropped = content.model_copy(deep=True)
    dropped.projects[0].removed = True
    assert [p.title for p in apply_content(doc, dropped).projects] == [
        "MediBot Personalized Medical Chatbot"
    ]
    languages = content.model_copy(deep=True)
    languages.skills[-1].items = "English, German (C2)"
    with pytest.raises(TexEditError, match="personal detail"):
        apply_content(doc, languages)
    with pytest.raises(KeyError):
        set_field(content, f"skill.{len(content.skills) - 1}", "x")


def test_slot_one_can_be_removed() -> None:
    doc = master_doc()
    content = read_content(doc)
    content.projects[0].removed = True
    out = apply_content(doc, content)
    assert [p.title for p in out.projects] == [p.title for p in doc.projects[1:]]


def test_field_labels() -> None:
    content = read_content(compliant_cv())
    assert field_label(content, "project.0.bullet.1") == "InterviewKit, bullet 2"
    assert field_label(content, "role") == "Role line"
    assert field_label(content, "experience.0.tech").endswith("tech line")


# ---------- checks ----------


def test_field_checks(ctx: CheckContext) -> None:
    content = read_content(compliant_cv())
    content = set_field(content, "project.0.bullet.0", "Built a robust parser for 99 resumes")
    content = set_field(content, "project.0.bullet.1", "Built a demo app")
    content = set_field(content, "project.0.tech", "Python, Kubernetes")
    fields = check_fields(content, ctx)

    first = {i.rule for i in fields["project.0.bullet.0"].issues}
    assert {"unique-verb", "stock-words", "fact"} <= first
    second = {i.rule for i in fields["project.0.bullet.1"].issues}
    assert {"unique-verb", "has-number"} <= second
    assert fields["project.0.bullet.0"].verb == "built"
    tech = fields["project.0.tech"].issues
    assert tech and tech[0].severity == "warning" and "Kubernetes" in tech[0].message
    assert all(i.rule != "fact" for i in fields["experience.0.bullet.1"].issues)


def test_draft_checks_find_the_placeholder_and_count_words(ctx: CheckContext) -> None:
    doc = master_doc()
    report = check_draft(doc, read_content(doc), ctx)
    assert any("placeholder" in p for p in report.problems)
    # InterviewKit sits in slot 2 of the master (after the placeholder): 40-50 words.
    interviewkit = next(p for p in report.projects if p.index == 1)
    assert (interviewkit.low, interviewkit.high) == (40, 50) and interviewkit.words > 0
    assert not report.ok

    good = compliant_cv()
    assert check_draft(good, read_content(good), ctx).problems == []


def test_removing_a_project_moves_the_next_one_up(ctx: CheckContext) -> None:
    doc = compliant_cv()
    content = read_content(doc)
    content.projects[0].removed = True
    report = check_draft(doc, content, ctx)
    # MediBot moves into slot 1, which needs 50-60 words.
    assert [(p.index, p.low, p.high) for p in report.projects] == [(1, 50, 60)]
    assert any("must be 50-60" in p for p in report.problems)


def test_draft_that_cannot_be_written_is_a_problem(ctx: CheckContext) -> None:
    doc = compliant_cv()
    content = read_content(doc)
    content.skills[0].label = "Renamed"
    report = check_draft(doc, content, ctx)
    assert any("Skill categories stay" in p for p in report.problems)


# ---------- rewrite and chat ----------


def test_field_rules_give_the_word_budget_and_taken_verbs(context: CvContext) -> None:
    content = read_content(compliant_cv())
    rule = field_rules(content, "project.0.bullet.0")
    assert "50-60 words" in rule and "taken:" in rule
    assert "skill category" in field_rules(content, "skill.0")


def test_proposals_must_be_backed(ctx: CheckContext, context: CvContext) -> None:
    assist = _assist(ctx, context)
    current = read_content(compliant_cv())
    bullet = get_field(current, "experience.0.bullet.1")
    # A number from the current CV line counts, when that line is cited.
    assert (
        proposal_problems("experience.0.bullet.1", bullet, ["cv:experience.0.bullet.1"], assist)
        == []
    )
    assert proposal_problems("experience.0.bullet.1", "Cut WER by 77%", [], assist)
    assert proposal_problems("role", r"AI \textbf{Engineer}", [], assist)
    assert proposal_problems("project.0.tech", "Python, Kubernetes", [], assist)
    assert proposal_problems("project.0.tech", "Python, PyTorch", [], assist) == []


@pytest.fixture
def fake_claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeClaude:
    settings = Settings(claude_bin="claude-test-bin", claude_workdir=tmp_path / "work")
    monkeypatch.setattr(claude_mod, "get_settings", lambda: settings)
    fake = FakeClaude([])
    monkeypatch.setattr(claude_mod, "_subprocess_runner", fake)
    return fake


def test_rewrite_drops_unbacked_options(
    fake_claude: FakeClaude, ctx: CheckContext, context: CvContext
) -> None:
    key = "experience.0.bullet.1"
    current = get_field(read_content(compliant_cv()), key)
    fake_claude.outputs = [
        cli_json(
            json.dumps(
                {
                    "options": [
                        {"text": current.replace("Tuned", "Adapted"), "evidence": [f"cv:{key}"]},
                        {"text": "Cut WER by 77% on 3 sets", "evidence": []},
                    ]
                }
            )
        )
    ]
    inputs = RewriteInputs(_assist(ctx, context), key, "shorter")
    out = rewrite_field(inputs)
    assert len(out.options) == 1 and out.options[0].text.startswith("Adapted")
    prompt = fake_claude.calls[0]["stdin"]
    assert "shorter" in prompt and "[cv:experience.0.bullet.1]" in prompt


def test_rewrite_retries_when_every_option_fails(
    fake_claude: FakeClaude, ctx: CheckContext, context: CvContext
) -> None:
    bad = cli_json(json.dumps({"options": [{"text": "Cut WER by 77%", "evidence": []}]}))
    fake_claude.outputs = [bad, bad]
    with pytest.raises(ClaudeOutputInvalid):
        rewrite_field(RewriteInputs(_assist(ctx, context), "experience.0.bullet.1", ""))
    assert len(fake_claude.calls) == 2


def test_chat_refuses_locked_fields(
    fake_claude: FakeClaude, ctx: CheckContext, context: CvContext
) -> None:
    languages = f"skill.{len(read_content(compliant_cv()).skills) - 1}"
    locked = {"reply": "Done.", "edits": [{"field": languages, "text": "German (C2)"}]}
    good = {
        "reply": "Moved PyTorch first.",
        "edits": [{"field": "project.0.tech", "text": "PyTorch, NLP"}],
    }
    fake_claude.outputs = [cli_json(json.dumps(locked)), cli_json(json.dumps(good))]
    reply = chat_reply(ChatInputs(_assist(ctx, context), (("user", "hi"),), "PyTorch first"))
    assert reply.edits[0].field == "project.0.tech"
    assert "not a field you may change" in fake_claude.calls[1]["stdin"]


def test_prompts_carry_the_fields_and_the_request(ctx: CheckContext, context: CvContext) -> None:
    assist = _assist(ctx, context)
    chat = build_chat_prompt(ChatInputs(assist, (("user", "earlier"),), "make it about RAG"))
    assert "make it about RAG" in chat and "Alex: earlier" in chat
    assert "project.0.bullet.0 = " in chat and "PyTorch, ASR" in chat
    rewrite = build_rewrite_prompt(RewriteInputs(assist, "role", ""))
    assert "Make it stronger" in rewrite and "Role line" in rewrite


# ---------- API ----------


class FakeCompile:
    def __init__(self) -> None:
        self.calls: list[Path] = []

    def __call__(self, tex_path: Path) -> CompileResult:
        self.calls.append(tex_path)
        pdf = tex_path.with_suffix(".pdf")
        pdf.write_bytes(b"%PDF-1.4 fake")
        return CompileResult(ok=True, pdf_path=pdf, pages=1, log_path=None, duration_s=0.1)


class Editor:
    """The API with a tailored job, fake LaTeX and fake Claude steps."""

    def __init__(self, client: TestClient, job_id: int, deps: CvEditorDeps, tex: Path) -> None:
        self.client = client
        self.job_id = job_id
        self.deps = deps
        self.tex = tex
        self.rewrites: list[RewriteInputs] = []
        self.chats: list[ChatInputs] = []

    def url(self, path: str = "") -> str:
        return f"/api/jobs/{self.job_id}/cv{path}"


@pytest.fixture
def editor(engine: Any, session: Session, tmp_path: Path, context: CvContext) -> Iterator[Editor]:
    job_dir = tmp_path / "out" / "7_lumora_ml"
    job_dir.mkdir(parents=True)
    for name in (FORMAT_FILE, PHOTO_FILE):
        (job_dir / name).write_bytes((MASTER_DIR / name).read_bytes())
    tex = job_dir / MASTER_TEX.name
    compliant_cv().save(tex)

    job = create_job(session, JobCreate(url="https://example.com/jobs/7"))
    job.jd_extract = EXTRACT_EN
    job.gap_report = {**GAP_EN, "match_score": 77}
    job.tailor_report = {
        "language": "en",
        "tex_path": str(tex),
        "pdf_path": None,
        "pages": 1,
        "passed": True,
        "problems": [],
        "warnings": [],
        "attempts": [],
        "fact_check": [],
        "diff": [],
    }
    session.add(job)
    session.commit()
    assert job.id is not None

    app = create_app()

    override_all(app, engine)
    holder: dict[str, Editor] = {}

    def rewrite(inputs: RewriteInputs) -> RewriteOptions:
        holder["e"].rewrites.append(inputs)
        current = get_field(inputs.ctx.content, inputs.key)
        return RewriteOptions(
            options=[RewriteOption(text=current.replace("Tuned", "Adapted"), note="new verb")]
        )

    def chat(inputs: ChatInputs) -> ChatReply:
        holder["e"].chats.append(inputs)
        return ChatReply(
            reply="PyTorch goes first.",
            edits=[ProposedEdit(field="experience.0.tech", text="PyTorch, Scipy", why="JD")],
        )

    deps = CvEditorDeps(
        master_dir=MASTER_DIR,
        load_context=lambda: context,
        compile=FakeCompile(),
        rewrite=rewrite,
        chat=chat,
        is_running=lambda job_id: False,
    )
    app.dependency_overrides[cv_editor_deps] = lambda: deps
    with TestClient(app) as client:
        holder["e"] = Editor(client, job.id, deps, tex)
        yield holder["e"]


def test_opening_records_the_agent_version(editor: Editor) -> None:
    state = editor.client.get(editor.url()).json()
    assert state["version"]["number"] == 1 and state["version"]["source"] == "agent"
    assert state["content"]["projects"][0]["kind"] == "project"
    assert state["checks"]["problems"] == []
    versions = editor.client.get(editor.url("/versions")).json()
    assert [v["number"] for v in versions] == [1]


def test_live_check_does_not_save(editor: Editor) -> None:
    content = editor.client.get(editor.url()).json()["content"]
    before = editor.tex.read_text(encoding="utf-8")
    content["experiences"][0]["bullets"][0] = "Simulated a large speech corpus"
    report = editor.client.post(editor.url("/check"), json=content).json()
    issues = report["fields"]["experience.0.bullet.0"]["issues"]
    assert any(i["rule"] == "has-number" for i in issues)
    assert editor.tex.read_text(encoding="utf-8") == before


def test_saving_writes_compiles_and_keeps_history(editor: Editor, session: Session) -> None:
    master_before = MASTER_TEX.read_bytes()
    content = editor.client.get(editor.url()).json()["content"]
    content["experiences"][0]["tech"] = "PyTorch, Scipy, Automatic Speech Recognition"
    res = editor.client.put(editor.url(), json={"content": content, "note": "PyTorch first"})
    assert res.status_code == 200, res.text
    state = res.json()
    assert state["version"]["number"] == 2 and state["version"]["source"] == "manual"
    assert state["pdf"] == "Alex_Example_CV.pdf" and state["passed"] is True
    assert "{PyTorch, Scipy, Automatic Speech Recognition}" in editor.tex.read_text(
        encoding="utf-8"
    )
    assert MASTER_TEX.read_bytes() == master_before

    job = session.get(Job, editor.job_id)
    assert job is not None
    session.refresh(job)
    report = job.tailor_report or {}
    assert report["edited"]["version"] == 2 and report["pdf_path"].endswith(".pdf")
    assert any("Experience" in d["location"] for d in report["diff"])
    assert len(report["fact_check"]) > 0
    events = session.exec(select(JobEvent).where(JobEvent.job_id == editor.job_id)).all()
    assert any(e.step == "cv_editor" and "v2" in (e.message or "") for e in events)


def test_nothing_changed_or_locked_change_is_refused(editor: Editor) -> None:
    content = editor.client.get(editor.url()).json()["content"]
    res = editor.client.put(editor.url(), json={"content": content})
    assert res.status_code == 422 and "Nothing changed" in res.json()["detail"]
    content["skills"][-1]["items"] = "German (C2)"
    res = editor.client.put(editor.url(), json={"content": content})
    assert res.status_code == 422 and "personal detail" in res.json()["detail"]


def test_not_editable_while_running_or_before_tailoring(editor: Editor, session: Session) -> None:
    editor.deps.is_running = lambda job_id: True
    res = editor.client.get(editor.url())
    assert res.status_code == 409 and "working on this job" in res.json()["detail"]
    other = create_job(session, JobCreate(url="https://example.com/jobs/8"))
    res = editor.client.get(f"/api/jobs/{other.id}/cv")
    assert res.status_code == 409 and "no tailored CV" in res.json()["detail"]


def test_rewrite_returns_checked_options(editor: Editor) -> None:
    content = editor.client.get(editor.url()).json()["content"]
    res = editor.client.post(
        editor.url("/rewrite"),
        json={"field": "experience.0.bullet.1", "instruction": "stronger verb", "content": content},
    )
    assert res.status_code == 200, res.text
    option = res.json()["options"][0]
    assert option["text"].startswith("Adapted") and option["check"]["verb"] == "adapted"
    assert editor.rewrites[0].instruction == "stronger verb"
    languages = f"skill.{len(content['skills']) - 1}"
    res = editor.client.post(editor.url("/rewrite"), json={"field": languages, "content": content})
    assert res.status_code == 422


def test_chat_keeps_the_conversation(editor: Editor, session: Session) -> None:
    content = editor.client.get(editor.url()).json()["content"]
    res = editor.client.post(
        editor.url("/chat"), json={"message": "PyTorch first", "content": content}
    )
    assert res.status_code == 200, res.text
    answer = res.json()
    assert answer["edits"][0]["status"] == "proposed"
    marked = editor.client.patch(
        editor.url(f"/chat/{answer['id']}/edits/0"), json={"status": "applied"}
    ).json()
    assert marked["edits"][0]["status"] == "applied"

    editor.client.post(editor.url("/chat"), json={"message": "and again", "content": content})
    assert editor.chats[1].history == (
        ("user", "PyTorch first"),
        ("assistant", "PyTorch goes first."),
    )
    assert len(editor.client.get(editor.url("/chat")).json()) == 4
    assert editor.client.delete(editor.url("/chat")).status_code == 204
    assert session.exec(select(CvMessage)).all() == []


def test_versions_diff_and_restore(editor: Editor) -> None:
    original = editor.tex.read_text(encoding="utf-8")
    content = editor.client.get(editor.url()).json()["content"]
    content["role"] = "Machine Learning Engineer"
    editor.client.put(editor.url(), json={"content": content})

    diff = editor.client.get(editor.url("/versions/2/diff")).json()
    assert [d["location"] for d in diff] == ["Role"]
    assert editor.client.get(editor.url("/versions/2/diff?against=master")).status_code == 200

    state = editor.client.post(editor.url("/versions/1/restore")).json()
    assert state["version"]["number"] == 3 and state["version"]["source"] == "restore"
    assert editor.tex.read_text(encoding="utf-8") == original
    assert editor.client.post(editor.url("/versions/9/restore")).status_code == 404


def test_file_changed_outside_the_editor_becomes_a_version(editor: Editor) -> None:
    editor.client.get(editor.url())
    doc = TexDocument.from_file(editor.tex).with_role("Data Scientist")
    doc.save(editor.tex)
    state = editor.client.get(editor.url()).json()
    assert (
        state["version"]["number"] == 2
        and state["version"]["note"] == "Changed outside the editor."
    )


def test_usage_limit_is_reported(editor: Editor) -> None:
    def limited(inputs: RewriteInputs) -> RewriteOptions:
        raise ClaudeUsageLimit("cv_rewrite", "limit", resets_at="5pm")

    editor.deps.rewrite = limited
    content = editor.client.get(editor.url()).json()["content"]
    res = editor.client.post(editor.url("/rewrite"), json={"field": "role", "content": content})
    assert res.status_code == 429 and "Resets 5pm" in res.json()["detail"]


def test_versions_are_stored_per_job(editor: Editor, session: Session) -> None:
    editor.client.get(editor.url())
    rows = session.exec(select(CvVersion)).all()
    assert [(r.job_id, r.number) for r in rows] == [(editor.job_id, 1)]
