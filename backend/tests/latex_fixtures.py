"""Shared CV fixtures for the LaTeX tool tests.

The master CV is read from cv/master/ (never written). `compliant_cv` applies edits
that satisfy every Resume rule. Its sentences are test data only, not CV facts.
"""

from pathlib import Path

from app.config import get_settings
from app.profile import get_profile
from app.tools.latex.compile import FORMAT_FILE, PHOTO_FILE
from app.tools.latex.texdoc import TexDocument

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MASTER_DIR = get_settings().master_cv_dir
CONTENT_FILE = get_profile().cv_file
CONTENT_FILE_DE = get_profile().cv_file_de or CONTENT_FILE
MASTER_TEX = MASTER_DIR / CONTENT_FILE
MASTER_FILES: tuple[str, ...] = (CONTENT_FILE, FORMAT_FILE, PHOTO_FILE)

# Slot 1 (50-60 words in two bullets) and slot 2 (40-50 words) of the example profile.
INTERVIEWKIT_BULLETS = [
    "Built an AI interview platform with LLM question generation, resume parsing and"
    " ATS-score prediction for 3 interview stages, split into 6 Flask and FastAPI"
    " microservices on Docker Compose.",
    "Layered facial-expression and speech analytics onto post-interview review, reaching"
    r" 70\% accuracy in confidence and tone detection for recorded mock interviews across"
    " 7 distinct facial expression states.",
]
MEDIBOT_BULLETS = [
    "Launched a voice-interactive healthcare assistant in 5+ Indian languages that served"
    " 100+ users with real-time consultations through speech-to-text and text-to-speech.",
    r"Paired NLP models with LLMs to interpret medical queries at \highlight{93\% accuracy},"
    r" which lifted user engagement by 80\% over the first release.",
]
LAB_BULLETS = [
    "Benchmarked direct and cascade speech-to-speech translation across 3 language-pair"
    " groups, surpassing AI4Bharat baselines on BhashaAnuvad.",
    "Standardized multilingual speech corpora and adapted Seamless models for direct"
    " Indic-English speech-to-text translation in 2 directions.",
]


def master_doc() -> TexDocument:
    return TexDocument.from_file(MASTER_TEX)


def compliant_cv() -> TexDocument:
    """Placeholder removed, word limits met, a number in every bullet."""
    doc = master_doc().without_project(0)
    doc = doc.with_project(0, bullets=INTERVIEWKIT_BULLETS).with_project(1, bullets=MEDIBOT_BULLETS)
    return doc.with_experience(2, bullets=LAB_BULLETS)
