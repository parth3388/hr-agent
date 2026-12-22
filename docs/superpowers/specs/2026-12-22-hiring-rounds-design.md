# Multi-round hiring process: design

Status: approved in conversation (2026-12-22). Calls marked **[my call]** were filled in by the assistant and are open to change.

## Intent and why

Today a job is only a title and a description. Every candidate follows one fixed path: resume score, one interview (HR approves it), one exam. There is no notion of rounds, no record of where a candidate is, and nothing after the interview: nobody can select or reject a candidate.

The owner wants the hiring process defined **when the job is listed**: how many rounds there are and what each one is, with a **final approval after the HR round**. The point is a pipeline that looks and behaves like a real company's (screening to offer), with HR in control of every step, and candidates able to see which round they are in.

## Goals

- When creating a job, HR defines an ordered list of rounds.
- Each candidate moves through those rounds one at a time and always has a clear state.
- After the last round, the candidate goes to a **Final Approval** step where HR selects or rejects.
- Candidates see a round tracker ("Round 2 of 4") in their portal.
- Every step that contacts a candidate happens only after an explicit HR click (the existing human-in-the-loop rule).
- Existing data and the current flow keep working.

## Non-goals

- Offer letter generation, salary or negotiation
- Automatic grading of exams (HR reads answers and decides)
- Per-round custom scoring rubrics, multiple interviewers, rescheduling UI
- Editing a job's rounds after candidates have entered it
- Letting a below-threshold candidate skip into rounds (HR can still see them; no manual override in this version)

## Anti-goals (failure even if it technically works)

- A candidate gets an email or calendar invite without an HR action.
- A candidate can be in two rounds at once, or skip a round.
- Existing jobs and candidates break or disappear after the change.

## Process model

For every job the pipeline is:

```
Resume screening (automatic, always first)
   -> Round 1 .. Round N   (HR-configured, in order)
   -> Final Approval        (always last, fixed)
```

Round types HR can pick: **Online Exam**, **Technical Interview**, **HR Interview**. Each round has a name (defaults to the type's name, editable). Between 1 and 6 rounds. **[my call]** Final Approval always comes after the last configured round, wherever the HR Interview sits; the UI suggests putting the HR Interview last.

Default template when the form is left untouched, and for jobs that already exist: Online Exam, Technical Interview, HR Interview. **[my call]**

## Candidate lifecycle

Candidate pipeline status: `screened_out`, `in_round`, `final_approval`, `selected`, `rejected`.

1. **Resume upload.** Stage 1 fit score as today. Below 0.7: `screened_out` (visible to HR, no automation). At or above 0.7: the candidate is proposed for Round 1.
2. **Entering a round needs HR's click.** For Round 1 this is the existing Pending Approvals approval. For later rounds, **HR marking the previous round "Pass" is the approval to start the next one** (no second click). **[my call]**
3. **What starting a round does**, by type:
   - *Online Exam*: generate the job's exam (existing generator), create the candidate's one-time link, email it. The round is "awaiting result" once the candidate submits. HR reads the answers and decides.
   - *Technical Interview / HR Interview*: the existing agent finds a free calendar slot and creates a pending interview; HR approves it; Calendar event, Meet link and email follow (existing behavior). After the interview HR decides.
4. **HR decision per round: Pass or Fail** (with optional notes).
   - Pass: next round starts (step 3), or `final_approval` if it was the last.
   - Fail: `rejected`; a polite rejection email goes out after the HR confirms in a dialog. **[my call]**
5. **Final Approval.** HR sees the candidate's whole history (fit score, detailed analysis, each round's outcome and notes, exam answers) and picks **Select** (congratulations email, `selected`) or **Reject** (rejection email, `rejected`). The email is a congratulations message, not an offer letter.

A candidate is in exactly one round at a time. Round statuses: `pending_approval`, `scheduled` (interview booked or exam sent), `awaiting_decision`, `passed`, `failed`.

## Data model

New tables, plus small additions. There is no migration tool in the project; `create_all` does not alter existing tables, so a small idempotent startup step adds the new columns and backfills default rounds for existing jobs. **[my call]**

- `job_rounds`: `round_id`, `job_id`, `position` (1..N), `round_type`, `name`.
- `candidate_rounds`: `candidate_round_id`, `candidate_id`, `round_id`, `status`, `decision_notes`, `decided_at`, `created_at`. Links to the existing `pending_interviews` (new `candidate_round_id` column) and `candidate_exams` (new `candidate_round_id` column).
- `candidates`: new `pipeline_status` (default `in_round` for old rows that have interviews, otherwise `screened_out`/`in_round` by score, see backfill) and `final_notes`.
- Backfill for existing data: each existing job gets the default rounds; existing candidates keep working, with their current interview or exam attached to the matching round where one exists. Anything ambiguous stays visible to HR.

## API

- `POST /jobs`: optional `rounds: [{round_type, name?}]`; default template if omitted. `GET /jobs` and `/jobs/{id}` include `rounds`.
- `GET /candidates/{id}/rounds`: the candidate's round history.
- `POST /candidate-rounds/{id}/decision`: `{decision: "pass"|"fail", notes?}`.
- `GET /round-decisions`: candidate rounds waiting on an HR decision.
- `GET /final-approvals` and `POST /candidates/{id}/final-decision`: `{decision: "select"|"reject", notes?}`.
- `GET /my-applications/{email}` additionally returns `pipeline_status`, `current_round`, `total_rounds`, and a `rounds` list (name, type, status) for the tracker.
- Existing endpoints (`/pending-interviews`, approve, exam endpoints) keep their paths; pending interviews also report the round name.

## Frontend

- **Job Management**: a "Hiring Process" builder in the create-job form (add, remove, reorder rounds; choose type; edit name), with a live preview ending in the fixed "Final Approval".
- **HR dashboard**: a **Round Decisions** tab (candidates waiting on Pass/Fail) and a **Final Approvals** tab (full history, Select/Reject). Pending Approvals shows the round name.
- **Candidate portal**: Applications shows a step tracker with the current round highlighted and the final result when decided.
- The Analytics counters (`offer_sent`, etc.) are fed from `pipeline_status`. **[my call]**

## Constraints

- Gemini free tier: no new LLM calls are added per decision; only the existing exam generation and slot-finding agent run.
- Gmail and Calendar tokens as already set up.
- The backend has no real auth on HR endpoints yet (known limitation); this feature adds endpoints in the same state. It must not make that worse in other ways.

## Approaches considered

1. **Rounds as data (chosen):** `job_rounds` and `candidate_rounds` tables; the pipeline is driven by the configured list. More work, but it is what lets HR define rounds per job and gives a clean tracker and history.
2. **A fixed three-step pipeline in code:** much less work, but cannot honor "decide the rounds when listing the job".
3. **Rounds stored as JSON on the job and a counter on the candidate:** fewer tables, but per-round history, notes and links to interviews and exams become awkward.

## Left to the builder

- Exact wording of the rejection and congratulations emails.
- Visual layout of the round builder and tracker.
- Names of the default rounds.
- Validation messages and empty states.

## Amendments made during planning

- Added pipeline status `legacy` so pre-existing candidates and their approvals keep working unchanged (an interview with no `candidate_round_id` runs the old approval workflow).
- Exam rounds have no calendar item, so the first exam round needs its own HR start click: `GET /pending-round-starts` lists them, `POST /candidate-rounds/{id}/start` starts them.
- HR can only decide an exam round when it is `awaiting_decision` (the candidate submitted); an interview round when it is `scheduled`.
