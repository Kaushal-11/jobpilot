"""Files for the job detail view: the tailored CV, its source and the text drafts.

Only plain file names inside the job's own output folder are served, so a request can
never reach another folder. The master CV preview is compiled once from a copy of the
master files (they are never touched) and cached until a master file changes.
"""

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import FileResponse

from app.agent.tailor_run import content_file_for
from app.api.deps import JobDep
from app.config import get_settings
from app.models import Language
from app.tools.latex.compile import (
    CompileResult,
    compile_cv,
    prepare_job_cv,
)

router = APIRouter(tags=["files"])

SERVED_SUFFIXES = {".pdf": "application/pdf", ".tex": "text/plain", ".md": "text/markdown"}
_master_lock = threading.Lock()


def safe_file(folder: Path, name: str) -> Path | None:
    """`folder/name` if `name` is a plain served file name that exists there."""
    if not name or name != Path(name).name or name.startswith("."):
        return None
    if Path(name).suffix.lower() not in SERVED_SUFFIXES:
        return None
    path = (folder / name).resolve()
    if path.parent != folder.resolve() or not path.is_file():
        return None
    return path


def _serve(path: Path) -> FileResponse:
    media = SERVED_SUFFIXES[path.suffix.lower()]
    if media.startswith("text/"):
        media += "; charset=utf-8"
    return FileResponse(
        path, media_type=media, filename=path.name, content_disposition_type="inline"
    )


@router.get("/jobs/{job_id}/files")
def list_files(job: JobDep) -> list[str]:
    if not job.output_dir or not Path(job.output_dir).is_dir():
        return []
    folder = Path(job.output_dir)
    return sorted(p.name for p in folder.iterdir() if safe_file(folder, p.name))


@router.get("/jobs/{job_id}/files/{name}")
def get_file(job: JobDep, name: str) -> FileResponse:
    path = safe_file(Path(job.output_dir), name) if job.output_dir else None
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No file '{name}' for this job.")
    return _serve(path)


def master_preview(
    lang: Literal["en", "de"], *, compile_fn: Callable[..., CompileResult] = compile_cv
) -> Path:
    settings = get_settings()
    content = content_file_for(Language.DE if lang == "de" else Language.EN)
    master = settings.master_cv_dir
    folder = settings.db_path.parent / "master_preview" / lang
    pdf = folder / Path(content).with_suffix(".pdf")
    newest = max(p.stat().st_mtime for p in master.iterdir() if p.is_file())
    with _master_lock:
        if pdf.is_file() and pdf.stat().st_mtime >= newest:
            return pdf
        tex = prepare_job_cv(master, folder, content)
        result = compile_fn(tex, latex_bin_dir=settings.latex_bin_dir)
        if not result.ok or result.pdf_path is None:
            raise RuntimeError("The master CV did not compile.")
        return result.pdf_path


@router.get("/cv/master.pdf")
def master_pdf(lang: Annotated[Literal["en", "de"], Query()] = "en") -> FileResponse:
    try:
        return _serve(master_preview(lang))
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
