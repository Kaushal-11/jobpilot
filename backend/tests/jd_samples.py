"""Made-up job descriptions for tests. Companies and people here are fictional."""

JD_EN = """\
Machine Learning Engineer, Speech (f/m/d)
Lumora Audio GmbH, Munich, Germany (hybrid)

About the role
You will build speech recognition and text-to-speech models that run on our devices.

What you bring
- MSc in Computer Science, AI or a related field
- 2+ years of experience with PyTorch
- Experience fine-tuning Whisper or similar ASR models
- Strong Python skills

Nice to have
- Experience with ONNX or TensorRT
- German language skills

How to apply
Send your CV through our portal. Questions? Contact Jana Weber, Talent Acquisition,
jana.weber@lumora-audio.example.
"""

JD_DE = """\
Werkstudent (m/w/d) KI-Entwicklung, NLP
Fernwerk Systems AG, Nürnberg

Ihre Aufgaben
Sie entwickeln Sprachmodelle für die Analyse technischer Dokumente.

Ihr Profil
- Studium der Informatik oder Künstlichen Intelligenz
- Sehr gute Kenntnisse in Python und Hugging Face Transformers
- Erfahrung mit RAG-Systemen
- Deutsch auf Niveau B2 und gute Englischkenntnisse

Wünschenswert
- Erfahrung mit LangGraph

Bitte senden Sie uns Ihren Lebenslauf und ein Anschreiben.
"""

EXTRACT_EN = {
    "company": "Lumora Audio GmbH",
    "role": "Machine Learning Engineer, Speech",
    "location": "Munich, Germany (hybrid)",
    "language": "en",
    "cover_letter_required": False,
    "required_skills": [
        "MSc in Computer Science, AI or a related field",
        "2+ years of experience with PyTorch",
        "Whisper fine-tuning",
        "Python",
    ],
    "preferred_skills": ["ONNX", "TensorRT", "German"],
    "contact_hints": [
        {
            "name": "Jana Weber",
            "title": "Talent Acquisition",
            "email": "jana.weber@lumora-audio.example",
            "note": None,
        }
    ],
}

EXTRACT_DE = {
    "company": "Fernwerk Systems AG",
    "role": "Werkstudent KI-Entwicklung, NLP",
    "location": "Nürnberg",
    "language": "de",
    "cover_letter_required": True,
    "required_skills": ["Python", "Hugging Face Transformers", "RAG", "Deutsch B2"],
    "preferred_skills": ["LangGraph"],
    "contact_hints": [],
}


# A gap report for EXTRACT_EN that passes every check against the real facts.yaml.
GAP_EN = {
    "summary": "Strong speech and PyTorch fit. Missing ONNX and TensorRT deployment.",
    "skills": [
        {
            "skill": "MSc in Computer Science, AI or a related field",
            "kind": "required",
            "status": "matched",
            "evidence": ["education:0"],
            "note": None,
        },
        {
            "skill": "2+ years of experience with PyTorch",
            "kind": "required",
            "status": "partial",
            "evidence": ["experience:nimbus", "experience:speech-lab"],
            "note": "PyTorch across internships; total time is under two years.",
        },
        {
            "skill": "Whisper fine-tuning",
            "kind": "required",
            "status": "matched",
            "evidence": ["experience:speech-lab"],
            "note": None,
        },
        {
            "skill": "Python",
            "kind": "required",
            "status": "matched",
            "evidence": ["skills:Programming Languages"],
            "note": None,
        },
        {"skill": "ONNX", "kind": "preferred", "status": "missing", "evidence": [], "note": None},
        {
            "skill": "TensorRT",
            "kind": "preferred",
            "status": "missing",
            "evidence": [],
            "note": None,
        },
        {
            "skill": "German",
            "kind": "preferred",
            "status": "matched",
            "evidence": ["person:languages"],
            "note": None,
        },
    ],
    "projects": [
        {"project_id": "interviewkit", "reason": "Covers Python, FastAPI and speech analysis."},
        {"project_id": "medibot", "reason": "Covers NLP and LLM work in production."},
    ],
    "cvrole": "Machine Learning Engineer",
    "suggested_edits": [
        {
            "target": "experience:speech-lab",
            "change": "Lead with the Whisper-Small fine-tuning and its 0.23 WER.",
            "evidence": ["experience:speech-lab"],
        }
    ],
    "questions": [
        {
            "question": "Have you exported a model to ONNX? Which one and why?",
            "why": "ONNX is preferred; a real example could go into a bullet.",
            "skill": "ONNX",
        },
        {
            "question": "Have you used TensorRT for inference?",
            "why": "TensorRT is preferred and not in your facts.",
            "skill": "TensorRT",
        },
    ],
}


def _b(text: str, *refs: str) -> dict[str, object]:
    return {"text": text, "evidence": list(refs)}


# A tailored English CV for the Lumora JD that passes every check against the real
# facts.yaml and master CV (word limits, unique verbs, numbers, fact check).
TAILORED_EN = {
    "cvrole": "Machine Learning Engineer",
    "projects": [
        {
            "project_id": "interviewkit",
            "name": "InterviewKit AI-Based Interview System",
            "tech": ["Python", "FastAPI", "Gemini 1.5 Flash", "MediaPipe Face Mesh", "Deepgram"],
            "bullets": [
                _b(
                    "Built 8 AI microservices for resume parsing, ATS scoring, question "
                    "generation and speech transcription with Gemini, Groq and Deepgram in "
                    "Python, deployed as 6 Docker Compose services.",
                    "projects:interviewkit",
                ),
                _b(
                    "Detected 7 interview expression states from MediaPipe Face Mesh landmarks "
                    "and transcribed answers to 16 kHz mono audio, reaching 73% confidence and "
                    "tone detection accuracy across sessions.",
                    "projects:interviewkit",
                ),
            ],
        },
        {
            "project_id": "medibot",
            "name": "MediBot Personalized Medical Chatbot",
            "tech": ["Python", "Flask", "Gemini", "NLP", "Speech-to-Text"],
            "bullets": [
                _b(
                    "Launched a voice healthcare assistant in 5+ Indian languages using Gemini "
                    "with langdetect and googletrans translation, serving 100+ users in real time.",
                    "projects:medibot",
                ),
                _b(
                    "Paired NLP models with LLMs to interpret medical queries at 93% accuracy, "
                    "lifting user engagement by 80% through a Flask REST endpoint.",
                    "projects:medibot",
                ),
            ],
        },
    ],
    "experiences": [
        {
            "tech": ["PyTorch", "Whisper", "SciPy", "Automatic Speech Recognition"],
            "bullets": [
                _b(
                    "Simulated a 100+ hour military speech corpus with channel noise, modulation, "
                    "compression, packet loss and bandwidth degradation.",
                    "experience:speech-lab",
                ),
                _b(
                    "Fine-tuned Whisper-Small to **0.23 WER** on military speech, validated on a "
                    "9 hour real walkie-talkie benchmark.",
                    "experience:speech-lab",
                ),
            ],
        },
        {
            "tech": ["PyTorch", "Transformers", "Qwen3-4B-Instruct", "LoRA"],
            "bullets": [
                _b(
                    "Designed an emotion-aligned LLM framework with activation steering, reaching "
                    "97.4% expression accuracy on Mistral-3-3B and 99.4% on Qwen3-4B-Instruct.",
                    "experience:nimbus",
                ),
                _b(
                    "Combined a RoBERTa classifier at 98.8% F1 and a target classifier at 96.6% F1 "
                    "with SenseVoice and CosyVoice2 into one pipeline.",
                    "experience:nimbus",
                ),
            ],
        },
        {
            "tech": ["PyTorch", "Fairseq", "SeamlessM4T v2"],
            "bullets": [
                _b(
                    "Evaluated direct and cascade speech translation across 10 Indian languages, "
                    "surpassing AI4Bharat baselines on BhashaAnuvad benchmarks.",
                    "experience:language-lab",
                ),
                _b(
                    "Adapted SeamlessM4T v2 for Indic-English speech-to-text translation over 10 "
                    "languages and standardized large multilingual corpora.",
                    "experience:language-lab",
                ),
            ],
        },
        {
            "tech": ["Stable-Baselines3", "Gymnasium", "Flask", "Reinforcement Learning"],
            "bullets": [
                _b(
                    "Analyzed 2000+ rrweb interaction logs to train a reinforcement learning model "
                    "for behavior-driven website versioning.",
                    "experience:cloudline",
                ),
                _b(
                    "Shipped a Flask API pushing RL site updates every 2 hours, cutting downtime "
                    "by 30%.",
                    "experience:cloudline",
                ),
            ],
        },
    ],
    "skills": {
        "Technologies & Frameworks": ["PyTorch", "Hugging Face Transformers", "Git", "OpenCV"]
    },
}
