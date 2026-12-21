# ruff: noqa: E501  (report tables and headers read better on one line)
"""Run the evaluation set through the real agent steps and write a report.

For every JD in eval/jds/: extract, gap analysis (no answers from the user, the strictest
case), tailoring with fact check and compile, and a cover letter. Contacts and drafts are
not run, so no Hunter credits are used and nothing reaches Gmail.

Each JD costs about 4 to 8 `claude -p` calls on the Pro plan. Results are saved per JD, so
a run stopped by the usage limit continues where it stopped:

    jp_env\\Scripts\\python eval\\run.py                # new run
    jp_env\\Scripts\\python eval\\run.py --resume <id>  # continue a run
    jp_env\\Scripts\\python eval\\run.py --report <id>  # only rebuild the report
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "eval"))

from scoring import pct, score_extract, score_gaps, score_tailor  # noqa: E402

from app.agent.cover_letter import (  # noqa: E402
    CoverInputs,
    letter_problems,
    to_markdown,
    write_cover_letter,
)
from app.agent.cv_context import cv_plain_text, fact_catalog, load_cv_context  # noqa: E402
from app.agent.extract import extract_job  # noqa: E402
from app.agent.gap import GapInputs, analyze_gaps, finalize  # noqa: E402
from app.agent.nodes import _compile_with_settings  # noqa: E402
from app.agent.schemas import JobExtract  # noqa: E402
from app.agent.tailor import TailorInputs, build_fact_source, tailor_cv  # noqa: E402
from app.agent.tailor_run import content_file_for, run_tailoring  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.llm.claude import ClaudeError, ClaudeUsageLimit  # noqa: E402
from app.tools.latex.texdoc import TexDocument  # noqa: E402

JDS = ROOT / "eval" / "jds"
RUNS = ROOT / "eval" / "runs"
EXPECTED = ROOT / "eval" / "expected.yaml"


def jd_body(path: Path) -> str:
    """The JD as a careers page shows it: title and location first, then the text."""
    text = path.read_text(encoding="utf-8")
    header: dict[str, str] = {}
    if text.startswith("<!--"):
        end = text.index("-->")
        for line in text[4:end].splitlines():
            key, _, value = line.strip().partition(":")
            header[key.strip()] = value.strip()
        text = text[end + 3 :]
    top = [header.get("title", ""), header.get("location", "")]
    return "\n".join([*(t for t in top if t), "", text.strip()]).strip()


def timed(times: dict[str, float], step: str, fn: Any, *args: Any) -> Any:
    start = time.perf_counter()
    try:
        return fn(*args)
    finally:
        times[step] = round(time.perf_counter() - start, 1)


def run_one(path: Path, out: Path) -> dict[str, Any]:
    settings = get_settings()
    times: dict[str, float] = {}
    result: dict[str, Any] = {"jd": path.stem, "times_s": times}
    jd = jd_body(path)

    extract: JobExtract = timed(times, "extract", extract_job, jd)
    result["extract"] = extract.model_dump(mode="json")

    context = load_cv_context()
    gap_inputs = GapInputs(jd_text=jd, extract=extract, context=context, answers=())
    gap = finalize(timed(times, "gap_analysis", analyze_gaps, gap_inputs), context)
    result["gap"] = gap.model_dump(mode="json")

    language = extract.language
    master = TexDocument.from_file(settings.master_cv_dir / content_file_for(language))
    slot1 = next((p for p in context.projects if p.id == gap.slot1.project_id), None)
    tailor_inputs = TailorInputs(
        language=language,
        jd_text=jd,
        extract=extract,
        gap=gap,
        context=context,
        answers=(),
        master=master,
        slot1_project=slot1,
    )
    job_dir = out / path.stem
    tailored = timed(
        times,
        "tailor",
        lambda i: run_tailoring(
            i,
            master_dir=settings.master_cv_dir,
            job_dir=job_dir,
            tailor=tailor_cv,
            compile_fn=_compile_with_settings,
        ),
        tailor_inputs,
    )
    result["tailor"] = tailored.report(master, language)

    # Always write a letter, even when the JD does not ask for one, to test the writing rules.
    catalog = tuple(fact_catalog(context.facts, ()))
    source = build_fact_source(catalog, context, master, gap)
    cover_inputs = CoverInputs(
        language=language,
        jd_text=jd,
        extract=extract,
        gap_summary=gap.summary,
        cv_text=cv_plain_text(tailored.doc),
        catalog=catalog,
        source=source,
    )
    try:
        letter = timed(times, "cover_letter", write_cover_letter, cover_inputs)
    except ClaudeUsageLimit:
        raise
    except ClaudeError as exc:
        result["cover_letter"] = {"error": str(exc)[:500]}
    else:
        (job_dir / "cover_letter.md").write_text(to_markdown(letter), encoding="utf-8")
        result["cover_letter"] = {
            "words": len(letter.text.split()),
            "problems": letter_problems(letter, source, language, jd),
        }
    return result


# ---------- report ----------


def build_report(run_dir: Path) -> str:
    expected = yaml.safe_load(EXPECTED.read_text(encoding="utf-8"))
    rows, lines = [], []
    totals = {
        "jds": 0,
        "fields": 0,
        "fields_ok": 0,
        "skills": 0,
        "skills_ok": 0,
        "gaps": 0,
        "gaps_flagged": 0,
        "honesty_fail": 0,
        "first_pass": 0,
        "passed": 0,
        "one_page": 0,
        "bullets": 0,
        "bullets_ok": 0,
        "letters": 0,
        "letters_ok": 0,
        "errors": 0,
    }
    step_times: dict[str, list[float]] = {}
    kinds: dict[str, int] = {}
    for file in sorted(run_dir.glob("*.json")):
        r = json.loads(file.read_text(encoding="utf-8"))
        exp = expected["jds"].get(r["jd"], {})
        if "error" in r:
            totals["errors"] += 1
            rows.append(f"| {r['jd'][:40]} | error: {r['error'][:80]} | | | | |")
            continue
        totals["jds"] += 1
        ex = score_extract(r["extract"], exp)
        gp = score_gaps(r["gap"]["skills"], exp.get("expected_gaps") or [])
        tl = score_tailor(r["tailor"])
        totals["fields"] += len(ex.checks)
        totals["fields_ok"] += ex.fields_correct
        totals["skills"] += ex.skills_expected
        totals["skills_ok"] += ex.skills_found
        totals["gaps"] += gp.gaps_expected
        totals["gaps_flagged"] += gp.flagged
        totals["honesty_fail"] += len(gp.wrongly_matched)
        totals["first_pass"] += tl.first_pass
        totals["passed"] += tl.passed
        totals["one_page"] += tl.one_page
        totals["bullets"] += tl.bullets
        totals["bullets_ok"] += tl.bullets_ok
        for k, v in tl.problem_kinds.items():
            kinds[k] = kinds.get(k, 0) + v
        letter = r.get("cover_letter") or {}
        if "problems" in letter:
            totals["letters"] += 1
            totals["letters_ok"] += not letter["problems"]
        for step, secs in r["times_s"].items():
            step_times.setdefault(step, []).append(secs)
        wrong = [k for k, ok in ex.checks.items() if not ok]
        rows.append(
            f"| {r['jd'][:44]} | {ex.fields_correct}/{len(ex.checks)}"
            f"{' (' + ', '.join(wrong) + ')' if wrong else ''} | "
            f"{ex.skills_found}/{ex.skills_expected} | "
            f"{gp.flagged}/{gp.gaps_expected}{' ⚠ ' + ', '.join(gp.wrongly_matched) if gp.wrongly_matched else ''} | "
            f"{r['gap']['match_score']} | "
            f"{'pass' if tl.passed else 'FAIL'} in {tl.attempts}, {r['tailor']['pages']} p | "
            f"{tl.bullets_ok}/{tl.bullets} | "
            f"{'ok' if letter.get('problems') == [] else ('n/a' if 'problems' not in letter else str(len(letter['problems'])) + ' issues')} |"
        )

    t = totals
    lines += [
        f"# Evaluation run {run_dir.name}",
        "",
        f"{t['jds']} JDs scored, {t['errors']} failed to run. Expected values: "
        f"`eval/expected.yaml` (status: {expected.get('status')}).",
        "",
        "## Summary",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| Extraction fields correct | {t['fields_ok']}/{t['fields']} ({pct(t['fields_ok'], t['fields'])}) |",
        f"| Key required skills found | {t['skills_ok']}/{t['skills']} ({pct(t['skills_ok'], t['skills'])}) |",
        f"| Known gaps flagged as missing or partial | {t['gaps_flagged']}/{t['gaps']} ({pct(t['gaps_flagged'], t['gaps'])}) |",
        f"| Gaps wrongly claimed as matched | {t['honesty_fail']} |",
        f"| CV passed all checks on the first attempt | {t['first_pass']}/{t['jds']} ({pct(t['first_pass'], t['jds'])}) |",
        f"| CV passed all checks after retries | {t['passed']}/{t['jds']} ({pct(t['passed'], t['jds'])}) |",
        f"| CV fits one page | {t['one_page']}/{t['jds']} |",
        f"| Bullets passing the fact check | {t['bullets_ok']}/{t['bullets']} ({pct(t['bullets_ok'], t['bullets'])}) |",
        f"| Cover letters with no rule problems | {t['letters_ok']}/{t['letters']} |",
        "",
        "Remaining problems after retries, by kind: "
        + (", ".join(f"{k} {v}" for k, v in sorted(kinds.items())) or "none")
        + ".",
        "",
        "Median seconds per step: "
        + ", ".join(f"{s} {sorted(v)[len(v) // 2]:.0f}" for s, v in step_times.items())
        + ".",
        "",
        "## Per JD",
        "",
        "| JD | Extract fields | Skills found | Gaps flagged | Match | Tailoring | Facts ok | Letter |",
        "|---|---|---|---|---|---|---|---|",
        *rows,
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--resume")
    parser.add_argument("--report")
    parser.add_argument("--only", help="run only JDs whose name contains this")
    args = parser.parse_args()

    run_id = args.report or args.resume or time.strftime("%Y%m%d-%H%M")
    run_dir = RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    if not args.report:
        for path in sorted(JDS.glob("*.md")):
            if args.only and args.only not in path.stem:
                continue
            done = run_dir / f"{path.stem}.json"
            if done.exists():
                continue
            print(f"[{time.strftime('%H:%M:%S')}] {path.stem}", flush=True)
            try:
                result = run_one(path, run_dir)
            except ClaudeUsageLimit as exc:
                print(f"Usage limit reached: {exc}. Resume later with --resume {run_id}")
                break
            except Exception as exc:  # a failed JD is a result too
                result = {"jd": path.stem, "error": f"{type(exc).__name__}: {exc}"}
                traceback.print_exc()
            done.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")

    report = build_report(run_dir)
    (run_dir / "summary.md").write_text(report, encoding="utf-8")
    (ROOT / "eval" / "RESULTS.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
