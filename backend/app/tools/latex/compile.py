"""Copying the master CV into a job folder and compiling it with latexmk."""

import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from app.profile import get_profile

# The content .tex file names come from cv/profile.yaml (`cv_file`, `cv_file_de`).
FORMAT_FILE = "cv-format.tex"
PHOTO_FILE = "photo.png"
SUPPORT_FILES: tuple[str, ...] = (FORMAT_FILE, PHOTO_FILE)

# Default per-user and system-wide MiKTeX and Strawberry Perl folders on Windows.
_EXTRA_BIN_DIRS: tuple[Path, ...] = tuple(
    Path(p)
    for p in (
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\MiKTeX\miktex\bin\x64"),
        os.path.expandvars(r"%ProgramFiles%\MiKTeX\miktex\bin\x64"),
        r"C:\Strawberry\perl\bin",
        r"C:\Strawberry\c\bin",
    )
)

Runner = Callable[..., "subprocess.CompletedProcess[Any]"]


class Engine(StrEnum):
    PDFLATEX = "pdflatex"
    XELATEX = "xelatex"


class LatexNotInstalledError(RuntimeError):
    pass


@dataclass
class CompileResult:
    ok: bool
    pdf_path: Path | None
    pages: int | None
    log_path: Path | None
    duration_s: float
    errors: list[str] = field(default_factory=list)

    @property
    def one_page(self) -> bool:
        return self.ok and self.pages == 1


def prepare_job_cv(master_dir: Path, job_dir: Path, content_file: str | None = None) -> Path:
    """Copy the content file, format file and photo into job_dir; return the .tex path.

    Existing copies are overwritten, so a rerun always starts from the master. The
    content file defaults to the profile's English CV.
    """
    content_file = content_file or get_profile().cv_file
    if job_dir.resolve().is_relative_to(master_dir.resolve()):
        raise ValueError("The job folder must not be inside the master CV folder.")
    job_dir.mkdir(parents=True, exist_ok=True)
    for name in (content_file, *SUPPORT_FILES):
        source = master_dir / name
        if not source.is_file():
            raise FileNotFoundError(f"Master file missing: {source}")
        shutil.copy2(source, job_dir / name)
    return job_dir / content_file


def _search_dirs(latex_bin_dir: Path | None) -> list[Path]:
    dirs = [latex_bin_dir] if latex_bin_dir else []
    return dirs + [d for d in _EXTRA_BIN_DIRS if d.is_dir()]


def find_latexmk(latex_bin_dir: Path | None = None) -> Path:
    """Find latexmk on PATH or in the usual MiKTeX folders."""
    if latex_bin_dir and (latex_bin_dir / "latexmk.exe").is_file():
        return latex_bin_dir / "latexmk.exe"
    on_path = shutil.which("latexmk")
    if on_path:
        return Path(on_path)
    for folder in _search_dirs(latex_bin_dir):
        for name in ("latexmk.exe", "latexmk"):
            if (folder / name).is_file():
                return folder / name
    raise LatexNotInstalledError(
        "latexmk was not found. Install MiKTeX and Strawberry Perl, or set "
        "JOBPILOT_LATEX_BIN_DIR in .env."
    )


def _env_with_tools(latex_bin_dir: Path | None) -> dict[str, str]:
    """PATH with the TeX and Perl folders first, since latexmk calls both.

    Entries that are not folders are dropped: MiKTeX aborts if PATH contains a file.
    """
    env = dict(os.environ)
    entries = [str(d) for d in _search_dirs(latex_bin_dir)]
    entries += [p for p in env.get("PATH", "").split(os.pathsep) if p and Path(p).is_dir()]
    env["PATH"] = os.pathsep.join(dict.fromkeys(entries))
    return env


_PAGES = re.compile(r"Output written on .*?\((\d+)\s+pages?", re.DOTALL)
_FILE_LINE_ERROR = re.compile(r"^.*?:\d+: .+$", re.MULTILINE)


def parse_page_count(log_text: str) -> int | None:
    """Page count from the TeX log's 'Output written on X.pdf (N pages, ...)' line."""
    matches = _PAGES.findall(log_text)
    return int(matches[-1]) if matches else None


def parse_errors(log_text: str, limit: int = 8) -> list[str]:
    errors: list[str] = []
    for line in log_text.splitlines():
        stripped = line.strip()
        if (stripped.startswith("! ") or _FILE_LINE_ERROR.match(stripped)) and (
            stripped not in errors
        ):
            errors.append(stripped)
        if len(errors) >= limit:
            break
    return errors


def latexmk_command(latexmk: Path, tex_name: str, engine: Engine) -> list[str]:
    engine_flag = "-pdf" if engine is Engine.PDFLATEX else "-pdfxe"
    return [
        str(latexmk),
        engine_flag,
        "-interaction=nonstopmode",
        "-halt-on-error",
        "-file-line-error",
        tex_name,
    ]


def compile_cv(
    tex_path: Path,
    *,
    engine: Engine = Engine.PDFLATEX,
    timeout_s: int = 180,
    latex_bin_dir: Path | None = None,
    runner: Runner = subprocess.run,
) -> CompileResult:
    """Compile tex_path in its own folder. Never raises for LaTeX errors; see .errors."""
    latexmk = find_latexmk(latex_bin_dir)
    workdir = tex_path.parent
    log_path = workdir / f"{tex_path.stem}.log"
    pdf_path = workdir / f"{tex_path.stem}.pdf"
    # Remove outputs of an earlier run so a failed compile can't report a stale PDF.
    for stale in (pdf_path, log_path):
        stale.unlink(missing_ok=True)
    command: Sequence[str] = latexmk_command(latexmk, tex_path.name, engine)

    started = time.monotonic()
    try:
        process = runner(
            command,
            cwd=workdir,
            env=_env_with_tools(latex_bin_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return CompileResult(
            ok=False,
            pdf_path=None,
            pages=None,
            log_path=log_path if log_path.exists() else None,
            duration_s=time.monotonic() - started,
            errors=[f"latexmk timed out after {timeout_s} s."],
        )
    duration = time.monotonic() - started

    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    pages = parse_page_count(log_text)
    ok = process.returncode == 0 and pdf_path.exists() and pages is not None
    errors = [] if ok else parse_errors(log_text) or _tail(process.stdout, process.stderr)
    return CompileResult(
        ok=ok,
        pdf_path=pdf_path if pdf_path.exists() else None,
        pages=pages,
        log_path=log_path if log_path.exists() else None,
        duration_s=duration,
        errors=errors,
    )


def _tail(stdout: str | None, stderr: str | None, lines: int = 8) -> list[str]:
    text = "\n".join(part for part in (stderr, stdout) if part)
    tail = [line for line in text.strip().splitlines() if line.strip()][-lines:]
    return tail or ["latexmk failed without output."]
