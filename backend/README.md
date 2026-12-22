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
 fit_score >= 0.7 ?  --- no --> status screened_out, visible to HR, "not selected" email sent once
        | yes
        +--> [Stage 2: deep analysis, background]  detailed 0-100 score
        v
 Round 1 .. Round N  (1 to 6 rounds, chosen by HR per job when the job is created)
   types: exam | technical_interview | hr_interview, each with a pass mark (1-100 %, default 60)
   - exam round: HR clicks Start -> exam link emailed -> candidate submits -> Gemini scores the
     answers 0-100 -> score >= pass mark passes automatically, below fails automatically
     (if AI scoring fails: Retry scoring, or HR's Pass / Fail buttons)
   - interview round: agent proposes a free Calendar slot -> HR approves it (books Calendar + Meet,
     emails candidate) -> after the interview HR enters a score 0-100 -> the pass mark decides
   - Pass starts the next round; Fail rejects the candidate and sends a rejection email
        v
 Final Approval (always last)  -> HR clicks Select (offer email + onboarding) or Reject (rejection email)
        v
 Onboarding: new hire accepts the offer with a joining date, adds details, uploads 4 documents
   -> HR approves / rejects documents -> joining day (invite + welcome email) -> training ticks -> completed
```

Human in the loop: HR still clicks exam Start, interview slot approval, Select / Reject and training plan approval. Pass / Fail comes from the pass mark. Everything else (emails, reminders, Day 1 invite, daily summary) is automatic. Candidates created before rounds existed keep the old single-interview flow (status `legacy`).

### Onboarding

On **Select** an onboarding record starts (`offer_sent`) and the selection email links to the candidate portal's **New Hire** tab, with the job's joining details (training location, reporting time, whom to meet) that HR entered on the job.

- The new hire accepts with a joining date (tomorrow to 90 days ahead) or declines; HR is emailed either way, and the new hire gets a confirmation with the joining details.
- Personal details: phone, address, emergency contact.
- Documents: ID proof, address proof, education certificate, PAN card (PDF/JPG/PNG, max 5 MB, checked by content). HR approves or rejects with a reason (the new hire is emailed); all four approved gives `documents_verified`.
- Training: once HR approves the plan, the new hire ticks modules; the last tick completes the plan and the onboarding, and HR is emailed.

Onboarding status: `offer_sent`, `offer_accepted`, `offer_declined`, `documents_verified`, `joined`, `completed`.

### Automation

With `AUTOMATION_ENABLED=true` a scheduler inside the API runs every 15 minutes (IST):

| What | When |
|---|---|
| Exam reminder | exam link unused after 48 h (links up to 7 days old), once |
| Offer reminder | no answer, every 48 h, at most 3 |
| Documents reminder | after acceptance, documents missing or rejected, every 48 h, at most 3 |
| Joining day | from 08:00 IST on the joining date: Calendar invite at the job's reporting time (10:00 if not set) for the new hire and HR, welcome email, training starts, status `joined` |
| HR daily summary | 09:00 IST, only when something needs HR |

Every automatic email is recorded in `automation_log` with a unique key after it is sent, so a second run or a restart never sends it twice and a failed send is retried. HR can also run everything at once with `POST /automation/run` (the **Run automation now** button).

Candidate `pipeline_status`: `screened_out`, `in_round`, `final_approval`, `selected`, `rejected`, `legacy`. Round status: `pending_approval`, `scheduled`, `awaiting_decision`, `passed`, `failed`.

## Features

- Resume parsing and embedding with Gemini
- Two-stage scoring: instant vector fit score, then a detailed LLM analysis in the background
- LangGraph agent with calendar search, pending interview creation and HR notification
- HR approval gate, then automatic Calendar + Meet + Gmail
- Auto-generated technical exam per job, one-time candidate links
- Pass mark per round: AI-scored exams and HR-scored interviews pass or fail automatically
- New-hire onboarding: offer answer, joining date, details, document upload and review, training ticks
- Automation: reminders, joining-day invite and welcome email, HR daily summary, screened-out email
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
| Auth | Supabase login; the API verifies the access token and the role on every request |
| Scheduling | APScheduler inside the API process (automation every 15 minutes) |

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
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` | Public Supabase values (same as the frontend), used to verify logins |
| `AUTOMATION_ENABLED` | `true` runs reminders, joining-day actions and the HR summary every 15 minutes. Default `false` (keep it off locally) |
| `UPLOAD_DIR` | Folder for new-hire documents. Default `uploads`; the server uses a Docker volume at `/app/uploads` |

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

**Login required.** Every endpoint except `/health`, `GET /jobs`, `GET /jobs/{id}` and the emailed exam links (`/exam/{token}`) needs the Supabase access token: `Authorization: Bearer <token>`. HR endpoints need the `hr_admin` role (401 without a login, 403 for candidates). Candidates can only apply with, and read applications for, their own email. The backend verifies the token with the project's public signing key and needs `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` in `.env`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/jobs` | Create a job with optional `rounds` (1-6 of `exam`/`technical_interview`/`hr_interview`, each with `pass_percent` 1-100, default 60; default 3 rounds) and optional joining details (`onboarding_location`, `reporting_time`, `contact_name`, `contact_email`, `contact_phone`) |
| GET/PUT | `/jobs/{id}/joining-details` | HR reads / replaces a job's joining details (they are not in the public job list) |
| GET | `/jobs`, `/jobs/{id}` | List / get jobs |
| POST | `/jobs/{id}/candidates` | Upload a PDF resume (multipart: `name`, `email`, `resume`) |
| GET | `/jobs/{id}/candidates` | All candidates for a job |
| GET | `/jobs/{id}/shortlist?min_score=0.7` | Candidates above a score, best first |
| GET | `/candidates/{id}/analysis` | Detailed (stage 2) analysis |
| GET | `/pending-round-starts` | Exam rounds waiting for HR to start |
| POST | `/candidate-rounds/{id}/start` | Start an exam round (emails the exam invite) |
| GET | `/round-decisions` | Interview rounds waiting for a score and exam rounds being scored or whose AI scoring failed (`pass_percent`, `ai_status`, `ai_score`) |
| POST | `/candidate-rounds/{id}/score` | Interview rounds: body `{score: 0-100, notes}`; pass if score >= pass mark; 409 for exam rounds or if already decided |
| POST | `/candidate-rounds/{id}/rescore` | Exam rounds whose AI scoring failed: score again |
| POST | `/candidate-rounds/{id}/decision` | Fallback Pass / Fail: body `{decision: pass\|fail, notes}`; 409 if not decidable |
| GET | `/candidates/{id}/rounds` | A candidate's rounds and outcomes |
| GET | `/final-approvals` | Candidates who cleared every round |
| POST | `/candidates/{id}/final-decision` | Body `{decision: select\|reject, notes}` |
| GET | `/training-plans` | Training plans of hired candidates (created automatically on Select) |
| GET/PUT | `/training-plans/{id}` | Read / edit modules (only while pending approval) |
| POST | `/training-plans/{id}/approve` | HR approves and assigns the plan |
| POST | `/training-plans/{id}/switch-general` | Drop gap modules, keep general onboarding |
| POST | `/training-plans/{id}/progress` | approved -> in progress -> completed |
| POST | `/training-plans/seed-demo` | Two demo hired candidates (personalised + general) |
| GET | `/onboardings`, `/onboardings/{id}` | HR: every new hire with status, joining date, details, documents and training progress |
| GET | `/my-onboarding` | New hire: own onboarding(s), matched by login email |
| POST | `/onboardings/{id}/accept` | Body `{joining_date}` (tomorrow to 90 days ahead, IST); emails HR and the new hire |
| POST | `/onboardings/{id}/decline` | Body `{reason}` (optional); emails HR |
| PUT | `/onboardings/{id}/details` | Phone, address, emergency contact |
| POST | `/onboardings/{id}/documents` | Multipart `doc_type` + `file` (PDF/JPG/PNG, max 5 MB); after acceptance; a re-upload replaces it |
| GET | `/onboardings/{id}/documents/{doc_type}` | The file (owner or HR) |
| POST | `/onboardings/{id}/documents/{doc_type}/approve` | HR; all four approved gives `documents_verified` |
| POST | `/onboardings/{id}/documents/{doc_type}/reject` | HR, body `{reason}`; emails the new hire |
| POST | `/onboardings/{id}/training/{index}/toggle` | New hire ticks / unticks a module of the approved plan |
| POST | `/automation/run` | HR: run reminders, joining-day actions and the summary now |
| GET | `/pending-interviews` | Interview slots waiting for HR (with `round_name`) |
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
  auth.py            Supabase login check and roles
  crud.py            database operations, scoring pipeline
  rounds.py          hiring rounds state machine, pass marks
  round_actions.py   round side effects: exam invites, interview proposals, emails
  scoring.py         AI exam scoring (0-100)
  training.py        AI training plans
  onboarding.py      new-hire onboarding and documents
  automation.py      exactly-once emails, reminders, joining day, HR summary, scheduler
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

- The automation scheduler runs inside the API process, so run one API worker (as the Docker setup does); the `automation_log` keys still prevent duplicate emails.
- The chat endpoint turns questions into SQL on the live database; use a read-only DB user in production.
- Gemini free tier has rate limits; bursts of uploads may return 429/503.
- `crud.py` and `schemas.py` contain some duplicated definitions that should be cleaned up.

## License

MIT
