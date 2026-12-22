# HR Agent: Autonomous AI Recruitment Manager

An AI recruiting system. It scores resumes against a job description, shortlists strong candidates, proposes interview slots from the HR manager's real Google Calendar, and, **only after HR approves**, books the meeting (Google Meet), generates a custom exam, and emails the candidate.

```
Candidate resume (PDF)
   -> Gemini parses + embeds, cosine fit score vs the job
   -> strong match: LangGraph agent finds a free calendar slot, creates a PENDING interview, emails HR
   -> HR approves in the dashboard
   -> Google Calendar event + Meet link, exam generated, candidate emailed
```

| Folder | What it is |
|---|---|
| [`backend/`](backend) | FastAPI + LangGraph + Gemini + PostgreSQL API. See [backend/README.md](backend/README.md) |
| [`frontend/`](frontend) | React + Vite + TypeScript dashboards for HR and candidates (Supabase auth). See [frontend/README.md](frontend/README.md) |
| [`docs/`](docs) | Design notes and implementation plans |
| [`testdata/`](testdata) | A dummy resume PDF for trying the flow |

## Quick start

1. **Backend**: follow [backend/README.md](backend/README.md): create the Postgres database, fill in `backend/.env`, set up the Google OAuth client, then `uvicorn app.main:app --reload` from `backend/`.
2. **Frontend**: follow [frontend/README.md](frontend/README.md): create a Supabase project, fill in `frontend/.env`, then `npm install && npm run dev` from `frontend/`.
3. Sign up one `hr_admin` and one `candidate` account, create a job as HR, apply as the candidate with `testdata/sample_resume.pdf`.

## Security notes

- `.env`, `credentials.json` and `token.json` are git-ignored. Create your own from the `.env.example` files; never commit keys.
- The backend's HR endpoints do not verify the Supabase session yet. Do not expose the API publicly as is.

## License

MIT
