from fastapi import FastAPI, Depends, HTTPException, UploadFile, File, Form, BackgroundTasks
from fastapi.responses import FileResponse
from contextlib import asynccontextmanager
from sqlalchemy.orm import Session
from pydantic import EmailStr
import pypdf
import io
from typing import List, Any , Dict
from datetime import datetime, timezone, timedelta
import pytz 

from . import crud, models, schemas
from .database import SessionLocal, engine, get_db, create_db_and_tables
from . import chat
from . import rounds, round_actions, training, auth, onboarding, automation, shortlisting
from .auth import CurrentUser

HR_ONLY = [Depends(auth.require_hr)]

from .agent import app as agent_app
from .agent import run_approval_workflow
from langchain_core.messages import HumanMessage

create_db_and_tables()

@asynccontextmanager
async def _lifespan(_app):
    # Reminders, joining-day actions and the HR digest run only where enabled (the server).
    if _settings.AUTOMATION_ENABLED:
        automation.start_scheduler()
    yield
    automation.stop_scheduler()

app = FastAPI(
    title="AI Recruitment Manager API",
    description="Grand Project: 2-Stage Scoring",
    version="1.0.0",
    lifespan=_lifespan,
)

# --- ADD CORS MIDDLEWARE ---
from fastapi.middleware.cors import CORSMiddleware
from .config import settings as _settings, cors_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(_settings.FRONTEND_URL, _settings.DOMAIN),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/")
def read_root():
    return {"message": "Welcome to the AI Recruitment Manager API"}

# ==================
# Job Endpoints
# ==================

def _job_with_joining(job: models.Job) -> dict:
    out = schemas.Job.model_validate(job).model_dump()
    out["joining_details"] = schemas.JoiningDetails.model_validate(job).model_dump()
    return out

@app.post("/jobs", response_model=schemas.JobWithJoining, status_code=201, dependencies=HR_ONLY)
def create_new_job(job: schemas.JobCreate, db: Session = Depends(get_db)):
    return _job_with_joining(crud.create_job(db=db, job=job))

def _job_or_404(db: Session, job_id: int) -> models.Job:
    job = crud.get_job(db, job_id=job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job

@app.get("/jobs/{job_id}/joining-details", response_model=schemas.JoiningDetails, dependencies=HR_ONLY)
def get_joining_details(job_id: int, db: Session = Depends(get_db)):
    return _job_or_404(db, job_id)

@app.put("/jobs/{job_id}/joining-details", response_model=schemas.JoiningDetails, dependencies=HR_ONLY)
def set_joining_details(job_id: int, body: schemas.JoiningDetails, db: Session = Depends(get_db)):
    """Replace the job's joining details (used in the selection, offer and Day 1 emails)."""
    job = _job_or_404(db, job_id)
    for field, value in body.model_dump().items():
        setattr(job, field, value)
    db.commit()
    db.refresh(job)
    return job

@app.get("/jobs", response_model=List[schemas.Job])
def read_all_jobs(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    return crud.get_jobs(db, skip=skip, limit=limit)

@app.get("/jobs/{job_id}", response_model=schemas.Job)
def read_one_job(job_id: int, db: Session = Depends(get_db)):
    db_job = crud.get_job(db, job_id=job_id)
    if db_job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return db_job

# ==================
# Candidate Endpoints
# ==================

@app.post("/jobs/{job_id}/candidates", response_model=schemas.Candidate, status_code=201)
def upload_candidate_resume(
    job_id: int,
    background_tasks: BackgroundTasks,
    name: str = Form(...),
    email: EmailStr = Form(...),
    resume: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(auth.get_current_user),
):
    auth.require_self_or_hr(user, email)
    # 1. Check job
    db_job = crud.get_job(db, job_id=job_id)
    if db_job is None:
        raise HTTPException(status_code=404, detail="Job not found")
        
    # 2. Check PDF
    if resume.content_type != "application/pdf":
        raise HTTPException(status_code=400, detail="Invalid file type. Only PDFs are accepted.")

    # 3. Read PDF
    try:
        resume_bytes = resume.file.read()
        pdf_reader = pypdf.PdfReader(io.BytesIO(resume_bytes))
        raw_text = ""
        for page in pdf_reader.pages:
            raw_text += page.extract_text()
        if not raw_text:
             raise HTTPException(status_code=400, detail="Could not extract text from PDF.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error processing PDF: {str(e)}")

    # 4. Create candidate (this runs the FAST vector score)
    candidate_data = schemas.CandidateCreate(job_id=job_id, name=name, email=email)
    db_candidate = crud.create_candidate(
        db=db, 
        candidate=candidate_data, 
        resume_text=raw_text
    )
    
    if db_candidate is None:
        raise HTTPException(status_code=500, detail="Could not create candidate.")
        
    # 5. --- AUTOMATIC SHORTLISTING: resume match + optional GitHub score ---
    try:
        shortlisting.screen(db, db_candidate, resume_bytes)
    except Exception as exc:  # never block an application on scoring
        db.rollback()
        print(f"Shortlisting failed for candidate {db_candidate.candidate_id}: {exc}")

    # 6. --- ROUND PIPELINE + DEEP ANALYSIS ---
    first_round = rounds.begin_pipeline(db, db_candidate)
    if first_round is None:
        background_tasks.add_task(automation.send_screened_out_email, db_candidate.candidate_id)
    else:
        # Exam rounds wait for HR's "start"; interview rounds ask the agent for a slot now.
        if first_round.job_round.round_type != "exam":
            background_tasks.add_task(round_actions.propose_interview, first_round.candidate_round_id)
        background_tasks.add_task(crud.run_deep_analysis_task, db_candidate.candidate_id, db_job.job_id)

    return db_candidate

@app.get("/jobs/{job_id}/candidates", response_model=List[schemas.Candidate], dependencies=HR_ONLY)
def read_job_candidates(job_id: int, db: Session = Depends(get_db)):
    db_job = crud.get_job(db, job_id=job_id)
    if db_job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    candidates = crud.get_candidates_for_job(db, job_id=job_id)
    return candidates

# --- NEW ENDPOINT FOR FRONTEND ---
@app.get("/candidates/{candidate_id}/analysis", response_model=schemas.CandidateAnalysis, dependencies=HR_ONLY)
def get_candidate_analysis(candidate_id: int, db: Session = Depends(get_db)):
    """
    FOR HR DASHBOARD: Get the detailed Nirmaan.HR analysis for a single candidate.
    """
    db_candidate = crud.get_candidate(db, candidate_id=candidate_id)
    if not db_candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")
        
    return {
        "status": db_candidate.deep_analysis_status,
        "detailed_score": db_candidate.detailed_score,
        "detailed_validation": db_candidate.detailed_validation,
        "detailed_recommendation": db_candidate.detailed_recommendation
    }
    
# ==================
# Shortlist Endpoint
# ==================
@app.get("/jobs/{job_id}/shortlist", response_model=List[schemas.Candidate], dependencies=HR_ONLY)
def get_job_shortlist(job_id: int, min_score: float = 0.7, db: Session = Depends(get_db)):
    db_job = crud.get_job(db, job_id=job_id)
    if db_job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    candidates = crud.get_shortlisted_candidates(db, job_id=job_id, min_score=min_score)
    return candidates

# ==================
# HITL Endpoints
# ==================
@app.get("/pending-interviews", response_model=List[schemas.PendingInterview], dependencies=HR_ONLY)
def list_pending_interviews(db: Session = Depends(get_db)):
    return crud.get_pending_interviews(db)

@app.post("/pending-interviews/{interview_id}/approve", response_model=schemas.PendingInterview, dependencies=HR_ONLY)
def approve_interview(
    interview_id: int, 
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    db_interview = crud.get_pending_interview(db, interview_id)
    if not db_interview:
        raise HTTPException(status_code=404, detail="Interview not found")
    if db_interview.status != 'pending':
        raise HTTPException(status_code=400, detail="Interview not in pending state")

    db_interview = crud.update_interview_status(db, interview_id, "approved")
    background_tasks.add_task(run_approval_workflow, interview_id)
    return db_interview

# ==================
# Candidate Portal Endpoints
# ==================
@app.get("/my-applications/{email}", response_model=List[schemas.Application])
def my_applications(email: str, db: Session = Depends(get_db),
                    user: CurrentUser = Depends(auth.get_current_user)):
    """FOR CANDIDATE PORTAL: all applications (with interview status) for an email."""
    auth.require_self_or_hr(user, email)
    return crud.get_applications_by_email(db, email)

@app.get("/candidate-status", response_model=List[schemas.Application])
def candidate_status(email: str, db: Session = Depends(get_db),
                     user: CurrentUser = Depends(auth.get_current_user)):
    """Same data as /my-applications/{email}, with the email as a query parameter."""
    auth.require_self_or_hr(user, email)
    return crud.get_applications_by_email(db, email)

# ==================
# Hiring Round Endpoints
# ==================
def _round_error(exc: Exception) -> HTTPException:
    if isinstance(exc, rounds.RoundNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, rounds.InvalidTransition):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=502, detail=str(exc))

@app.get("/pending-round-starts", response_model=List[schemas.RoundWorkItem], dependencies=HR_ONLY)
def pending_round_starts(db: Session = Depends(get_db)):
    """Exam rounds waiting for HR to start them."""
    return crud.get_round_work_items(db, "start")

@app.post("/candidate-rounds/{candidate_round_id}/start", response_model=schemas.CandidateRoundOut, dependencies=HR_ONLY)
def start_candidate_round(candidate_round_id: int, db: Session = Depends(get_db)):
    try:
        cr = rounds.start_round(db, candidate_round_id)
    except (rounds.InvalidTransition, round_actions.ActionFailed) as exc:
        raise _round_error(exc)
    return crud.round_to_dict(cr)

@app.get("/round-decisions", response_model=List[schemas.RoundWorkItem], dependencies=HR_ONLY)
def round_decisions(db: Session = Depends(get_db)):
    """Rounds waiting for HR's Pass / Fail."""
    return crud.get_round_work_items(db, "decision")

@app.post("/candidate-rounds/{candidate_round_id}/decision", response_model=schemas.DecisionOut, dependencies=HR_ONLY)
def decide_candidate_round(
    candidate_round_id: int,
    body: schemas.DecisionIn,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    try:
        result = rounds.decide_round(db, candidate_round_id, body.decision, body.notes)
    except (rounds.InvalidTransition, round_actions.ActionFailed) as exc:
        raise _round_error(exc)
    next_round = result.next_round
    if next_round is not None and next_round.job_round.round_type != "exam":
        background_tasks.add_task(round_actions.propose_interview, next_round.candidate_round_id)
    return {
        "candidate_round": crud.round_to_dict(result.candidate_round),
        "next_round": crud.round_to_dict(next_round) if next_round else None,
        "pipeline_status": result.pipeline_status,
        "email_sent": result.email_sent,
    }

@app.post("/candidate-rounds/{candidate_round_id}/score", response_model=schemas.DecisionOut, dependencies=HR_ONLY)
def score_candidate_round(
    candidate_round_id: int,
    body: schemas.ScoreIn,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Interview rounds: HR enters a 0-100 score; the round's pass % decides pass/fail."""
    try:
        result = rounds.score_interview(db, candidate_round_id, body.score, body.notes)
    except (rounds.InvalidTransition, round_actions.ActionFailed) as exc:
        raise _round_error(exc)
    next_round = result.next_round
    if next_round is not None and next_round.job_round.round_type != "exam":
        background_tasks.add_task(round_actions.propose_interview, next_round.candidate_round_id)
    return {
        "candidate_round": crud.round_to_dict(result.candidate_round),
        "next_round": crud.round_to_dict(next_round) if next_round else None,
        "pipeline_status": result.pipeline_status,
        "email_sent": result.email_sent,
    }

@app.post("/candidate-rounds/{candidate_round_id}/rescore", dependencies=HR_ONLY)
def rescore_candidate_round(candidate_round_id: int, background_tasks: BackgroundTasks,
                            db: Session = Depends(get_db)):
    """Exam rounds whose AI scoring failed: try the AI scoring again."""
    try:
        rounds.prepare_rescore(db, candidate_round_id)
    except rounds.InvalidTransition as exc:
        raise _round_error(exc)
    background_tasks.add_task(rounds.auto_score_exam, candidate_round_id)
    return {"ai_status": "pending"}

@app.get("/candidates/{candidate_id}/rounds", response_model=List[schemas.CandidateRoundOut], dependencies=HR_ONLY)
def candidate_rounds(candidate_id: int, db: Session = Depends(get_db)):
    return crud.get_candidate_rounds(db, candidate_id)

@app.post("/candidates/{candidate_id}/screening-status", response_model=schemas.Candidate, dependencies=HR_ONLY)
def override_screening_status(candidate_id: int, body: schemas.ScreeningOverrideIn, background_tasks: BackgroundTasks,
                              db: Session = Depends(get_db), user: CurrentUser = Depends(auth.get_current_user)):
    """HR override of the automatic decision: Move to Shortlist / Put On Hold / Reject."""
    try:
        candidate, started = rounds.override_screening(db, candidate_id, body.status, user.email or "HR")
    except rounds.InvalidTransition as exc:
        raise _round_error(exc)
    except rounds.RoundNotFound as exc:
        raise _round_error(exc)
    if started is not None and started.job_round.round_type != "exam":
        background_tasks.add_task(round_actions.propose_interview, started.candidate_round_id)
    if candidate.pipeline_status == "screened_out":
        background_tasks.add_task(automation.send_screened_out_email, candidate.candidate_id)
    return candidate

@app.get("/final-approvals", response_model=List[schemas.FinalApprovalItem], dependencies=HR_ONLY)
def final_approvals(db: Session = Depends(get_db)):
    return crud.get_final_approvals(db)

@app.post("/candidates/{candidate_id}/final-decision", response_model=schemas.FinalDecisionOut, dependencies=HR_ONLY)
def final_decision(
    candidate_id: int,
    body: schemas.FinalDecisionIn,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    try:
        result = rounds.final_decision(db, candidate_id, body.decision, body.notes)
    except rounds.InvalidTransition as exc:
        raise _round_error(exc)
    if result.candidate.pipeline_status == "selected":
        # Hired: onboarding starts, and AI gap analysis builds a training plan that HR must approve.
        onboarding.start(db, candidate_id)
        background_tasks.add_task(training.create_plan_task, candidate_id)
    return {"pipeline_status": result.candidate.pipeline_status, "email_sent": result.email_sent}

# ==================
# Onboarding Endpoints
# ==================
def _onboarding_or_404(db: Session, onboarding_id: int) -> models.Onboarding:
    ob = db.get(models.Onboarding, onboarding_id)
    if ob is None:
        raise HTTPException(status_code=404, detail="Onboarding not found")
    return ob

def _own_onboarding(db: Session, onboarding_id: int, user: CurrentUser) -> models.Onboarding:
    ob = _onboarding_or_404(db, onboarding_id)
    auth.require_self_or_hr(user, ob.candidate.email)
    return ob

def _onboarding_action(fn, db: Session, *args) -> dict:
    try:
        return onboarding.to_out(db, fn(db, *args))
    except onboarding.InvalidState as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except onboarding.InvalidJoiningDate as exc:
        raise HTTPException(status_code=422, detail=str(exc))

@app.get("/my-onboarding", response_model=List[schemas.OnboardingOut])
def my_onboarding(db: Session = Depends(get_db), user: CurrentUser = Depends(auth.get_current_user)):
    """The signed-in new hire's onboarding (one per job they were selected for)."""
    return [onboarding.to_out(db, ob) for ob in onboarding.for_email(db, user.email)]

@app.post("/onboardings/{onboarding_id}/accept", response_model=schemas.OnboardingOut)
def accept_offer(onboarding_id: int, body: schemas.AcceptOfferIn, db: Session = Depends(get_db),
                 user: CurrentUser = Depends(auth.get_current_user)):
    ob = _own_onboarding(db, onboarding_id, user)
    return _onboarding_action(onboarding.accept, db, ob, body.joining_date)

@app.post("/onboardings/{onboarding_id}/decline", response_model=schemas.OnboardingOut)
def decline_offer(onboarding_id: int, body: schemas.DeclineOfferIn, db: Session = Depends(get_db),
                  user: CurrentUser = Depends(auth.get_current_user)):
    ob = _own_onboarding(db, onboarding_id, user)
    return _onboarding_action(onboarding.decline, db, ob, body.reason)

@app.put("/onboardings/{onboarding_id}/details", response_model=schemas.OnboardingOut)
def update_onboarding_details(onboarding_id: int, body: schemas.OnboardingDetailsIn,
                              db: Session = Depends(get_db),
                              user: CurrentUser = Depends(auth.get_current_user)):
    ob = _own_onboarding(db, onboarding_id, user)
    return _onboarding_action(onboarding.update_details, db, ob, body.model_dump(exclude_unset=True))

def _document_error(exc: Exception) -> HTTPException:
    if isinstance(exc, onboarding.InvalidState):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, onboarding.DocumentTooLarge):
        return HTTPException(status_code=413, detail=str(exc))
    if isinstance(exc, onboarding.DocumentNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))

_DOC_ERRORS = (onboarding.InvalidState, onboarding.BadDocument, onboarding.DocumentTooLarge,
               onboarding.DocumentNotFound)

@app.post("/onboardings/{onboarding_id}/documents", response_model=schemas.OnboardingOut)
async def upload_onboarding_document(
    onboarding_id: int,
    doc_type: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(auth.get_current_user),
):
    """New hire uploads one document (PDF/JPG/PNG, max 5 MB); a re-upload replaces it."""
    ob = _own_onboarding(db, onboarding_id, user)
    data = await file.read(onboarding.MAX_DOC_BYTES + 1)
    try:
        onboarding.save_document(db, ob, doc_type, file.filename, data)
    except _DOC_ERRORS as exc:
        raise _document_error(exc)
    return onboarding.to_out(db, ob)

@app.get("/onboardings/{onboarding_id}/documents/{doc_type}")
def download_onboarding_document(onboarding_id: int, doc_type: str, db: Session = Depends(get_db),
                                 user: CurrentUser = Depends(auth.get_current_user)):
    ob = _own_onboarding(db, onboarding_id, user)
    try:
        doc = onboarding.get_document(db, ob, doc_type)
    except _DOC_ERRORS as exc:
        raise _document_error(exc)
    return FileResponse(onboarding.document_path(doc), media_type=doc.content_type, filename=doc.filename,
                        content_disposition_type="inline", headers={"X-Content-Type-Options": "nosniff"})

@app.post("/onboardings/{onboarding_id}/documents/{doc_type}/approve", response_model=schemas.OnboardingOut,
          dependencies=HR_ONLY)
def approve_onboarding_document(onboarding_id: int, doc_type: str, db: Session = Depends(get_db)):
    ob = _onboarding_or_404(db, onboarding_id)
    try:
        return onboarding.to_out(db, onboarding.approve_document(db, ob, doc_type))
    except _DOC_ERRORS as exc:
        raise _document_error(exc)

@app.post("/onboardings/{onboarding_id}/documents/{doc_type}/reject", response_model=schemas.OnboardingOut,
          dependencies=HR_ONLY)
def reject_onboarding_document(onboarding_id: int, doc_type: str, body: schemas.RejectDocumentIn,
                               db: Session = Depends(get_db)):
    ob = _onboarding_or_404(db, onboarding_id)
    try:
        return onboarding.to_out(db, onboarding.reject_document(db, ob, doc_type, body.reason))
    except _DOC_ERRORS as exc:
        raise _document_error(exc)

@app.post("/onboardings/{onboarding_id}/training/{index}/toggle", response_model=schemas.OnboardingOut)
def toggle_training_module(onboarding_id: int, index: int, db: Session = Depends(get_db),
                           user: CurrentUser = Depends(auth.get_current_user)):
    """New hire (or HR) ticks or unticks one module of the approved training plan."""
    ob = _own_onboarding(db, onboarding_id, user)
    try:
        return onboarding.to_out(db, onboarding.toggle_training(db, ob, index))
    except onboarding.InvalidState as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except training.ModuleNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))

@app.post("/automation/run", dependencies=HR_ONLY)
def run_automation_now(db: Session = Depends(get_db)):
    """Run reminders, joining-day actions and the digest now (normally every 15 minutes)."""
    return automation.run_all(db, datetime.now(automation.IST))

@app.get("/onboardings", response_model=List[schemas.OnboardingOut], dependencies=HR_ONLY)
def list_onboardings(db: Session = Depends(get_db)):
    obs = db.query(models.Onboarding).order_by(models.Onboarding.onboarding_id.desc()).all()
    return [onboarding.to_out(db, ob) for ob in obs]

@app.get("/onboardings/{onboarding_id}", response_model=schemas.OnboardingOut, dependencies=HR_ONLY)
def get_onboarding(onboarding_id: int, db: Session = Depends(get_db)):
    return onboarding.to_out(db, _onboarding_or_404(db, onboarding_id))

# ==================
# Training Plan Endpoints
# ==================
def _plan_out(plan: models.TrainingPlan) -> dict:
    return {
        "plan_id": plan.plan_id, "candidate_id": plan.candidate_id,
        "candidate_name": plan.candidate.name, "job_id": plan.job_id, "job_title": plan.job.title,
        "path": plan.path, "skill_gaps": plan.skill_gaps, "modules": plan.modules,
        "total_duration_days": plan.total_duration_days, "summary": plan.summary,
        "status": plan.status, "approved_by": plan.approved_by, "approved_at": plan.approved_at,
    }

def _get_plan(db: Session, plan_id: int) -> models.TrainingPlan:
    plan = db.get(models.TrainingPlan, plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Training plan not found")
    return plan

def _plan_action(fn, *args) -> dict:
    try:
        return _plan_out(fn(*args))
    except training.InvalidPlanState as exc:
        raise HTTPException(status_code=409, detail=str(exc))

@app.get("/training-plans", response_model=List[schemas.TrainingPlanOut], dependencies=HR_ONLY)
def list_training_plans(db: Session = Depends(get_db)):
    plans = db.query(models.TrainingPlan).order_by(models.TrainingPlan.plan_id.desc()).all()
    return [_plan_out(p) for p in plans]

@app.post("/training-plans/seed-demo", response_model=List[schemas.TrainingPlanOut], dependencies=HR_ONLY)
def seed_training_demo(db: Session = Depends(get_db)):
    return [_plan_out(p) for p in training.seed_demo(db)]

@app.get("/training-plans/{plan_id}", response_model=schemas.TrainingPlanOut, dependencies=HR_ONLY)
def get_training_plan(plan_id: int, db: Session = Depends(get_db)):
    return _plan_out(_get_plan(db, plan_id))

@app.put("/training-plans/{plan_id}", response_model=schemas.TrainingPlanOut, dependencies=HR_ONLY)
def edit_training_plan(plan_id: int, body: schemas.TrainingPlanUpdate, db: Session = Depends(get_db)):
    plan = _get_plan(db, plan_id)
    return _plan_action(training.update_modules, db, plan, [m.model_dump() for m in body.modules])

@app.post("/training-plans/{plan_id}/switch-general", response_model=schemas.TrainingPlanOut, dependencies=HR_ONLY)
def switch_training_general(plan_id: int, db: Session = Depends(get_db)):
    return _plan_action(training.switch_to_general, db, _get_plan(db, plan_id))

@app.post("/training-plans/{plan_id}/approve", response_model=schemas.TrainingPlanOut, dependencies=HR_ONLY)
def approve_training_plan(plan_id: int, body: schemas.TrainingApproveIn, db: Session = Depends(get_db),
                          user: CurrentUser = Depends(auth.require_hr)):
    # who approved comes from the login, not from the request body
    return _plan_action(training.approve, db, _get_plan(db, plan_id), user.email or "HR")

@app.post("/training-plans/{plan_id}/progress", response_model=schemas.TrainingPlanOut, dependencies=HR_ONLY)
def progress_training_plan(plan_id: int, db: Session = Depends(get_db)):
    return _plan_action(training.advance, db, _get_plan(db, plan_id))

# ==================
# Feedback Endpoint
# ==================
@app.post("/jobs/{job_id}/candidates/{candidate_id}/feedback", response_model=schemas.Feedback, dependencies=HR_ONLY)
def submit_feedback(
    job_id: int,
    candidate_id: int,
    feedback_data: schemas.FeedbackBase,
    db: Session = Depends(get_db)
):
    db_candidate = crud.get_candidate(db, candidate_id=candidate_id)
    if not db_candidate or db_candidate.job_id != job_id:
        raise HTTPException(status_code=404, detail="Candidate not found for this job")

    feedback_to_create = schemas.FeedbackCreate(
        job_id=job_id,
        candidate_id=candidate_id,
        agent_score=db_candidate.fit_score,
        hr_decision=feedback_data.hr_decision,
        hr_comments=feedback_data.hr_comments
    )
    return crud.create_feedback(db=db, feedback=feedback_to_create)

@app.post("/hr/chat-analytics", response_model=schemas.ChatResponse)
def chat_with_database(
    chat_request: schemas.ChatRequest, 
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(auth.require_hr),
):
    """
    FOR HR DASHBOARD: Allows HR to ask natural language questions
    about the database.
    """
    
    # We are now secure and know this is an HR admin
    print(f"Chat request from HR user: {current_user.email}")
    
    try:
        answer = chat.run_chat_analytics(
            question=chat_request.question,
            chat_history_dicts=[msg.dict() for msg in chat_request.chat_history]
        )
        return {"answer": answer}
        
    except Exception as e:
        print(f"Error in chat analytics endpoint: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/exam/{token}", response_model=schemas.CandidateExamData)
def get_exam_for_candidate(token: str, db: Session = Depends(get_db)):
    """
    FOR CANDIDATE: Fetch the exam questions using a unique token.
    """
    db_exam = crud.get_candidate_exam_by_token(db, token)
    
    if not db_exam or db_exam.status != 'pending':
        raise HTTPException(status_code=404, detail="Exam not found or already completed")
    
    # Get the master exam questions
    master_exam = crud.get_exam(db, db_exam.exam_id)
    if not master_exam:
        raise HTTPException(status_code=500, detail="Exam data missing")
        
    # Get the job title
    job = crud.get_job(db, master_exam.job_id)

    return {
        "candidate_exam_id": db_exam.candidate_exam_id,
        "status": db_exam.status,
        "job_title": job.title if job else "Test",
        "questions": master_exam.questions.get("questions", [])
    }

@app.post("/exam/{token}/submit")
def submit_exam_answers(
    token: str, 
    answers: schemas.CandidateExamAnswers,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """
    FOR CANDIDATE: Submit their answers to the exam.
    """
    db_exam = crud.submit_candidate_exam(db, token, answers.answers)
    
    if not db_exam:
        raise HTTPException(status_code=404, detail="Exam not found or already submitted")
    if db_exam.candidate_round_id:
        # AI scores the answers and the round's pass % decides pass/fail
        background_tasks.add_task(rounds.auto_score_exam, db_exam.candidate_round_id)
        
    return {"message": "Exam submitted successfully!"}


@app.get("/hr/candidate-exams/{candidate_id}", response_model=List[schemas.CandidateExamResult], dependencies=HR_ONLY)
def get_candidate_exam_results(
    candidate_id: int, 
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(auth.require_hr),
):
    """
    FOR HR: Get all completed exam results for a candidate.
    """
    results = crud.get_candidate_exam_results(db, candidate_id)
    
    processed_results = []
    for result in results:
        # Get master questions and job title for context
        master_exam = crud.get_exam(db, result.exam_id)
        job = crud.get_job(db, master_exam.job_id) if master_exam else None
        
        processed_results.append({
            "submitted_at": result.submitted_at,
            "job_title": job.title if job else "N/A",
            "questions": master_exam.questions.get("questions", []) if master_exam else [],
            "answers": result.answers
        })
        
    return processed_results

@app.get("/analytics/dashboard", response_model=schemas.DashboardMetrics, dependencies=HR_ONLY)
def get_analytics_dashboard(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(auth.require_hr),
):
    """
    FOR HR DASHBOARD: Get aggregated metrics for the analytics dashboard.
    """
    pipeline = crud.get_pipeline_metrics(db)
    score_dist = crud.get_score_distribution(db)
    job_metrics = crud.get_job_metrics(db)
    
    return {
        "pipeline": pipeline,
        "score_distribution": score_dist,
        "job_metrics": job_metrics # <-- FIXED: Changed key from "jobs" to "job_metrics"
    }