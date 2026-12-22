# Multi-round Hiring Process Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** HR defines an ordered list of hiring rounds when listing a job; candidates move through them one at a time with HR deciding after each round, ending in a Final Approval (select/reject) step; candidates see a round tracker.

**Architecture:** Two new tables (`job_rounds`, `candidate_rounds`) drive a small state machine in a new `app/rounds.py` (pure DB logic) that calls side-effect helpers in `app/round_actions.py` (exam invite, agent interview proposal, emails). Existing interview approval and the LangGraph agent are reused for interview rounds. A startup step in `app/migrations.py` adds new columns and backfills existing data (the project has no migration tool).

**Tech Stack:** FastAPI, SQLAlchemy 2.1 (PostgreSQL), Gemini via LangChain/LangGraph, pytest + FastAPI TestClient (new); React 18, TypeScript, TanStack Query, shadcn/ui.

**Spec:** `D:\HRMS\docs\superpowers\specs\2026-12-22-hiring-rounds-design.md`

## Global Constraints

- Backend lives in `D:\HRMS\backend`, frontend in `D:\HRMS\frontend`. Run backend commands from `backend\` with `.\.venv\Scripts\python`.
- The project is **not a git repository**: there are no commit steps. Each task ends with its verification command.
- `DATABASE_URL` must keep the `postgresql+psycopg2://` prefix. No pgvector; embeddings are `ARRAY(Float)`.
- Round types are exactly `exam`, `technical_interview`, `hr_interview`. A job has 1 to 6 rounds. Final Approval is implicit, always last, never stored in `job_rounds`.
- Default rounds (new jobs with no `rounds` supplied, and backfill for existing jobs), in order: `exam` named "Online Exam", `technical_interview` named "Technical Interview", `hr_interview` named "HR Interview".
- Fit-score threshold stays `0.7` (move to `rounds.MIN_FIT_SCORE = 0.7`).
- Candidate `pipeline_status` values: `screened_out`, `in_round`, `final_approval`, `selected`, `rejected`, and `legacy` (candidates that existed before this feature; they keep the old flow, see Task 2).
- Candidate round `status` values: `pending_approval`, `scheduled`, `awaiting_decision`, `passed`, `failed`.
- No candidate email and no calendar invite without an HR action. Gemini calls: only the existing exam generation and slot-finding agent.
- Existing endpoint paths and response fields stay; new fields are additive.
- `crud.py` and `schemas.py` contain duplicated definitions (Python uses the last). When you modify a function, edit the **last** copy and delete the earlier duplicate of that same function.
- The frontend has no test framework. Frontend tasks verify with `npx tsc --noEmit -p tsconfig.app.json` and `npm run build` from `frontend\`, plus the manual checklist in Task 11.

## Spec amendments decided while planning

- Added pipeline status `legacy` so pre-existing candidates and their approvals keep working unchanged (an interview with no `candidate_round_id` runs the old approval workflow).
- Exam rounds have no calendar item, so the first exam round needs its own HR start click: `GET /pending-round-starts` lists them, `POST /candidate-rounds/{id}/start` starts them. Interview rounds keep using Pending Approvals (`/pending-interviews`).
- HR can only decide an exam round when it is `awaiting_decision` (the candidate submitted); an interview round when it is `scheduled`.

## Review Focus

1. HR double-clicks Pass/Fail/Select/Reject, or decides a round that is not in a decidable state: second call returns 409 and creates no second next round and no second email. (Task 4)
2. Candidate submits the exam link twice: only the first moves the round to `awaiting_decision`; the second is rejected. (Task 6)
3. Job created with 0 rounds, 7 rounds, or an unknown round type: 422, nothing saved. (Task 3)
4. Gmail fails while HR passes an exam round or selects/rejects a candidate: the decision still commits and the response says `email_sent: false` (no 500, HR can see it). (Task 5)
5. Exam generation fails (for example Gemini 429) when starting an exam round: round stays `pending_approval`, API returns 502 with a message, HR can retry. (Task 5)
6. Same email applies to two jobs: `/my-applications` returns two entries with independent trackers. (Task 7)

---

### Task 1: Test infrastructure

**Files:**
- Create: `backend/requirements-dev.txt`, `backend/tests/__init__.py`, `backend/tests/conftest.py`, `backend/tests/test_smoke.py`

**Interfaces:**
- Produces fixtures used by every later test: `client` (FastAPI `TestClient` on `app.main.app`), `db` (SQLAlchemy `Session`), `make_job(title="J", rounds=None) -> dict` (POSTs `/jobs`, returns JSON), `make_candidate(job_id, name="Ann", email="ann@example.com", fit=0.9) -> models.Candidate` (inserts directly, no AI), `sent` (a list that records every email attempted as `(to, subject, body)`), and `email_ok` (a mutable `{"value": True}` that tests flip to simulate Gmail failure).
- Environment: conftest points `DATABASE_URL` at a database `hrms_test` (same server, derived from the real `.env` value via `sqlalchemy.engine.make_url(...).set(database="hrms_test")`, created if missing through an AUTOCOMMIT connection to the `postgres` database) **before** importing `app`. Tables are dropped and recreated once per session and truncated (`RESTART IDENTITY CASCADE`) before each test.
- Autouse stubs (so no test touches Gemini or Google): `app.crud._create_embedding` returns `[1.0] + [0.0]*767` normally and `[0.0, 1.0] + [0.0]*766` when the text contains `LOWFIT`; `app.crud.get_job_parser_chain` and `app.crud.get_resume_parser_chain` return objects whose `.invoke(...)` returns an object with `.dict()` giving `{}`; `app.crud.run_deep_analysis_task` is a no-op; `app.round_actions.send_email` (added in Task 5) is replaced by a recorder that appends to `sent` and returns `email_ok["value"]` (guard with `raising=False` until Task 5 exists).

- [ ] **Step 1: Install dev dependencies.** `requirements-dev.txt` lists `pytest` and `httpx`. Run `.\.venv\Scripts\python -m pip install -r requirements-dev.txt`.
- [ ] **Step 2: Write the failing test** `tests/test_smoke.py::test_jobs_list_starts_empty` asserting `client.get("/jobs").json() == []`.
- [ ] **Step 3: Run it to see it fail** (no conftest yet): `.\.venv\Scripts\python -m pytest tests/test_smoke.py -v`, expected: error or fixture-not-found.
- [ ] **Step 4: Write `conftest.py`** with the fixtures and stubs above.
- [ ] **Step 5: Run it to see it pass**: same command, expected `1 passed`. Also confirm the real `hrms` database is untouched (`SELECT count(*) FROM jobs` unchanged).

---

### Task 2: Data model, startup migration, backfill

**Files:**
- Modify: `backend/app/models.py`, `backend/app/database.py`, `backend/app/crud.py` (dedupe functions you touch)
- Create: `backend/app/migrations.py`, `backend/tests/test_migrations.py`

**Interfaces:**
- Produces in `models.py`: `ROUND_TYPES = ("exam", "technical_interview", "hr_interview")`; `DEFAULT_ROUNDS = [("exam","Online Exam"),("technical_interview","Technical Interview"),("hr_interview","HR Interview")]`; class `JobRound(job_id, position, round_type, name)` with `round_id` PK, relationship `Job.rounds` ordered by `position`; class `CandidateRound(candidate_id, round_id, status, decision_notes, decided_at, created_at)` with `candidate_round_id` PK, relationships to `Candidate.rounds` and `JobRound`; new columns `Candidate.pipeline_status` (String(30), default `"screened_out"`), `Candidate.final_notes` (Text), `PendingInterview.candidate_round_id` (nullable FK), `CandidateExam.candidate_round_id` (nullable FK).
- Produces in `migrations.py`: `apply_schema_updates(engine) -> None`, idempotent: `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` for the four new columns, then `backfill_default_rounds(session)` which gives every job with zero `job_rounds` the default rounds, and sets `pipeline_status='legacy'` for every candidate whose `pipeline_status` is NULL. `create_db_and_tables()` in `database.py` calls `Base.metadata.create_all` then `apply_schema_updates(engine)`.
- Rule: a new column added by ALTER must be nullable or have a server default so old rows survive.

- [ ] **Step 1: Write failing tests** in `test_migrations.py`: `test_backfill_gives_legacy_job_default_rounds` (insert a job with no rounds, call `apply_schema_updates(engine)`, assert 3 rounds with the default names and positions 1,2,3); `test_backfill_marks_existing_candidates_legacy` (candidate row with NULL `pipeline_status` becomes `"legacy"`); `test_apply_schema_updates_is_idempotent` (call twice, still 3 rounds, no error).
- [ ] **Step 2: Run to see failures:** `.\.venv\Scripts\python -m pytest tests/test_migrations.py -v` (expected: import/attribute errors).
- [ ] **Step 3: Implement** the models and `migrations.py` as specified; wire into `create_db_and_tables`.
- [ ] **Step 4: Run to see them pass,** then run the whole suite (`pytest -v`).
- [ ] **Step 5: Apply to the real dev database** by starting the app once (`uvicorn app.main:app`, then stop it) and verify with `SELECT column_name FROM information_schema.columns WHERE table_name='candidates' AND column_name='pipeline_status'` that the column exists and old candidates show `legacy`.

---

### Task 3: Job creation with rounds

**Files:**
- Modify: `backend/app/schemas.py`, `backend/app/crud.py`, `backend/app/main.py`
- Test: `backend/tests/test_jobs_rounds.py`

**Interfaces:**
- Consumes: `models.JobRound`, `models.DEFAULT_ROUNDS`, `models.ROUND_TYPES`.
- Produces in `schemas.py`: `RoundIn(round_type: Literal["exam","technical_interview","hr_interview"], name: Optional[str] = None)`; `RoundOut(round_id: int, position: int, round_type: str, name: str)`; `JobCreate` gains `rounds: Optional[List[RoundIn]] = None` validated to 1..6 items when given; `Job` gains `rounds: List[RoundOut] = []`.
- Produces in `crud.py`: `create_job(db, job)` also writes `job_rounds` (given list, else defaults; blank name falls back to the type's default name; positions follow list order); `get_job_rounds(db, job_id: int) -> List[models.JobRound]`.

- [ ] **Step 1: Write failing tests:** `test_create_job_default_rounds` (POST `/jobs` with no `rounds` → response `rounds` names equal the three defaults); `test_create_job_custom_rounds_keep_order` (`[hr_interview, exam]` → positions 1,2 in that order); `test_rounds_validation` parametrized over `[]`, 7 items, and `[{"round_type":"coding"}]` → 422 and `GET /jobs` still empty; `test_get_job_includes_rounds`.
- [ ] **Step 2: Run to see failures:** `pytest tests/test_jobs_rounds.py -v`.
- [ ] **Step 3: Implement** schema validation (pydantic `field_validator` on `rounds`), `crud.create_job` / `get_job_rounds`, and make `GET /jobs`, `GET /jobs/{id}` return rounds (SQLAlchemy relationship loads them).
- [ ] **Step 4: Run to see them pass,** then the full suite.

---

### Task 4: Round state machine (`rounds.py`)

**Files:**
- Create: `backend/app/rounds.py`, `backend/tests/test_rounds_logic.py`

**Interfaces:**
- Consumes: models from Task 2, `get_job_rounds` from Task 3, and from Task 5 these functions in `app/round_actions.py` which tests monkeypatch with fakes (they are looked up as `round_actions.<name>` at call time): `send_exam_invite(db, candidate_round: CandidateRound) -> bool`, `send_rejection_email(candidate: Candidate, job: Job) -> bool`, `send_selection_email(candidate: Candidate, job: Job) -> bool`.
- Produces: `MIN_FIT_SCORE = 0.7`; `class InvalidTransition(Exception)`; dataclasses `DecisionResult(candidate_round, next_round: Optional[CandidateRound], pipeline_status: str, email_sent: bool)` and `FinalResult(candidate, email_sent: bool)`; and:
  - `begin_pipeline(db, candidate) -> Optional[CandidateRound]`: if `fit_score >= MIN_FIT_SCORE` set `pipeline_status="in_round"` and create the round-1 `CandidateRound(status="pending_approval")`; else set `"screened_out"` and return None.
  - `start_round(db, candidate_round_id: int) -> CandidateRound`: only for `exam` rounds in `pending_approval`: calls `round_actions.send_exam_invite`, sets status `scheduled`. Other states or types raise `InvalidTransition`.
  - `decide_round(db, candidate_round_id: int, decision: Literal["pass","fail"], notes: Optional[str]) -> DecisionResult`: allowed only when status is `awaiting_decision` (exam round) or `scheduled` (interview rounds), otherwise `InvalidTransition`. Pass: round `passed`; if a next round exists create it as `pending_approval` and, if it is an exam, call `start_round` immediately; if none, candidate `final_approval`. Fail: round `failed`, candidate `rejected`, `send_rejection_email`. Sets `decided_at` and `decision_notes`. Email failure never rolls back the decision.
  - `final_decision(db, candidate_id: int, decision: Literal["select","reject"], notes: Optional[str]) -> FinalResult`: only when `pipeline_status == "final_approval"`, else `InvalidTransition`; sets `selected`/`rejected`, `final_notes`, sends selection/rejection email.

- [ ] **Step 1: Write failing tests** (using `make_job`, `make_candidate`, and `monkeypatch` to replace the three `round_actions` functions with recorders): `test_begin_pipeline_above_threshold_creates_round_one`; `test_begin_pipeline_below_threshold_is_screened_out`; `test_pass_exam_round_starts_next_and_interview_waits` (default job: exam round decided → round 2 exists as `pending_approval`, no invite for it); `test_pass_last_round_goes_to_final_approval`; `test_fail_rejects_and_emails_once`; `test_decide_twice_raises` (second `decide_round` on the same round raises `InvalidTransition`, only one next round exists, one email); `test_cannot_decide_exam_round_before_submission` (`scheduled` exam round raises); `test_final_decision_select_and_reject`; `test_final_decision_requires_final_approval_state`; `test_email_failure_does_not_roll_back` (fake returns False → `email_sent is False`, status still changed).
- [ ] **Step 2: Run to see failures:** `pytest tests/test_rounds_logic.py -v`.
- [ ] **Step 3: Implement `rounds.py`** per the contracts above. Use a row lock (`with_for_update()`) when loading the round/candidate being decided so concurrent double-clicks serialize.
- [ ] **Step 4: Run to see them pass,** then the full suite.

---

### Task 5: Side-effect actions (`round_actions.py`)

**Files:**
- Create: `backend/app/round_actions.py`, `backend/tests/test_round_actions.py`
- Modify: `backend/app/crud.py` (`create_candidate_exam(db, candidate_id, exam_id, candidate_round_id: Optional[int] = None)`, new `get_latest_exam_for_job(db, job_id) -> Optional[models.Exam]`), `backend/app/agent.py` (see below)

**Interfaces:**
- Produces: `send_email(to: str, subject: str, body: str) -> bool` (wraps `SendGmailTool().invoke(...)`; returns False if the tool's reply does not start with `"Email sent"`, never raises); `ensure_exam_for_job(db, job_id: int) -> int` (reuse `get_latest_exam_for_job`, else run `GenerateExamTool().invoke({"candidate_id": <any candidate id of the job>, "job_id": job_id})`, parse the JSON, return `exam_id`; raise `ActionFailed` if `success` is false); `send_exam_invite(db, candidate_round) -> bool` (ensure exam, create the candidate exam with `candidate_round_id`, build link `f"{settings.FRONTEND_URL.rstrip('/')}/exam/{token}"`, email it, return `email_sent`); `send_rejection_email(candidate, job) -> bool`; `send_selection_email(candidate, job) -> bool` (congratulations text, not an offer letter); `propose_interview(candidate_round_id: int) -> None` (background task: loads candidate and job, runs `agent_app.invoke(agent.build_initial_state(...))`); `class ActionFailed(Exception)`.
- Modify `agent.py`: add `build_initial_state(candidate, job, candidate_round_id: Optional[int]) -> dict` containing exactly the state main.py builds today (the IST 9:30-tomorrow search start and message text move here, unchanged) plus `candidate_round_id`; add `candidate_round_id: Optional[int]` to `AgentState`; `call_create_pending_interview` passes `state.get("candidate_round_id")` into `schemas.PendingInterviewCreate` (add optional field `candidate_round_id: Optional[int] = None` to that schema) and `crud.create_pending_interview` stores it.

- [ ] **Step 1: Write failing tests:** `test_send_exam_invite_creates_linked_candidate_exam_and_emails_link` (patch `round_actions.GenerateExamTool` with a fake returning `{"success": true, "exam_id": N}` after creating an exam row; assert one `CandidateExam` with `candidate_round_id` set and the link containing the token in `sent`); `test_exam_is_reused_for_second_candidate` (generator called once for two candidates of one job); `test_exam_generation_failure_raises_action_failed_and_creates_nothing` (Review Focus 5); `test_email_failure_returns_false` (Review Focus 4, uses `email_ok`); `test_build_initial_state_contains_round_id`; `test_pending_interview_stores_candidate_round_id`.
- [ ] **Step 2: Run to see failures:** `pytest tests/test_round_actions.py -v`.
- [ ] **Step 3: Implement** the functions above and the `agent.py`/`crud.py` changes. Email wording is the builder's call but must name the job title; the exam email must contain the link; the selection email must not promise salary or an offer letter.
- [ ] **Step 4: Run to see them pass,** then the full suite (Task 4's tests now run against the real module names).

---

### Task 6: Approval workflow and exam submission become round-aware

**Files:**
- Modify: `backend/app/agent.py` (`run_approval_workflow`), `backend/app/crud.py` (`submit_candidate_exam`)
- Test: `backend/tests/test_approval_and_exam.py`

**Interfaces:**
- Consumes: `PendingInterview.candidate_round_id`, `CandidateExam.candidate_round_id`.
- Behavior: in `run_approval_workflow(interview_id)`, when `interview.candidate_round_id is None` run the **existing legacy path unchanged** (calendar, exam, email, `scheduled`). When set: create the calendar event with attendees `[candidate.email, settings.HR_EMAIL]`, email the candidate the interview time and Meet link (no exam), set the interview `scheduled` with `meet_link`, set the `CandidateRound.status = "scheduled"`. On any error set the interview `error` as today.
- `crud.submit_candidate_exam(db, token, answers)` keeps its contract (returns None when the token is unknown or already submitted); additionally, when the candidate exam has a `candidate_round_id` and that round is `scheduled`, set it to `awaiting_decision`.
- Tests patch `app.agent.SendGmailTool` and `app.agent.CreateCalendarEventTool` with fakes (tool `.invoke` returns `'{"status":"Event created successfully!","meet_link":"https://meet.google.com/x"}'` and `"Email sent successfully! Message ID: 1"`).

- [ ] **Step 1: Write failing tests:** `test_round_interview_approval_schedules_round_without_exam` (no `CandidateExam` rows created, round `scheduled`, interview has the Meet link, exactly one email to the candidate); `test_legacy_interview_approval_unchanged` (interview with no round: exam created, interview `scheduled`); `test_exam_submit_moves_round_to_awaiting_decision`; `test_exam_submit_twice_is_rejected` (second POST `/exam/{token}/submit` returns 404 and the round status does not change again; Review Focus 2).
- [ ] **Step 2: Run to see failures:** `pytest tests/test_approval_and_exam.py -v`.
- [ ] **Step 3: Implement** the branching and the submit hook.
- [ ] **Step 4: Run to see them pass,** then the full suite.

---

### Task 7: API endpoints and upload wiring

**Files:**
- Modify: `backend/app/main.py`, `backend/app/schemas.py`, `backend/app/crud.py`
- Test: `backend/tests/test_round_endpoints.py`

**Interfaces:**
- Consumes: `rounds.*`, `round_actions.propose_interview`, `round_actions.ActionFailed`.
- New schemas: `CandidateRoundOut(candidate_round_id, round_id, position, round_name, round_type, status, decision_notes: Optional[str])`; `DecisionIn(decision: Literal["pass","fail"], notes: Optional[str] = None)`; `DecisionOut(candidate_round: CandidateRoundOut, next_round: Optional[CandidateRoundOut], pipeline_status: str, email_sent: bool)`; `RoundWorkItem(candidate_round_id, candidate_id, candidate_name, job_id, job_title, round_name, round_type, status)`; `FinalDecisionIn(decision: Literal["select","reject"], notes: Optional[str] = None)`; `FinalApprovalItem(candidate_id, candidate_name, job_title, fit_score, detailed_score: Optional[str], rounds: List[CandidateRoundOut])`; `Application` gains `pipeline_status: str`, `current_round: Optional[int]` (position of the active round), `total_rounds: int`, `rounds: List[TrackerStep]` with `TrackerStep(name, round_type, status)` where status is `upcoming` for rounds the candidate has not reached.
- Endpoints (all JSON): `GET /pending-round-starts -> List[RoundWorkItem]` (exam rounds in `pending_approval`); `POST /candidate-rounds/{id}/start -> CandidateRoundOut` (409 on `InvalidTransition`, 502 with `detail` on `ActionFailed`); `GET /round-decisions -> List[RoundWorkItem]` (rounds `awaiting_decision` for exams, `scheduled` for interviews); `POST /candidate-rounds/{id}/decision` body `DecisionIn -> DecisionOut` (409 on `InvalidTransition`; when `next_round` is an interview round, schedule `round_actions.propose_interview` as a background task); `GET /candidates/{id}/rounds -> List[CandidateRoundOut]`; `GET /final-approvals -> List[FinalApprovalItem]`; `POST /candidates/{id}/final-decision` body `FinalDecisionIn -> {pipeline_status, email_sent}` (409 on `InvalidTransition`). `/pending-interviews` items additionally include `round_name: Optional[str]`.
- Upload wiring: in `POST /jobs/{job_id}/candidates`, replace the inline agent trigger with `cr = rounds.begin_pipeline(db, candidate)`; keep the deep-analysis background task when `fit_score >= MIN_FIT_SCORE`; if `cr` exists and its round type is an interview type, schedule `round_actions.propose_interview(cr.candidate_round_id)`.
- Tests patch `app.main.round_actions.propose_interview` with a recorder (TestClient runs background tasks inline) and `round_actions.send_email` via the shared `sent` fixture.

- [ ] **Step 1: Write failing tests:** `test_upload_above_threshold_creates_round_one_pending_start` (default job, exam first: `/pending-round-starts` lists it, no email sent yet); `test_upload_below_threshold_is_screened_out`; `test_start_exam_round_emails_candidate`; `test_start_failure_returns_502_and_round_unchanged` (Review Focus 5); `test_full_default_flow` (upload → start exam → submit exam → `/round-decisions` shows it → pass → round 2 pending with `propose_interview` called once → simulate approval by setting the round `scheduled` → pass → pass HR round → `/final-approvals` lists it → select → `pipeline_status == "selected"`); `test_double_decision_returns_409` (Review Focus 1); `test_my_applications_includes_tracker_and_two_jobs_are_independent` (Review Focus 6); `test_final_decision_wrong_state_409`.
- [ ] **Step 2: Run to see failures:** `pytest tests/test_round_endpoints.py -v`.
- [ ] **Step 3: Implement** the schemas, query helpers in `crud.py` (`get_round_work_items`, `get_final_approvals`, tracker building in `get_applications_by_email`) and the endpoints.
- [ ] **Step 4: Run to see them pass,** then the full suite (all backend tests green).

---

### Task 8: Analytics counters

**Files:**
- Modify: `backend/app/crud.py` (`get_pipeline_metrics`)
- Test: `backend/tests/test_analytics_pipeline.py`

**Interfaces:**
- `get_pipeline_metrics` keeps its fields. Set `offer_sent` = number of candidates with `pipeline_status == "selected"` and `rejected` = number with `pipeline_status == "rejected"`; leave the other counters as they are.

- [ ] **Step 1: Write failing test** `test_selected_and_rejected_counted` (three candidates: selected, rejected, in_round → `GET /analytics/dashboard` shows `offer_sent == 1`, `rejected == 1`).
- [ ] **Step 2: Run to see it fail,** **Step 3: implement,** **Step 4: run it and the full suite to see them pass.**

---

### Task 9: Job form with the rounds builder (frontend)

**Files:**
- Create: `frontend/src/components/hr/RoundsBuilder.tsx`
- Modify: `frontend/src/lib/api.ts`, `frontend/src/components/hr/JobManagementTab.tsx`

**Interfaces:**
- `api.createJob(title: string, description: string, rounds?: {round_type: RoundType; name?: string}[])` sends `rounds` when provided; export `type RoundType = "exam" | "technical_interview" | "hr_interview"` and `ROUND_TYPE_LABELS` from `api.ts`.
- `RoundsBuilder` props: `{ value: RoundDraft[]; onChange: (v: RoundDraft[]) => void }` with `RoundDraft = { round_type: RoundType; name: string }`. UI: ordered list with a type select and name input per row, Move up/down and Remove buttons, an "Add round" button (disabled at 6 rounds; Remove disabled at 1), and a live preview strip "Resume Screening -> <rounds> -> Final Approval". Initial value in `JobManagementTab` is the three defaults.
- The jobs list in `JobManagementTab` shows each job's rounds as small badges (from `job.rounds`).

- [ ] **Step 1: Implement** the component, API change and form integration.
- [ ] **Step 2: Verify:** `npx tsc --noEmit -p tsconfig.app.json` (exit 0) and `npm run build` (succeeds).

---

### Task 10: HR tabs: Round Decisions, Final Approvals, Pending Approvals update (frontend)

**Files:**
- Create: `frontend/src/components/hr/RoundDecisionsTab.tsx`, `frontend/src/components/hr/FinalApprovalsTab.tsx`
- Modify: `frontend/src/lib/api.ts`, `frontend/src/components/hr/PendingApprovalsTab.tsx`, `frontend/src/components/AppSidebar.tsx`, `frontend/src/pages/HRDashboard.tsx`

**Interfaces:**
- `api` gains: `getPendingRoundStarts()`, `startRound(candidateRoundId)`, `getRoundDecisions()`, `decideRound(candidateRoundId, decision: "pass"|"fail", notes?)`, `getFinalApprovals()`, `finalDecision(candidateId, decision: "select"|"reject", notes?)`; each throws on non-2xx with the server `detail` as the message.
- Sidebar entries added after "Pending Approvals": "Round Decisions" (`?tab=decisions`), "Final Approvals" (`?tab=final`); `HRDashboard` switch gets the two cases.
- `PendingApprovalsTab` shows two sections: interview proposals (existing table plus a "Round" column from `round_name`) and "Exam rounds ready to start" (table with a Start button calling `startRound`).
- `RoundDecisionsTab`: table of work items with Pass and Fail buttons; Fail opens a confirm dialog ("a rejection email will be sent"); after Pass show a toast naming the next round or "moved to Final Approval"; if the response has `email_sent === false` show a warning toast. Exam rounds have a "View answers" action reusing the existing `api.getCandidateExamResults(candidateId)` call.
- `FinalApprovalsTab`: card per candidate with fit score, detailed score, each round's outcome and notes, a notes textarea, and Select / Reject buttons (Reject confirms); warning toast when `email_sent === false`.
- All mutations invalidate the relevant query keys (`pendingInterviews`, `pendingRoundStarts`, `roundDecisions`, `finalApprovals`).

- [ ] **Step 1: Implement** the API functions, the two tabs, the sidebar and dashboard wiring, and the Pending Approvals changes.
- [ ] **Step 2: Verify:** `npx tsc --noEmit -p tsconfig.app.json` (exit 0) and `npm run build`.

---

### Task 11: Candidate tracker, docs, and end-to-end check

**Files:**
- Create: `frontend/src/components/candidate/RoundTracker.tsx`
- Modify: `frontend/src/components/candidate/ApplicationsTab.tsx`, `backend/README.md`, `frontend/README.md`, `docs/superpowers/specs/2026-12-22-hiring-rounds-design.md` (apply the "Spec amendments" above)

**Interfaces:**
- `RoundTracker` props: `{ steps: {name: string; round_type: string; status: string}[]; pipelineStatus: string; currentRound: number | null; totalRounds: number }`. Renders a horizontal step list (done / current / upcoming / failed), the text "Round X of N", and a final banner for `selected` ("Selected") and `rejected` ("Not selected"). `ApplicationsTab` renders it per application and updates its `Application` interface with the new fields; the old interview/Meet-link block stays.
- READMEs: document the round model, the new endpoints, and the HR flow (replace the "How it works" description of a single interview; add the endpoints to the table).

- [ ] **Step 1: Implement** the tracker, `ApplicationsTab` update, spec amendments and README edits.
- [ ] **Step 2: Verify the build:** `npx tsc --noEmit -p tsconfig.app.json` and `npm run build`; backend: full `pytest -v` green.
- [ ] **Step 3: Manual end-to-end** (sample accounts from the Supabase setup, backend on 8000, frontend on 8080, sample PDF at `D:\HRMS\testdata\sample_resume.pdf`; Gemini and Google are real here): (1) HR creates a job with rounds Exam, HR Interview and checks the preview ends in Final Approval; (2) candidate applies, tracker shows "Round 1 of 2"; (3) HR starts the exam round in Pending Approvals, candidate receives the exam email, submits it; (4) HR passes it in Round Decisions; (5) HR approves the proposed interview slot, candidate gets the Meet link; (6) HR passes the HR round; candidate appears in Final Approvals; (7) HR selects; candidate tracker shows "Selected" and the selection email arrives; (8) delete the created calendar events afterwards. Expected: every transition happens only after the corresponding HR click, and the dashboard counters change accordingly.
- [ ] **Step 4: Legacy check:** confirm an old candidate (status `legacy`) still shows in Job Shortlists and that approving a legacy interview still creates the exam and emails as before (covered by the Task 6 test; verify once on the dev database if a legacy pending interview exists).
