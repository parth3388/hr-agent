# Onboarding + Automation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Automatic pass/fail by per-round pass percentage, a new-hire onboarding flow (offer, details, documents, Day 1, training ticks), and scheduled automation (reminders, joining-day actions, HR digest).

**Architecture:** New backend modules `scoring.py` (AI exam score), `onboarding.py` (state + documents), `automation.py` (idempotent emails, scheduled jobs, APScheduler wiring). Schema changes via the existing idempotent `migrations.py`. Frontend: pass % in the rounds builder, score entry in Round Decisions, HR Onboarding tab, candidate New Hire tab.

**Tech Stack:** FastAPI, SQLAlchemy, PostgreSQL, APScheduler, Gemini via `app.llm.get_llm`, Gmail/Calendar tools; React + TanStack Query + shadcn/ui.

**Spec:** `docs/superpowers/specs/2026-12-22-onboarding-automation-design.md`

**Base:** branch `onboarding-automation`, cut from `auth-and-otp` (all new endpoints use `app.auth`).

## Global Constraints

- HR clicks that stay: exam Start, interview slot approval, Select/Reject, training plan approval. Pass/Fail is replaced by pass % (fallback buttons only when AI scoring failed).
- Pass % per round: integer 1-100, default 60; decision is `score >= pass_percent`.
- Joining date: tomorrow (IST) to 90 days ahead. Documents: `id_proof`, `address_proof`, `education_certificate`, `pan_card`; PDF/JPG/PNG; max 5 MB.
- Reminders: exam 48 h once; offer and documents every 48 h, max 3. Joining-day actions from 08:00 IST; digest 09:00 IST only when something is pending. Calendar invite 10:00-11:00 IST.
- Every automatic email goes through `automation.send_once(db, key, to, subject, body)`; a key is stored only after a successful send.
- Scheduler runs only when `AUTOMATION_ENABLED=true`; every 15 minutes; timezone Asia/Kolkata.
- Candidate endpoints check ownership (`auth.require_self_or_hr` on the candidate's email).
- Commits carry no Claude attribution line. Tests never call Gemini, Google or real email.

## Review Focus

1. Scheduler runs twice / server restarts mid-run: no duplicate emails (unique `automation_log.key`). (Task 5)
2. Upload of a wrong type, a 6 MB file, or to someone else's onboarding: 400 / 413 / 403, nothing stored. (Task 3)
3. AI scoring returns garbage or fails: round stays `awaiting_decision` with `ai_status = failed`; Retry and fallback Pass/Fail work; no email sent. (Task 1)
4. Exam submitted twice or score posted for an already-decided round: 409, no second next round or email. (Task 1)
5. Training tick on a plan that is not approved yet, or on an index out of range: 409 / 404. (Task 4)

---

### Task 1: Pass criteria and automatic decisions (backend)

**Files:** Create `backend/app/scoring.py`; modify `models.py`, `migrations.py`, `schemas.py`, `crud.py`, `rounds.py`, `main.py`; test `backend/tests/test_pass_criteria.py`.

**Interfaces:**
- `JobRound.pass_percent: int` (default 60); `RoundIn.pass_percent: int = Field(60, ge=1, le=100)`; `RoundOut.pass_percent`.
- `CandidateExam.ai_score: int|None`, `ai_summary: str|None`, `ai_status: str` (`pending|scored|failed`); `CandidateRound.score: int|None`.
- `scoring.call_llm(system, user) -> str` (monkeypatchable), `scoring.score_exam(questions, answers) -> tuple[int, str]` raises `scoring.ScoringFailed`.
- `rounds.decide_by_score(db, candidate_round_id, score, notes) -> DecisionResult` (pass iff `score >= pass_percent`; stores `score`).
- `rounds.auto_score_exam(candidate_round_id) -> None` background task (own session): scores, stores on the exam, calls `decide_by_score`; on `ScoringFailed` sets `ai_status = failed` and leaves the round.
- Endpoints (HR): `POST /candidate-rounds/{id}/score {score: 0-100, notes?}` (interview rounds in `scheduled` only, else 409) → `DecisionOut`; `POST /candidate-rounds/{id}/rescore` (exam round `awaiting_decision` with `ai_status = failed`) → `{ai_status}`; `/decision` stays as fallback.
- `RoundWorkItem` gains `pass_percent`, `ai_status`, `ai_score`; `/round-decisions` lists interview rounds `scheduled` and exam rounds `awaiting_decision` with `ai_status in (failed, pending)`.
- `/exam/{token}/submit` schedules `rounds.auto_score_exam` when the exam has a `candidate_round_id`.

Tests: `test_pass_percent_validation` (0 and 101 → 422, default 60 returned), `test_exam_submit_auto_passes_and_starts_next_round`, `test_exam_below_pass_percent_auto_fails_with_rejection_email`, `test_scoring_failure_leaves_round_for_hr`, `test_rescore_after_failure`, `test_interview_score_decides`, `test_score_on_exam_round_is_409`, `test_double_score_is_409`.

- [ ] Write tests → run (fail) → implement → run full suite (pass) → commit.

### Task 2: Onboarding core (backend)

**Files:** Create `backend/app/onboarding.py`; modify `models.py`, `schemas.py`, `main.py`, `round_actions.py` (selection email text), `config.py` (`UPLOAD_DIR = "uploads"`); test `backend/tests/test_onboarding.py`.

**Interfaces:**
- `Onboarding(onboarding_id, candidate_id unique, job_id, status, joining_date: Date|None, decline_reason, phone, address, emergency_name, emergency_phone, offer_sent_at, responded_at, joined_at, completed_at)`; `TrainingPlan.completed_modules: JSON list[int]` (default `[]`).
- `onboarding.start(db, candidate_id) -> Onboarding` (idempotent; called where the training plan task is scheduled on Select).
- `onboarding.accept(db, ob, joining_date)`, `decline(db, ob, reason)`, `update_details(db, ob, details)`; invalid state → `onboarding.InvalidState` (409); bad date → 422.
- Endpoints: candidate `GET /my-onboarding` (by login email; list), `POST /onboardings/{id}/accept {joining_date}`, `POST /onboardings/{id}/decline {reason?}`, `PUT /onboardings/{id}/details`; HR `GET /onboardings`, `GET /onboardings/{id}`. Accept/decline email HR via `automation.send_once`.
- `OnboardingOut` includes candidate name/email, job title, status, joining date, details, documents list, training summary (`total`, `done`, plan status).
- Selection email mentions the portal link `{FRONTEND_URL}/candidate` and the New Hire tab.
- **Joining details per job (user request):** `Job.onboarding_location`, `reporting_time` (text, e.g. `10:00 AM`), `contact_name`, `contact_email`, `contact_phone` — all optional, accepted by `POST /jobs` (`JobCreate`) and returned by `Job`. `onboarding.joining_details_text(job) -> str` renders them ("Training location / Reporting time / Whom to meet") and is included in the selection email, the offer-accepted confirmation to the new hire (with the joining date) and the Day 1 welcome email. Missing fields are left out; if all are missing the text says HR will share the details.

Tests: `test_job_joining_details_round_trip`, `test_selection_email_contains_joining_details`, `test_select_creates_onboarding`, `test_accept_sets_joining_date_and_emails_hr`, `test_joining_date_rules` (today, 91 days → 422), `test_decline`, `test_other_candidate_gets_403`, `test_details_update`.

- [ ] Write tests → fail → implement → suite green → commit.

### Task 3: Documents (backend)

**Files:** modify `onboarding.py`, `models.py`, `schemas.py`, `main.py`; test `backend/tests/test_onboarding_documents.py`.

**Interfaces:**
- `OnboardingDocument(document_id, onboarding_id, doc_type, filename, content_type, stored_path, status uploaded|approved|rejected, reject_reason, uploaded_at, reviewed_at)`; one current row per `(onboarding_id, doc_type)` (re-upload replaces the file and resets to `uploaded`).
- `POST /onboardings/{id}/documents` multipart `doc_type`, `file` (owner; only after `offer_accepted` or later) → 400 bad type, 413 over 5 MB; stored at `{UPLOAD_DIR}/{onboarding_id}/{doc_type}{ext}`.
- `GET /onboardings/{id}/documents/{doc_type}` streams the file (owner or HR).
- HR `POST /onboardings/{id}/documents/{doc_type}/approve`, `POST .../reject {reason}` (reason required). Reject emails the new hire; when all four are approved, status → `documents_verified` (unless already `joined`/`completed`) and the new hire is emailed.

Tests: `test_upload_and_download`, `test_upload_rejects_bad_type_and_big_file`, `test_upload_before_accept_is_409`, `test_reject_emails_reason_and_reupload_resets`, `test_all_four_approved_verifies`, `test_hr_only_review`.

- [ ] Write tests → fail → implement → suite green → commit.

### Task 4: Training progress (backend)

**Files:** modify `onboarding.py`, `training.py`, `main.py`; test `backend/tests/test_training_progress.py`.

**Interfaces:**
- `POST /onboardings/{id}/training/{index}/toggle` (owner or HR) → training summary; plan must be `approved` or `in_progress` (else 409); bad index → 404. First tick on an `approved` plan moves it to `in_progress`.
- When every index is done: plan `completed`, onboarding `completed` (`completed_at`), HR emailed once.
- `GET /my-onboarding` / `GET /onboardings/{id}` expose modules with `done` flags.

Tests: `test_tick_requires_approved_plan`, `test_tick_bad_index`, `test_all_ticked_completes_and_emails_hr_once`, `test_untick`.

- [ ] Write tests → fail → implement → suite green → commit.

### Task 5: Automation engine and scheduler (backend)

**Files:** Create `backend/app/automation.py`; modify `models.py` (`AutomationLog(key unique, sent_at)`), `config.py` (`AUTOMATION_ENABLED: bool = False`), `main.py` (start scheduler on startup when enabled, stop on shutdown), `rounds.py`/`main.py` upload path (screened-out email), `requirements.txt` (`apscheduler`); test `backend/tests/test_automation.py`.

**Interfaces:**
- `automation.send_once(db, key, to, subject, body) -> bool` (True if sent now; False if already sent or the send failed; logs only on success).
- `automation.run_all(db, now: datetime)` runs: `exam_reminders`, `offer_reminders`, `document_reminders`, `joining_day`, `hr_digest` — each a function `(db, now)`.
- `automation.joining_day` creates the Calendar event (at the job's `reporting_time` if it parses as a time, else 10:00 IST; location = `onboarding_location`) via `CreateCalendarEventTool` (monkeypatched in tests), sends the welcome email, moves an approved plan to `in_progress`, sets `joined`.
- `automation.start_scheduler()` / `stop_scheduler()`; job every 15 minutes calling `run_all(SessionLocal(), now_ist)`.
- Screened-out applicants get the not-selected email via `send_once(key=f"screened_out:{candidate_id}")` as a background task after upload.

Tests: `test_send_once_is_idempotent_and_retries_failures`, `test_exam_reminder_after_48h_once`, `test_offer_reminder_every_48h_max_3`, `test_document_reminder_counts_missing_and_rejected`, `test_joining_day_actions_once` (calendar called once, welcome email, plan in_progress, status joined), `test_digest_only_when_pending_and_once_per_day`, `test_screened_out_email_once`, `test_scheduler_off_by_default`.

- [ ] Write tests → fail → implement → suite green → commit.

### Task 6: HR frontend (pass %, scores, Onboarding tab)

**Files:** modify `frontend/src/components/hr/RoundsBuilder.tsx`, `RoundDecisionsTab.tsx`, `lib/api.ts`, `components/AppSidebar.tsx`, `pages/HRDashboard.tsx`; create `components/hr/OnboardingTab.tsx`.

**Interfaces:**
- Job form gets a "Joining & training details" section: location, reporting time, contact name, contact email, contact phone (sent with `createJob`).
- `RoundDraft` gains `pass_percent: number` (input 1-100, default 60), sent with `createJob`; job list badges show `name (60%)`.
- Round Decisions: interview rows have a score input (0-100) + notes + **Submit score** (`api.scoreRound`), showing the pass % and the resulting pass/fail toast; exam rows with `ai_status = failed` show **Retry scoring** (`api.rescoreRound`) and the fallback Pass/Fail; `pending` rows show "Scoring…".
- Onboarding tab (`?tab=onboarding`, sidebar "Onboarding"): table (name, job, status badge, joining date, documents x/4, training done/total); detail dialog with details, documents (View opens the file through `authFetch` as a blob URL, Approve, Reject with reason), training progress list.
- `api`: `scoreRound`, `rescoreRound`, `getOnboardings`, `getOnboarding`, `approveDocument`, `rejectDocument`, `downloadDocument`.

- [ ] Implement → `npx tsc --noEmit -p tsconfig.app.json` and `npm run build` pass → commit.

### Task 7: Candidate New Hire tab, deployment, docs

**Files:** create `frontend/src/components/candidate/NewHireTab.tsx`; modify `pages/CandidateDashboard.tsx`, `lib/api.ts`; `docker-compose.yml` (named volume `uploads` → `/app/uploads`), backend `Dockerfile` (create `/app/uploads` owned by appuser), `.gitignore` (`backend/uploads/`), `backend/.env.example`, both READMEs.

**Interfaces:**
- New Hire tab appears when `GET /my-onboarding` returns a record: offer card (Accept with date picker limited to tomorrow..+90 days, Decline with reason), details form, four document rows (status, reason, Upload/Re-upload), training checklist with ticks once the plan is approved, and the joining date / Day 1 info.
- `api`: `getMyOnboarding`, `acceptOffer`, `declineOffer`, `saveDetails`, `uploadDocument`, `toggleTraining`.
- Server `.env` gets `AUTOMATION_ENABLED=true` at deploy time.

- [ ] Implement → tsc + build pass; backend full suite green → commit.
- [ ] Manual check on local: select a candidate, accept offer, upload four documents, approve them, tick training; run `automation.run_all` once with a joining date of today and confirm the Calendar event and emails (delete the test calendar event afterwards).
