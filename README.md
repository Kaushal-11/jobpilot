# JobPilot

An AI agent that turns a job posting into a ready-to-send application package. It reads the job description, compares it with a verified fact base of my CV, asks me what it cannot know, tailors my LaTeX CV in English or German, writes a cover letter when one is asked for, finds the right people to contact and drafts the outreach. A second agent watches the careers pages of companies I want to work for.

Nothing leaves without me: every email is a Gmail draft, every LinkedIn note is text to copy, and the agent stops twice for my input.

![Pipeline board](docs/screenshots/board.png)

## What it does

1. **Intake.** Paste a link or a job description (Ctrl+K anywhere), let n8n read my StepStone, XING, Indeed and LinkedIn alert emails, or let the watchlist and the Bundesagentur für Arbeit search find it. New jobs' pages are read in the background without a model call (schema.org job data, headless Chromium), so the board shows full titles, companies and job types.
   **Filter.** Found jobs (not pasted ones) are then filtered. Rules drop the wrong job types (full-time, apprenticeship) and roles asking for 3+ years. Claude then scores the rest in batches of 8 against my CV and a plain description of what I want, and learns from the jobs I restore or skip. Low scores go to a "Filtered out" lane with the reason and a Restore button. Settings live on the Filters page and in `data/targets.yaml`.
2. **Extract.** Company, role, location, language, required and preferred skills, whether a cover letter is required, and the posting date, application deadline and start date when the JD states them (job pages with schema.org data and the Bundesagentur search give these without a model call).
3. **Gap analysis.** Each JD skill is marked matched, partial or missing against `cv/facts.yaml`, with the fact it rests on. Questions for me go to the UI and by email. **The run pauses here.**
4. **Tailoring.** Only macro arguments in a copy of the LaTeX CV change: role line, project bullets, experience bullets, skill order. The format file is never touched.
5. **Fact check.** Every number, tool, title and date in the new CV must cite a fact or one of my answers. Then it compiles, must fit one page, and must pass the resume rules (unique action verb per bullet, a number in every bullet, word limits). Failures go back to the tailoring step, at most twice.
6. **Cover letter**, only when the JD asks for one, in the JD's language.
7. **Contacts.** Verified HR emails from Hunter.io and 2 to 4 relevant people with a public LinkedIn profile, each with a reason and a source link.
8. **Drafts.** A cold email (under 110 words) becomes a Gmail draft with the CV attached; LinkedIn notes (under 280 characters) are ready to copy.
9. **Review.** **The run pauses again.** I approve, edit, rerun a step or skip.
10. **Priorities.** A separate page lists every open job with my own 1 to 10 priority, its posting date, deadline ("in 3 days", highlighted within a week) and start date, sorted by priority, deadline or newest. The board itself stays as it is.
11. **CV editor.** Any tailored CV can be edited field by field, with the resume rules checked as I type (unique verbs, a number per bullet, word limits, banned words, facts). Each line has a "rewrite this" button that asks Claude for up to 3 fact-checked options, and a CV chat proposes edits as diffs I apply or dismiss. Every save compiles the PDF and is kept as a version I can compare or restore. Edits change only that job's CV, never the master or `facts.yaml`.

![Job page](docs/screenshots/job.png)

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        P[Pasted link or JD]
        G[Gmail job alerts]
        W[Watchlist careers pages]
        BA[Bundesagentur für Arbeit search]
    end

    subgraph n8n["n8n (local, Docker)"]
        NA[Read JobAlerts label hourly]
        ND[Create Gmail draft]
        NN[Notify me]
        NW[Hourly watchlist trigger]
    end

    subgraph Backend["FastAPI backend"]
        API[REST API + SSE]
        DB[(SQLite)]
        subgraph Agent1["Application agent (LangGraph)"]
            direction TB
            I[intake] --> E[extract] --> GA[gap analysis]
            GA --> Q{{pause: my answers}}
            Q --> T[tailor + fact check + compile]
            T --> CL[cover letter] --> C[contacts] --> D[drafts]
            D --> R{{pause: my review}}
        end
        A2[Watchlist agent]
        LLM["claude.py<br/>the only caller of claude -p"]
        TEX[LaTeX tools<br/>parse, edit, compile, diff]
    end

    UI[React UI]

    P --> API
    G --> NA --> API
    NW --> A2
    BA --> A2
    W --> A2 --> DB
    API <--> DB
    API --> Agent1
    Agent1 --> LLM
    A2 --> LLM
    T --> TEX
    C -->|verified emails| H[Hunter.io]
    D --> ND
    Agent1 -->|needs JD, questions, review| NN
    API -->|live status| UI
    UI --> API
```

| Layer | Choice |
|---|---|
| Backend | Python 3.11, FastAPI, Pydantic, SQLModel on SQLite, Alembic |
| Agent | LangGraph with a SQLite checkpointer; the two human steps are LangGraph interrupts |
| LLM | Claude only, through Claude Code headless (`claude -p`), with an allowed-tools list per step |
| CV | LaTeX macros parsed and edited by argument, compiled with `latexmk` |
| Frontend | React, TypeScript, Vite, Tailwind, Radix primitives, TanStack Query, Motion |
| Live updates | Server-Sent Events |
| Integrations | n8n for Gmail (read alerts, create drafts, notify), Hunter.io free tier |
| Job pages | schema.org `JobPosting` data from a plain request, Playwright (headless Chromium) for JavaScript pages, Claude WebFetch as fallback |
| Quality | pytest, ruff, mypy; Vitest, Testing Library, oxlint, Prettier |

### Design decisions

- **One door to the model.** `backend/app/llm/claude.py` is the only code that runs `claude -p`. Each step names its tools (WebFetch for intake, nothing for extraction), validates the JSON answer with Pydantic, retries once with the validation error, and logs duration and step. If the Pro usage limit is hit, the job pauses with its state saved.
- **Facts are data, not prompts.** `cv/facts.yaml` lists every claim I can back up. The tailoring step must cite a fact for each bullet, and code checks the citations, numbers and tool names. The model cannot add a skill I do not have.
- **Edit the LaTeX, never regenerate it.** A small parser reads macro arguments (`\project{...}{...}`, `\skill{...}{...}`) and writes back only the allowed ones, so the layout cannot drift.
- **No job-board scraping.** Jobs come only from what I paste, my own alert emails, company careers pages and the Bundesagentur für Arbeit's public search. Alert emails are read as job blocks (title, company, place, job type); StepStone and XING click links are resolved from the redirect header only. Watchlist companies on Greenhouse, Lever, Ashby, Personio, SmartRecruiters or Workday are read from their public JSON feeds without a model call; other careers pages open in headless Chromium first, which also finds the job feed a page loads, and Claude only picks the postings from the page's links.
- **Cheapest reader first.** A job page is read from the BA service or its schema.org data before Claude is asked, so most jobs cost no model call until I start them.
- **Tests never call Claude or the network.** A test fixture fails any test that tries.

## Evaluation

`eval/` holds a collector for real job descriptions from the public job feeds of watchlist companies, a scorer and a runner that sends them through the real extract, gap analysis, tailoring, fact check and cover letter steps. My set had 10 JDs (3 German, 7 English) with expected values for each; it ran without my answers to the gap questions, which is the strictest case for the fact check. The JD texts and expected values are not in the repository (the ads are third-party text, and the expected values depend on my CV): collect your own and write `eval/expected.yaml` for your profile.

Latest run (10 JDs, details in [eval/RESULTS.md](eval/RESULTS.md)):

| Metric | Result |
|---|---|
| Extraction fields correct (company, role, language, location, cover letter) | 45/45 |
| Key required skills found by the extractor | 19/20 |
| Bullets passing the fact check | 118/118 |
| Tailored CVs passing every check (after at most 2 retries) | 10/10, 7 on the first try |
| Tailored CVs on exactly one page | 10/10 |
| Cover letters passing the writing rules | 10/10 |

Known gaps flagged as missing or partial: 9/12. Of the three misses, two were skills the JD only mentions as training content (Celonis PQL) or interest (Microsoft Copilot), and one was Rust inside "Python and/or Rust or modern C++", which the gap step marked matched through Python while noting that Rust is absent. No CV claimed a skill outside the facts.

The first run also found three bugs, now fixed with tests: a new wording of the Pro usage-limit message was not recognised (jobs would fail instead of pausing), the model name SeamlessM4T was flagged as the stock word "seamless", and gap summaries ran past their length limit on the first try, costing a retry each time.

```powershell
jp_env\Scripts\python eval\collect.py --count 10   # refresh the JD set (public feeds only)
jp_env\Scripts\python eval\run.py                  # about 60 claude -p calls; resumable
```

## Run it

Requirements: Python 3.11+, Node.js LTS, a LaTeX distribution with `latexmk` (MiKTeX on Windows, TeX Live elsewhere), and [Claude Code](https://docs.claude.com/en/docs/claude-code) signed in to a Claude plan: every model call is `claude -p`, so there are no API keys. Optional: Docker for n8n (Gmail alerts, drafts, notifications) and a free Hunter.io key (HR emails). I built and use it on Windows with PowerShell; the commands below are for that.

### First-time setup

```powershell
git clone https://github.com/Kaushal-11/jobpilot.git
cd jobpilot

# Backend: Python environment in jp_env
python -m venv jp_env
jp_env\Scripts\python -m pip install -e backend[dev]
jp_env\Scripts\python -m playwright install chromium   # headless browser, about 150 MB
copy .env.example .env                                 # then fill in what you use
jp_env\Scripts\python scripts\init_profile.py          # example profile into cv/ and data/
cd backend; ..\jp_env\Scripts\python -m alembic upgrade head; cd ..

# Frontend
cd frontend; npm install; cd ..

# n8n (optional): start Docker Desktop, then create the container once
docker compose -f n8n/docker-compose.yml up -d        # then follow n8n/README.md for Gmail
```

### Every time you use it

Run each part in its own PowerShell window, from the project folder:

1. **n8n (optional).** Start Docker Desktop. The `jobpilot-n8n` container starts with it; if it does not, run `docker compose -f n8n/docker-compose.yml up -d`.
2. **Backend** (http://localhost:8000):
   ```powershell
   jp_env\Scripts\python -m uvicorn app.main:app --app-dir backend --reload
   ```
3. **Frontend** (http://localhost:5173):
   ```powershell
   cd frontend; npm run dev
   ```
4. **Open http://localhost:5173.** While Docker and the backend run, n8n reads the alert emails every hour and triggers the watchlist check (which runs at most once a day). Press **Check now** on the board to do both straight away.

To stop, press Ctrl+C in the backend and frontend windows. n8n stops when you quit Docker Desktop.

After `init_profile.py` the app runs with a made-up person, Alex Example, so you can try everything before adding your own CV.

Checks (the tests always use the example profile in `examples/cv/`, never your own `cv/`):

```powershell
cd backend; ..\jp_env\Scripts\python -m pytest; ..\jp_env\Scripts\python -m ruff check app tests; ..\jp_env\Scripts\python -m mypy app tests
cd frontend; npm test; npm run typecheck; npm run lint; npm run build
```

## Use it with your own CV

Everything personal lives in `cv/` and `data/`, which git ignores:

```
cv/profile.yaml        your name, CV file names, the project slots and their word limits
cv/master/             your LaTeX CV: <name>_CV.tex (+ optional German one), cv-format.tex, photo.png
cv/facts.yaml          every fact the agent may use: skills, jobs, projects, certifications, notes
data/targets.yaml      what you look for: job types, title words, places, agency searches
data/watchlist.yaml    companies to follow
```

1. **CV.** Write your content file with the macros in `examples/cv/master/cv-format.tex` (`\cvrole`, `\project`, `\experience`, `\skill`, `\education`, ...). Layout stays in `cv-format.tex`; the agent only edits macro arguments, so the format never changes. Check it compiles to one page with `latexmk -pdf`.
2. **Profile.** In `cv/profile.yaml` set your name and file names. `project_slots` lists your CV's project positions with their word limits, best match first: for each job the agent picks your best-matching projects from the facts and fills the slots in order, removing the ones it cannot fill. `pinned_projects` can force a project onto every CV. If your CV has a placeholder project that only holds a slot's layout, list its name under `placeholder_markers` so its claims are never used.
3. **Facts.** Rewrite `cv/facts.yaml` from your CV, or edit it on the **Knowledge** page: profile and education, skill categories (add your own), tools and a free-text description per job and project (points or whole paragraphs; every number and tool written there counts as a fact), certifications, hackathons, publications, and notes for anything else. **Organize with Claude** turns a pasted paragraph into one-fact points for you to review, and code refuses any number that was not in your text. An older `facts.yaml` with separate metrics and claims still loads; `python scripts/convert_facts.py` rewrites it in the new layout. Each save is checked first and keeps the previous file in `cv/facts.backups/`. Only what is in this file (or in your answers to the agent's questions) can appear in a tailored CV, so be complete and exact. Set `confirmed: true` when you have checked every entry.
4. **Search.** Adjust `data/targets.yaml` on the Filters page, and the watchlist on the Watchlist page.

## Responsible use

JobPilot is built to help one person apply honestly, not to mass-apply:

- **No invented facts.** Every number, tool, title and date in a tailored CV, letter or email must come from your facts or your answers; code checks this.
- **Nothing is sent.** Emails become Gmail drafts and LinkedIn notes are text to copy. You send them yourself.
- **No job-board scraping.** Sources are links you paste, alert emails already in your inbox, public careers-page feeds of companies you chose, and the public Bundesagentur für Arbeit API. Please keep it that way and respect each site's terms.
- **Free tiers.** Hunter.io is used within its free quota; Claude usage counts against your own plan.

## Layout

```
backend/app/api        FastAPI routers (jobs, answers, drafts, CV editor, watchlist, sources, filter, SSE stream, files)
backend/app/agent      LangGraph graph, nodes and each step's logic
backend/app/llm        claude.py, the Claude Code wrapper
backend/app/prompts    one Markdown prompt per step, with the writing and resume rules
backend/app/tools      LaTeX, Hunter, n8n bridge, alert emails, job-page readers, headless browser
backend/app/sources    Bundesagentur für Arbeit job search
backend/app/filter     job-type and seniority rules, Claude fit scoring in batches
backend/app/cveditor   CV editor: editable fields, live checks, rewrite and chat, versions
backend/app/services   job ingest, background page reading, status machine, notifications
backend/app/watchlist  watchlist agent: feeds, targets, careers-page reading
frontend/src           React app: board, command bar, job page, CV editor, watchlist, filters
n8n/workflows          exported n8n workflows
eval/                  evaluation collector, runner, scoring and my latest results
examples/              example profile (a made-up person): CV, facts, profile, targets, watchlist
scripts/               init_profile.py (first setup), check_env.ps1
cv/, data/, output/    your own CV, facts, database and job folders (git-ignored)
```

![Watchlist](docs/screenshots/watchlist.png)

## License

MIT, see [LICENSE](LICENSE).
