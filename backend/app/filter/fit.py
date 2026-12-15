"""Claude stage of the filter: score a batch of jobs against what the user looks for.

One `claude -p` call per batch of up to BATCH_SIZE jobs, no tools. The answer must list
every job id once, in order. The user's own corrections (jobs they restored from "Filtered
out", or skipped although they were kept) are shown as examples, so the scores follow
his taste over time.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from app.filter.job_type import LABEL, JobType
from app.llm.claude import run_structured
from app.llm.prompts import load_prompt
from app.profile import get_profile

BATCH_SIZE = 8
JD_EXCERPT_CHARS = 1800
PROFILE_CHARS = 5000


@dataclass(frozen=True)
class FitJob:
    id: int
    title: str
    company: str | None
    location: str | None
    details: list[str]
    guessed_type: JobType
    years_required: int | None
    jd_text: str | None


@dataclass(frozen=True)
class Correction:
    """A filter decision the user changed."""

    title: str
    company: str | None
    fit: int | None
    kept: bool  # True: he kept a job the filter dropped; False: he dropped a kept one


@dataclass(frozen=True)
class FitRequest:
    looking_for: str
    job_types: Sequence[str]
    profile: str
    jobs: Sequence[FitJob]
    corrections: Sequence[Correction] = field(default_factory=tuple)


class JobFit(BaseModel):
    id: int
    job_type: JobType
    fit: int = Field(ge=0, le=100)
    too_senior: bool = False
    reason: str = Field(min_length=3, max_length=240)


class FitBatch(BaseModel):
    jobs: list[JobFit]


def _job_block(job: FitJob) -> str:
    lines = [
        f"### Job id {job.id}",
        f"Title: {job.title}",
        f"Company: {job.company or 'unknown'}",
        f"Location: {job.location or 'unknown'}",
        f"Rules' type guess: {LABEL[job.guessed_type]}",
    ]
    if job.details:
        lines.append(f"Listed as: {', '.join(job.details)}")
    if job.years_required:
        lines.append(f"The text asks for {job.years_required}+ years of experience.")
    excerpt = (job.jd_text or "").strip()[:JD_EXCERPT_CHARS]
    lines.append("Job text (start):\n" + (excerpt or "(not read yet; judge the title only)"))
    return "\n".join(lines)


def _examples(corrections: Sequence[Correction]) -> str:
    if not corrections:
        return ""
    lines = [
        f"## {get_profile().first_name}'s corrections to earlier decisions (follow their taste)",
        "",
    ]
    for c in corrections:
        what = "kept" if c.kept else "dropped"
        scored = f" (scored {c.fit})" if c.fit is not None else ""
        at = f" at {c.company}" if c.company else ""
        lines.append(f'- He {what} "{c.title}"{at}{scored}.')
    return "\n".join(lines)


def build_prompt(request: FitRequest) -> str:
    return load_prompt(
        "fit",
        looking_for=request.looking_for.strip(),
        job_types=", ".join(request.job_types) or "any",
        profile=request.profile.strip()[:PROFILE_CHARS],
        examples=_examples(request.corrections),
        jobs="\n\n".join(_job_block(j) for j in request.jobs),
    )


def score_batch(request: FitRequest) -> list[JobFit]:
    """Claude's verdict for each job in the request (at most BATCH_SIZE)."""
    ids = [j.id for j in request.jobs]
    if len(ids) > BATCH_SIZE:
        raise ValueError(f"at most {BATCH_SIZE} jobs per batch")

    def same_jobs(batch: FitBatch) -> None:
        got = [j.id for j in batch.jobs]
        if got != ids:
            raise ValueError(f"answer must list exactly these job ids, in this order: {ids}")

    batch = run_structured("fit", build_prompt(request), FitBatch, check=same_jobs)
    return batch.jobs
