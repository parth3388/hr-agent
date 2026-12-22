# Onboarding + Automation Design

**Date:** 2026-12-22
**Status:** approved in chat (option A)

## Intent

After HR selects a candidate, the app should carry the new hire from offer to the end of training, and everything that does not need a human decision should happen on its own. The owner is building this as a portfolio project, so it must work end to end on the live deployment.

## Goals

- A new-hire onboarding flow: offer acceptance with joining date, personal details, document upload, HR document review, Day 1, training progress.
- Automation of every non-decision step: emails, reminders, calendar scheduling, a daily HR report, AI exam scoring.

## Non-goals

- Payroll, bank account handling, e-signatures, offer letter PDFs.
- Multiple HR users with assignments, or a notification centre inside the app.

## Anti-goals (a failure even if it works)

- Removing or bypassing any HR approval click that exists today, except Pass/Fail: Start (exam round), interview slot approval, Select/Reject and training plan approval stay. The user chose option A ("HR approval clicks stay, everything else automatic") and then asked that Pass/Fail be decided from a pass percentage instead of a click (see "Pass criteria").
- Sending the same automatic email twice because the scheduler ran twice or the server restarted.
- A candidate seeing or changing another person's onboarding or documents.

## Approaches considered

1. **In-process scheduler (chosen):** APScheduler inside the FastAPI process runs the automation every 15 minutes. No extra infrastructure; the deployment runs one uvicorn worker. Every automatic email is recorded in an `automation_log` table with a unique key, so a second run or a restart sends nothing twice.
2. **Cron container calling an endpoint:** an extra service and a secret for the endpoint, with the same logic.
3. **GitHub Actions scheduled workflow:** depends on GitHub for every run, and runs can be delayed.

Document storage:
1. **Docker volume on the server (chosen):** files never leave the server; download only through authenticated endpoints.
2. Supabase Storage: needs a service key in the backend and bucket policies.
3. Google Drive: adds OAuth scopes the current token does not have.

## Pass criteria (replaces the Pass/Fail click)

- Each round gets a **pass percentage** (1-100, default 60) entered by HR in the rounds builder when the job is created. Existing rounds get 60.
- **Exam round:** when the candidate submits, Gemini scores the answers 0-100 against the questions. Score >= pass % → the round passes automatically (next round starts exactly as a Pass did before); below → fails automatically (rejection email as before).
- **Interview round:** after the interview HR enters an **interview score (0-100)** and optional notes instead of clicking Pass/Fail; the same rule decides. [my call: an interview has no machine score, so HR's score is the input]
- **Fallback:** if AI scoring fails, the exam round stays in Round Decisions marked "AI scoring failed" with a **Retry scoring** button and the old Pass/Fail buttons, so a candidate is never stuck.
- Round Decisions therefore lists only interview rounds waiting for a score and exam rounds whose scoring failed.

## Joining details (user request)

HR enters per job: training location, reporting time, and whom to meet (name, email, phone). The selection email, the offer-accepted confirmation (with the chosen joining date) and the Day 1 welcome email include them automatically. The Day 1 calendar invite uses the reporting time and location when given.

## The flow

1. HR clicks **Select** (unchanged). Automatically:
   - an onboarding record is created (`offer_sent`);
   - the selection email now says "log in to the portal to accept your offer and complete onboarding" with the portal link;
   - the AI training plan is created as today (waits for HR approval as today).
2. The candidate portal shows a **New Hire** tab:
   - **Accept offer** with a joining date (tomorrow to 90 days ahead), or **Decline** with an optional reason. Accept/decline emails HR automatically.
   - **Personal details:** phone, current address, emergency contact name and phone.
   - **Documents:** ID proof, address proof, highest education certificate, PAN card. PDF/JPG/PNG, max 5 MB each. Each shows Uploaded / Approved / Rejected (with reason); a rejected document can be uploaded again.
   - **Training:** once HR has approved the plan, the new hire ticks modules as done.
3. HR **Onboarding** tab: every new hire with status, joining date, documents approved (x of 4), training progress. Detail view: details, documents (view, Approve, Reject with reason). Reject emails the new hire automatically. When all four are approved the status becomes `documents_verified` and the new hire is emailed.
4. **Joining day (automatic):** when the joining date arrives (IST) and the offer is accepted: welcome email, a Google Calendar invite "Day 1 orientation & buddy intro" 10:00-11:00 IST for the new hire and HR, training plan moves to In Progress if approved, status `joined`. If documents are not all approved yet, Day 1 still happens and the HR digest flags it. [my call: do not block joining on paperwork]
5. **Training complete (automatic):** when every module is ticked, the plan becomes Completed, onboarding becomes `completed`, HR is emailed.

Onboarding status: `offer_sent → offer_accepted | offer_declined → documents_verified → joined → completed`. `joined` can come before `documents_verified`; `documents_verified` is then tracked by the document counts.

## Automation (no decisions)

| What | When | To |
|---|---|---|
| Not-selected email for screened-out applicants | right after scoring, once | candidate |
| AI exam score (0-100) and summary, then automatic pass/fail by the round's pass % | right after exam submit | candidate (next round or rejection), HR sees score |
| Exam reminder | exam link not used after 48 h, once | candidate |
| Offer reminder | no answer after 48 h, every 48 h, max 3 | candidate |
| Documents reminder | after acceptance, documents missing or rejected for 48 h, every 48 h, max 3 | new hire |
| Joining day actions | joining date, from 08:00 IST | new hire + HR |
| HR daily digest | 09:00 IST, only if something is pending | HR_EMAIL |

The digest lists counts and names for: interview slots to approve, exam rounds to start, rounds to decide, final approvals, training plans to approve, documents to review, new hires joining today and in the next 7 days, joiners with unverified documents.

Rules: an email is recorded in `automation_log` only when it was sent, so a failed send is retried on the next run. [my call] The scheduler is off unless `AUTOMATION_ENABLED=true` (set on the server; local dev and tests stay quiet). [my call]

## Constraints

- Existing behaviour and tests stay green; HR clicks unchanged.
- All candidate-facing endpoints check ownership with the login (token email must match the candidate's email; HR may act on anyone).
- Commit messages carry no Claude attribution line (user instruction).
- Tests never call Gemini, Google or real email.

## Left to the builder

Exact email wording, UI layout of the two tabs, digest formatting, validation messages.
