import subprocess
from pathlib import Path
from typing import Any

import pytest

from app.tools.latex import compile as compile_mod
from app.tools.latex.compile import (
    Engine,
    LatexNotInstalledError,
    compile_cv,
    find_latexmk,
    parse_errors,
    parse_page_count,
    prepare_job_cv,
)
from tests.latex_fixtures import CONTENT_FILE, MASTER_DIR, MASTER_FILES, compliant_cv

LOG_ONE_PAGE = """This is pdfTeX, Version 3.141592653
Output written on Alex_Example_CV.pdf (1 page, 98765 bytes).
"""
# TeX wraps log lines at 79 characters, which can split the "Output written" line.
LOG_TWO_PAGES_WRAPPED = """Output written on C:/jobpilot/output/12_Acme_ML/Alex_Example_CV.
pdf (2 pages, 123456 bytes).
"""
LOG_ERROR = """./Alex_Example_CV.tex:52: Undefined control sequence.
l.52 \\item \\badmacro
! Emergency stop.
"""


@pytest.fixture
def fake_bin(tmp_path: Path) -> Path:
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "latexmk.exe").write_text("")
    return folder


def _fake_runner(log: str, returncode: int = 0, write_pdf: bool = True) -> Any:
    calls: list[list[str]] = []

    def run(command: list[str], *, cwd: Path, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        stem = Path(command[-1]).stem
        (cwd / f"{stem}.log").write_text(log, encoding="utf-8")
        if write_pdf:
            (cwd / f"{stem}.pdf").write_bytes(b"%PDF-1.5")
        return subprocess.CompletedProcess(command, returncode, "", "")

    run.calls = calls  # type: ignore[attr-defined]
    return run


def test_parse_page_count() -> None:
    assert parse_page_count(LOG_ONE_PAGE) == 1
    assert parse_page_count(LOG_TWO_PAGES_WRAPPED) == 2
    assert parse_page_count("no output line") is None


def test_parse_errors() -> None:
    errors = parse_errors(LOG_ERROR)
    assert errors[0] == "./Alex_Example_CV.tex:52: Undefined control sequence."
    assert "! Emergency stop." in errors


def test_prepare_job_cv_copies_master(tmp_path: Path) -> None:
    job = tmp_path / "output" / "1_Acme_ML"
    tex = prepare_job_cv(MASTER_DIR, job)
    assert tex == job / CONTENT_FILE
    for name in MASTER_FILES:
        assert (job / name).read_bytes() == (MASTER_DIR / name).read_bytes()
    tex.write_text("changed", encoding="utf-8")
    prepare_job_cv(MASTER_DIR, job)  # a rerun starts from the master again
    assert tex.read_bytes() == (MASTER_DIR / CONTENT_FILE).read_bytes()


def test_prepare_job_cv_refuses_master_folder() -> None:
    with pytest.raises(ValueError, match="inside the master"):
        prepare_job_cv(MASTER_DIR, MASTER_DIR / "job")


def test_compile_one_page(tmp_path: Path, fake_bin: Path) -> None:
    tex = prepare_job_cv(MASTER_DIR, tmp_path / "job")
    runner = _fake_runner(LOG_ONE_PAGE)
    result = compile_cv(tex, latex_bin_dir=fake_bin, runner=runner)
    assert result.ok and result.one_page
    assert result.pdf_path == tex.with_suffix(".pdf")
    assert result.errors == []
    command = runner.calls[0]
    assert command[0] == str(fake_bin / "latexmk.exe")
    assert "-pdf" in command and "-halt-on-error" in command


def test_compile_xelatex_flag(tmp_path: Path, fake_bin: Path) -> None:
    tex = prepare_job_cv(MASTER_DIR, tmp_path / "job")
    runner = _fake_runner(LOG_ONE_PAGE)
    compile_cv(tex, engine=Engine.XELATEX, latex_bin_dir=fake_bin, runner=runner)
    assert "-pdfxe" in runner.calls[0]


def test_compile_two_pages_is_ok_but_not_one_page(tmp_path: Path, fake_bin: Path) -> None:
    tex = prepare_job_cv(MASTER_DIR, tmp_path / "job")
    result = compile_cv(tex, latex_bin_dir=fake_bin, runner=_fake_runner(LOG_TWO_PAGES_WRAPPED))
    assert result.ok and result.pages == 2 and not result.one_page


def test_compile_failure_reports_errors(tmp_path: Path, fake_bin: Path) -> None:
    tex = prepare_job_cv(MASTER_DIR, tmp_path / "job")
    tex.with_suffix(".pdf").write_bytes(b"stale")  # left over from an earlier run
    runner = _fake_runner(LOG_ERROR, returncode=12, write_pdf=False)
    result = compile_cv(tex, latex_bin_dir=fake_bin, runner=runner)
    assert not result.ok
    assert result.pdf_path is None
    assert "Undefined control sequence" in result.errors[0]


def test_compile_timeout(tmp_path: Path, fake_bin: Path) -> None:
    tex = prepare_job_cv(MASTER_DIR, tmp_path / "job")

    def slow(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    result = compile_cv(tex, timeout_s=5, latex_bin_dir=fake_bin, runner=slow)
    assert not result.ok
    assert result.errors == ["latexmk timed out after 5 s."]


def test_latexmk_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("shutil.which", lambda _name: None)
    monkeypatch.setattr(compile_mod, "_EXTRA_BIN_DIRS", ())
    with pytest.raises(LatexNotInstalledError, match="MiKTeX"):
        find_latexmk(tmp_path)


def _latexmk_available() -> bool:
    try:
        find_latexmk()
    except LatexNotInstalledError:
        return False
    return True


@pytest.mark.latex
@pytest.mark.skipif(not _latexmk_available(), reason="latexmk not installed")
def test_real_compile_master_and_tailored_fit_one_page(tmp_path: Path) -> None:
    master_tex = prepare_job_cv(MASTER_DIR, tmp_path / "master")
    master_result = compile_cv(master_tex)
    assert master_result.ok, master_result.errors
    assert master_result.one_page

    tailored_tex = prepare_job_cv(MASTER_DIR, tmp_path / "tailored")
    compliant_cv().save(tailored_tex)
    tailored_result = compile_cv(tailored_tex)
    assert tailored_result.ok, tailored_result.errors
    assert tailored_result.one_page
