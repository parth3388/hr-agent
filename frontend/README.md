# AI Recruiter Platform: Frontend

React + Vite + TypeScript + Tailwind + shadcn/ui

Web app for the Autonomous AI Recruitment Manager. HR teams review AI-scored candidates and approve interviews; candidates apply, track their application, and take the exam.

Backend repo: https://github.com/parv18050212/hr_agent

---

## What it does

There are two dashboards plus a public exam page. Login and roles come from Supabase; all recruiting data comes from the FastAPI backend.

### HR dashboard (`/hr`, role `hr_admin`)
- **Overview**: pipeline at a glance
- **Job Management**: create jobs and choose their hiring rounds (1-6: exam, technical interview, HR interview; Final Approval is always last), each with a pass mark (%), plus the joining details sent to new hires (training location, reporting time, whom to meet; editable later per job)
- **Job Shortlists**: candidates per job with fit score, detailed AI analysis, HR feedback, and exam results
- **Pending Approvals**: interview slots proposed by the AI agent (approve books Google Calendar + Meet and emails the candidate) and exam rounds ready to start
- **Round Decisions**: enter interview scores (0-100); exams are scored by AI. A score at or above the pass mark passes automatically. If AI scoring fails: Retry scoring, or Pass / Fail by hand
- **Onboarding**: every new hire with status, joining date, documents (view, approve, reject with reason) and training progress; **Run automation now**
- **Final Approvals**: Select or Reject candidates who cleared every round
- **Training**: hired candidates get an AI gap-analysis training plan (personalised or general onboarding). Edit, switch to general, then Approve & Assign; weekly timeline view
- **Analytics**: pipeline funnel, score distribution, per-job metrics, and a chat box to ask the database questions in plain English
- Manual resume upload on behalf of a candidate

### Sign-up and roles
- Anyone can sign up as a **candidate** or **HR administrator**. They get a verification code by email (Supabase custom SMTP) and enter it on `/verify-email`.
- Every API call sends the Supabase login token; the backend checks it and the role.

### Candidate portal (`/candidate`, role `candidate`)
- **Jobs**: browse open roles and apply with a PDF resume
- **Applications**: own applications with a round tracker (Round X of N, Selected / Not selected) and the Google Meet link
- **New Hire** (after selection): accept the offer with a joining date or decline, see where and when to report and whom to meet, add personal details, upload the four documents, tick training modules

### Exam page (`/exam/:token`)
- Public page opened from the link in the candidate's email. Token based, one submission.

## Tech stack

| Layer | Tools |
|---|---|
| UI | React 18, TypeScript, Vite, Tailwind CSS, shadcn/ui (Radix) |
| Data fetching | TanStack Query |
| Routing | React Router |
| Charts | Recharts |
| Auth and roles | Supabase Auth + `user_roles` table |

## Getting started

Requirements: Node 18+ and a running backend (see the backend README).

```bash
git clone https://github.com/parv18050212/ai-recruiter-app
cd ai-recruiter-app
npm install
cp .env.example .env      # then fill in (see below)
npm run dev               # http://localhost:8080
```

### Environment variables (`.env`)

```env
VITE_SUPABASE_PROJECT_ID="your-project-id"
VITE_SUPABASE_URL="https://your-project-id.supabase.co"
VITE_SUPABASE_PUBLISHABLE_KEY="sb_publishable_..."

# optional, defaults to http://127.0.0.1:8000
VITE_API_BASE_URL="http://127.0.0.1:8000"
```

Use the **publishable** (anon) key only. Never put a `secret` or `service_role` key in the frontend. `.env` is git-ignored; restart `npm run dev` after changing it.

### Set up Supabase (one time)

1. Create a project at https://supabase.com/dashboard.
2. **SQL Editor**: run the files in `supabase/migrations/` in date order. They create `profiles`, `user_roles`, the `app_role` enum, and a trigger that stores the role chosen at signup.
3. **Authentication -> Sign In / Providers -> Email**: for local testing, turn **Confirm email** off so new accounts can log in immediately.
4. Copy the project URL and publishable key from **Project Settings -> API Keys** into `.env`.

Then open `/signup` and create one `hr_admin` account and one `candidate` account.

### Run with the backend

```bash
# terminal 1: backend folder
uvicorn app.main:app --reload       # http://127.0.0.1:8000

# terminal 2: this folder
npm run dev                         # http://localhost:8080
```

Set `FRONTEND_URL=http://localhost:8080` in the backend `.env` so exam links in emails point here.

## Try the full flow

1. Log in as HR, create a job in **Job Management**.
2. Log in as a candidate, apply to it with a PDF resume. Use the same email as the candidate account so it shows under **Applications**.
3. If the fit score is 0.7 or higher, the AI agent proposes an interview. Log in as HR and open **Pending Approvals**.
4. Approve. The candidate receives a Calendar invite, Meet link and exam link by email.
5. The candidate opens the exam link and submits; the AI scores it and the round's pass mark decides. Interview rounds: HR enters a score in **Round Decisions**.
6. In **Final Approvals** HR clicks Select. The candidate gets an email with the joining details and opens **New Hire** to accept, upload documents and tick training; HR reviews documents in **Onboarding**.

## API used

The app calls the FastAPI backend at `VITE_API_BASE_URL`: `/jobs`, `/jobs/{id}/candidates`, `/jobs/{id}/shortlist`, `/candidates/{id}/analysis`, `/pending-interviews`, `/pending-interviews/{id}/approve`, `/my-applications/{email}`, `/exam/{token}`, `/hr/candidate-exams/{id}`, `/analytics/dashboard`, `/hr/chat-analytics`, the round endpoints (`/round-decisions`, `/candidate-rounds/{id}/score`, `/rescore`), `/onboardings`, `/my-onboarding` and `/automation/run`. See the backend README for details.

## Scripts

```bash
npm run dev        # dev server (port 8080)
npm run build      # production build to dist/
npm run preview    # serve the production build
npm run lint
```

## Deployment

It is a static Vite build: Vercel, Netlify, or any static host. Set the same `VITE_*` variables in the host, and point `VITE_API_BASE_URL` at your deployed backend. In production, set the backend `FRONTEND_URL` to your frontend's URL and restrict CORS on the backend.

## Known limitations

- The edge functions in `supabase/functions/` (`get-jobs`, `apply-job`) are not used by the app; jobs and applications go directly to the FastAPI backend.

## License

MIT
