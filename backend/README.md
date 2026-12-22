# Autonomous AI Recruitment Manager: Backend

FastAPI + LangGraph + Google Gemini + PostgreSQL

An AI recruiting backend that scores resumes against a job description, shortlists strong candidates, proposes interview slots from the HR manager's real Google Calendar, and, **only after HR approves**, books the meeting, generates a custom exam, and emails the candidate.

Frontend repo: https://github.com/parv18050212/ai-recruiter-app

---

## How it works

```
Candidate uploads PDF resume
        |
        v
 [Stage 1: fast score]  Gemini parses skills + embeds the resume
        |               cosine similarity vs the job embedding = fit_score (0..1)
        v
 fit_score >= 0.7 ?  --- no --> stored, visible to HR, nothing else happens
        | yes
        +--> [Stage 2: deep analysis, background]  detailed 0-100 score,
        |     validation and recommendation (Nirmaan scorer)
        |
        +--> [LangGraph agent, background]
              1. search HR's Google Calendar for a free 60 min slot
              2. create a PENDING interview record
              3. email HR: "interview waiting for approval"
        v
 HR approves in the dashboard  (POST /pending-interviews/{id}/approve)
        v
 Approval workflow (the agent never books on its own)
   - Google Calendar event + Google Meet link (candidate + HR invited)
   - Gemini generates a job-specific exam, unique one-time link
   - Gmail to the candidate: time, Meet link, exam link
        v
 Candidate takes the exam at  <FRONTEND_URL>/exam/<token>
 HR sees answers, scores and analytics, can chat with the database in plain English
```

Human in the loop: the agent can only *propose* an interview. Calendar booking and emails to candidates happen after an explicit HR approval.

## Features

- Resume parsing and embedding with Gemini
- Two-stage scoring: instant vector fit score, then a detailed LLM analysis in the background
- LangGraph agent with calendar search, pending interview creation and HR notification
- HR approval gate, then automatic Calendar + Meet + Gmail
- Auto-generated technical exam per job, one-time candidate links
- Candidate portal API: `/my-applications/{email}`
- HR analytics dashboard and natural language chat over the database
- HR feedback stored next to the agent's score

## Tech stack

| Area | Tech |
|---|---|
| API | FastAPI, Uvicorn, Pydantic |
| AI | Google Gemini (chat + embeddings) via LangChain, LangGraph |
| Database | PostgreSQL, SQLAlchemy (embeddings stored as `FLOAT[]`, similarity computed with NumPy, so **no pgvector extension is needed**) |
| Google | Calendar API, Gmail API (OAuth Desktop client) |
| Auth | Supabase (handled in the frontend; the API itself is currently open, see Known limitations) |

## Quick start

Requirements: Python 3.10+, PostgreSQL, a Google account.

```bash
git clone https://github.com/parv18050212/hr_agent
cd hr_agent

python -m venv .venv
source .venv/bin/activate        # Windows: .\.venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env             # then fill it in (see below)
```

### 1. Database

Create an empty database, e.g. `hrms`, in PostgreSQL (psql or pgAdmin). Tables are created automatically on first start. No extensions required.

### 2. Environment variables (`.env`)

```env
DATABASE_URL=postgresql+psycopg2://postgres:YOUR_PASSWORD@localhost:5432/hrms
GOOGLE_API_KEY=your-gemini-api-key
HR_EMAIL=hr@example.com
FRONTEND_URL=http://localhost:8080

# Required by the settings class; tracing stays off with a dummy key
LANGCHAIN_TRACING_V2=false
LANGCHAIN_ENDPOINT=https://api.smith.langchain.com
LANGCHAIN_API_KEY=dummy
```

| Variable | What it is |
|---|---|
| `DATABASE_URL` | Postgres connection string. Keep the `+psycopg2` part (SQLAlchemy 2.1 otherwise looks for the `psycopg` v3 driver). URL-encode special characters in the password, e.g. `@` becomes `%40`. |
| `GOOGLE_API_KEY` | Free key from https://aistudio.google.com/apikey |
| `HR_EMAIL` | Receives the "interview pending approval" email and is invited to every interview |
| `FRONTEND_URL` | Base URL used to build the exam link in candidate emails |
| `LANGCHAIN_*` | LangSmith tracing, optional. Leave as above to keep it off |

### 3. Google Calendar and Gmail (one-time OAuth)

1. https://console.cloud.google.com -> create a project.
2. **APIs & Services -> Library**: enable **Gmail API** and **Google Calendar API**.
3. **OAuth consent screen**: user type **External**, add your own Gmail under **Test users**.
4. **Credentials -> Create credentials -> OAuth client ID**, application type **Desktop app**. Download the JSON and save it as `credentials.json` in this folder.
5. Run once:
   ```bash
   python get_token.py
   ```
   A browser opens; sign in and allow both permissions. This creates `token.json`.

Notes:
- While the consent screen is in *Testing*, the refresh token expires after about 7 days. Delete `token.json` and rerun `get_token.py`, or publish the consent screen.
- `credentials.json`, `token.json` and `.env` are git-ignored. Never commit them.

### 4. Run

```bash
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs for the interactive API docs. Run the command from this folder (the Google token files are read from the working directory).

## API overview

| Method | Path | Purpose |
|---|---|---|
| POST | `/jobs` | Create a job (embedding and requirements are generated) |
| GET | `/jobs`, `/jobs/{id}` | List / get jobs |
| POST | `/jobs/{id}/candidates` | Upload a PDF resume (multipart: `name`, `email`, `resume`) |
| GET | `/jobs/{id}/candidates` | All candidates for a job |
| GET | `/jobs/{id}/shortlist?min_score=0.7` | Candidates above a score, best first |
| GET | `/candidates/{id}/analysis` | Detailed (stage 2) analysis |
| GET | `/pending-interviews` | Interviews waiting for HR |
| POST | `/pending-interviews/{id}/approve` | Approve: books Calendar + Meet, creates exam, emails candidate |
| POST | `/jobs/{job_id}/candidates/{candidate_id}/feedback` | HR decision and comments |
| GET | `/my-applications/{email}` | Candidate portal: own applications with interview status and Meet link |
| GET | `/candidate-status?email=` | Same data, email as query parameter |
| GET | `/exam/{token}` | Candidate fetches exam questions |
| POST | `/exam/{token}/submit` | Candidate submits answers |
| GET | `/hr/candidate-exams/{candidate_id}` | HR views exam results |
| GET | `/analytics/dashboard` | Pipeline, score distribution, per-job metrics |
| POST | `/hr/chat-analytics` | Ask the database questions in plain English |

Quick example:

```bash
curl -X POST http://127.0.0.1:8000/jobs -H "Content-Type: application/json" \
  -d '{"title":"Backend Engineer","description_text":"Python, FastAPI, PostgreSQL, 3+ years"}'

curl -X POST http://127.0.0.1:8000/jobs/1/candidates \
  -F "name=Rahul Sharma" -F "email=rahul@example.com" -F "resume=@resume.pdf"

curl http://127.0.0.1:8000/pending-interviews
curl -X POST http://127.0.0.1:8000/pending-interviews/1/approve
```

## Project layout

```
app/
  main.py            FastAPI routes
  crud.py            database operations, scoring pipeline
  models.py          SQLAlchemy models
  schemas.py         Pydantic schemas
  agent.py           LangGraph agent + approval workflow
  chat.py            natural-language-to-SQL analytics chat
  nirmaan_scorer.py  detailed resume scoring (stage 2)
  parsing.py         resume parsing chain
  llm.py             single place to choose the Gemini chat model
  config.py          settings loaded from .env
  tools/             Gmail, Calendar, free-slot search, exam generation, Google auth
get_token.py         one-time Google OAuth helper
```

## Notes on models

Model names live in code and Google retires them periodically:

- Chat model: `app/llm.py` (`CHAT_MODEL`), also used in `agent.py` and `parsing.py`
- Embeddings: `app/crud.py` (`gemini-embedding-001`, 768 dimensions)

If you see a `404 ... no longer available` error, update those names. If you change the embedding model or dimension, re-embed existing jobs and candidates, since old and new vectors are not comparable.

## Known limitations

- The HR endpoints (`/hr/*`, `/analytics/dashboard`) use a placeholder `get_current_hr_user`, so the API itself does not verify the Supabase session yet. Do not expose it publicly as is.
- CORS is open (`*`) for development.
- The chat endpoint turns questions into SQL on the live database; use a read-only DB user in production.
- Gemini free tier has rate limits; bursts of uploads may return 429/503.
- `crud.py` and `schemas.py` contain some duplicated definitions that should be cleaned up.

## License

MIT
