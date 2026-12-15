"""Extract step: read company, role, language and skills from the JD text."""

from app.agent.schemas import JobExtract
from app.llm.claude import run_structured
from app.llm.prompts import load_prompt


def extract_job(jd_text: str) -> JobExtract:
    prompt = load_prompt("extract", jd_text=jd_text)
    # No tools: everything must come from the text itself.
    return run_structured("extract", prompt, JobExtract, allowed_tools=())
