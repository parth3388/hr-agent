from sqlalchemy.orm import Session
from sqlalchemy import func, text
from . import models, schemas
from .parsing import get_job_parser_chain, get_resume_parser_chain
from langchain_google_genai import GoogleGenerativeAIEmbeddings
import numpy as np
from .config import settings
from .database import SessionLocal # <-- IMPORT FOR BACKGROUND TASK
import secrets
# --- IMPORT THE NEW NIRMAAN SCORER ---
from .nirmaan_scorer import get_detailed_analysis
from typing import Optional, Any, List, Dict
# Load embedding model
embedding_model = GoogleGenerativeAIEmbeddings(
    model="models/gemini-embedding-001",
    google_api_key=settings.GOOGLE_API_KEY.get_secret_value(),
    output_dimensionality=768,
)

def _create_embedding(text: str) -> list[float]:
    return embedding_model.embed_query(text)

# ==================
# Job CRUD
# ==================

def get_job(db: Session, job_id: int):
    return db.query(models.Job).filter(models.Job.job_id == job_id).first()

def get_job_rounds(db: Session, job_id: int) -> List[models.JobRound]:
    return (db.query(models.JobRound)
              .filter(models.JobRound.job_id == job_id)
              .order_by(models.JobRound.position)
              .all())

def get_jobs(db: Session, skip: int = 0, limit: int = 100):
    return db.query(models.Job).offset(skip).limit(limit).all()

def create_job(db: Session, job: schemas.JobCreate):
    parser_chain = get_job_parser_chain()
    parsed_data = parser_chain.invoke({"text": job.description_text})
    embedding = _create_embedding(job.description_text)
    
    db_job = models.Job(
        title=job.title,
        description_text=job.description_text,
        requirements_structured=parsed_data.dict(),
        embedding=embedding,
        **schemas.JoiningDetails.model_validate(job.model_dump()).model_dump(),
    )
    db.add(db_job)
    db.flush()  # job_id needed for the rounds

    default_names = dict(models.DEFAULT_ROUNDS)
    requested = job.rounds or [schemas.RoundIn(round_type=t, name=n) for t, n in models.DEFAULT_ROUNDS]
    for position, r in enumerate(requested, start=1):
        db.add(models.JobRound(
            job_id=db_job.job_id,
            position=position,
            round_type=r.round_type,
            name=(r.name or "").strip() or default_names[r.round_type],
            pass_percent=r.pass_percent,
        ))
    db.commit()
    db.refresh(db_job)
    return db_job

# ==================
# Candidate CRUD
# ==================

def get_candidate(db: Session, candidate_id: int):
    return db.query(models.Candidate).filter(models.Candidate.candidate_id == candidate_id).first()

def get_candidates_for_job(db: Session, job_id: int, skip: int = 0, limit: int = 100):
    return db.query(models.Candidate)\
             .filter(models.Candidate.job_id == job_id)\
             .order_by(models.Candidate.final_score.desc().nullslast(),
                       models.Candidate.fit_score.desc().nullslast())\
             .offset(skip)\
             .limit(limit)\
             .all()

def create_candidate(db: Session, candidate: schemas.CandidateCreate, resume_text: str):
    # 1. Get job
    db_job = get_job(db, job_id=candidate.job_id)
    if not db_job or db_job.embedding is None:
        return None 

    # 2. Parse resume
    parser_chain = get_resume_parser_chain()
    parsed_data = parser_chain.invoke({"text": resume_text})
    
    # 3. Create resume embedding
    embedding = _create_embedding(resume_text)
    
    # 4. Calculate FAST vector fit_score
    job_embedding = np.array(db_job.embedding)
    candidate_embedding = np.array(embedding)
    
    norm_job = np.linalg.norm(job_embedding)
    norm_cand = np.linalg.norm(candidate_embedding)
    
    if norm_job == 0 or norm_cand == 0:
        fit_score = 0.0
    else:
        cos_sim = np.dot(job_embedding, candidate_embedding) / (norm_job * norm_cand)
        fit_score = float(cos_sim)

    db_candidate = models.Candidate(
        job_id=candidate.job_id,
        name=candidate.name,
        email=candidate.email,
        resume_raw_text=resume_text,
        skills_parsed=parsed_data.dict(),
        embedding=embedding,
        fit_score=fit_score,
        deep_analysis_status='pending' # Set status for new task
    )
    db.add(db_candidate)
    db.commit()
    db.refresh(db_candidate)
    return db_candidate

def get_shortlisted_candidates(db: Session, job_id: int, min_score: float = 0.7):
    return db.query(models.Candidate)\
             .filter(models.Candidate.job_id == job_id)\
             .filter(models.Candidate.fit_score >= min_score)\
             .order_by(models.Candidate.fit_score.desc())\
             .all()

# --- NEW FUNCTION FOR DEEP ANALYSIS ---
def run_deep_analysis_task(candidate_id: int, job_id: int):
    """
    BACKGROUND TASK: Runs the slow, detailed Nirmaan.HR scorer.
    """
    print(f"--- [Task] Starting Deep Analysis for Candidate {candidate_id} ---")
    db = SessionLocal()
    try:
        # 1. Get data from DB
        db_candidate = get_candidate(db, candidate_id)
        db_job = get_job(db, job_id)
        
        if not db_candidate or not db_job:
            raise Exception("Candidate or Job not found")

        # 2. Run Nirmaan's detailed scoring logic
        # This is the slow, expensive GPT-4 call
        analysis = get_detailed_analysis(
            resume_text=db_candidate.resume_raw_text,
            job_description_text=db_job.description_text # Send raw text
        )
        
        # 3. Save the detailed results to our database
        if analysis:
            db_candidate.detailed_score = analysis.get('score')
            db_candidate.detailed_validation = analysis.get('validation')
            db_candidate.detailed_recommendation = analysis.get('recommendation')
            db_candidate.deep_analysis_status = 'complete'
            print(f"--- [Task] Deep Analysis for {candidate_id} complete. Score: {analysis.get('score')} ---")
        else:
            db_candidate.deep_analysis_status = 'failed'
            print(f"--- [Task] Deep Analysis for {candidate_id} failed. ---")

        db.commit()
    except Exception as e:
        db_candidate.deep_analysis_status = 'failed'
        db.commit()
        print(f"!!! [Task] Error in deep analysis: {e} !!!")
    finally:
        db.close()

# ==================
# Pending Interview CRUD
# ==================
def create_pending_interview(db: Session, interview: schemas.PendingInterviewCreate):
    db_interview = models.PendingInterview(
        candidate_id=interview.candidate_id,
        job_id=interview.job_id,
        summary=interview.summary,
        proposed_start_time=interview.proposed_start_time,
        proposed_end_time=interview.proposed_end_time,
        candidate_round_id=interview.candidate_round_id,
        status='pending'
    )
    db.add(db_interview)
    db.commit()
    db.refresh(db_interview)
    return db_interview

def get_pending_interviews(db: Session):
    return db.query(models.PendingInterview)\
             .filter(models.PendingInterview.status == 'pending')\
             .all()

def get_pending_interview(db: Session, interview_id: int):
    return db.query(models.PendingInterview)\
             .filter(models.PendingInterview.interview_id == interview_id)\
             .first()

def update_interview_status(db: Session, interview_id: int, status: str, meet_link: Optional[str] = None):
    db_interview = get_pending_interview(db, interview_id)
    if db_interview:
        db_interview.status = status
        if meet_link:
            db_interview.meet_link = meet_link
        db.commit()
        db.refresh(db_interview)
    return db_interview

# ==================
# Feedback CRUD
# ==================
def create_feedback(db: Session, feedback: schemas.FeedbackCreate):
    db_feedback = models.Feedback(
        job_id=feedback.job_id,
        candidate_id=feedback.candidate_id,
        agent_score=feedback.agent_score,
        hr_decision=feedback.hr_decision,
        hr_comments=feedback.hr_comments
    )
    db.add(db_feedback)
    db.commit()
    db.refresh(db_feedback)
    return db_feedback


def create_exam(db: Session, job_id: int, questions: Dict) -> models.Exam:
    """Saves a new set of exam questions."""
    db_exam = models.Exam(job_id=job_id, questions=questions)
    db.add(db_exam)
    db.commit()
    db.refresh(db_exam)
    return db_exam

def get_exam(db: Session, exam_id: int):
    return db.query(models.Exam).filter(models.Exam.exam_id == exam_id).first()

def get_latest_exam_for_job(db: Session, job_id: int) -> Optional[models.Exam]:
    return (db.query(models.Exam)
              .filter(models.Exam.job_id == job_id)
              .order_by(models.Exam.exam_id.desc())
              .first())

def create_candidate_exam(db: Session, candidate_id: int, exam_id: int,
                          candidate_round_id: Optional[int] = None) -> models.CandidateExam:
    """Creates a unique, secure link for a candidate to take an exam."""
    token = secrets.token_urlsafe(32)
    db_candidate_exam = models.CandidateExam(
        candidate_id=candidate_id,
        exam_id=exam_id,
        candidate_round_id=candidate_round_id,
        access_token=token,
        status='pending'
    )
    db.add(db_candidate_exam)
    db.commit()
    db.refresh(db_candidate_exam)
    return db_candidate_exam

def get_candidate_exam_by_token(db: Session, token: str) -> Optional[models.CandidateExam]:
    """Get an exam by its secure access token."""
    return db.query(models.CandidateExam).filter(models.CandidateExam.access_token == token).first()

def submit_candidate_exam(db: Session, token: str, answers: Dict) -> Optional[models.CandidateExam]:
    """Submits a candidate's answers."""
    db_exam = get_candidate_exam_by_token(db, token)
    if db_exam and db_exam.status == 'pending':
        db_exam.answers = answers
        db_exam.status = 'completed'
        db_exam.submitted_at = func.now()
        if db_exam.candidate_round_id:
            db_exam.ai_status = "pending"  # the AI scores it right after submission
            candidate_round = db.get(models.CandidateRound, db_exam.candidate_round_id)
            if candidate_round and candidate_round.status == "scheduled":
                candidate_round.status = "awaiting_decision"
        db.commit()
        db.refresh(db_exam)
        return db_exam
    return None

def get_candidate_exam_results(db: Session, candidate_id: int) -> List[models.CandidateExam]:
    """Get all exam results for a specific candidate."""
    return db.query(models.CandidateExam)\
             .filter(models.CandidateExam.candidate_id == candidate_id)\
             .filter(models.CandidateExam.status == 'completed')\
             .all()

# ==================
# Analytics CRUD
# ==================

def get_pipeline_metrics(db: Session) -> schemas.PipelineMetrics:
    total_candidates = db.query(models.Candidate).count()
    
    # Simple logic: 
    # - Screened: fit_score calculated (>0)
    # - Shortlisted: fit_score >= 0.7
    # - Interview Pending: In pending_interviews table (status='pending')
    # - Interview Scheduled: In pending_interviews table (status='scheduled')
    # - Offer Sent: (Placeholder, we don't have this status yet, assume 0)
    # - Rejected: fit_score < 0.7 (approx)
    
    screened = db.query(models.Candidate).filter(models.Candidate.fit_score > 0).count()
    shortlisted = db.query(models.Candidate).filter(models.Candidate.fit_score >= 0.7).count()
    rejected = db.query(models.Candidate).filter(models.Candidate.pipeline_status == 'rejected').count()
    offer_sent = db.query(models.Candidate).filter(models.Candidate.pipeline_status == 'selected').count()
    
    interview_pending = db.query(models.PendingInterview).filter(models.PendingInterview.status == 'pending').count()
    interview_scheduled = db.query(models.PendingInterview).filter(models.PendingInterview.status == 'scheduled').count()
    
    return schemas.PipelineMetrics(
        total_candidates=total_candidates,
        screened=screened,
        shortlisted=shortlisted,
        interview_pending=interview_pending,
        interview_scheduled=interview_scheduled,
        offer_sent=offer_sent,
        rejected=rejected
    )

def get_score_distribution(db: Session) -> schemas.ScoreDistribution:
    # Buckets
    range_0_20 = db.query(models.Candidate).filter(models.Candidate.fit_score >= 0.0, models.Candidate.fit_score < 0.2).count()
    range_20_40 = db.query(models.Candidate).filter(models.Candidate.fit_score >= 0.2, models.Candidate.fit_score < 0.4).count()
    range_40_60 = db.query(models.Candidate).filter(models.Candidate.fit_score >= 0.4, models.Candidate.fit_score < 0.6).count()
    range_60_80 = db.query(models.Candidate).filter(models.Candidate.fit_score >= 0.6, models.Candidate.fit_score < 0.8).count()
    range_80_100 = db.query(models.Candidate).filter(models.Candidate.fit_score >= 0.8).count()
    
    return schemas.ScoreDistribution(
        range_0_20=range_0_20,
        range_20_40=range_20_40,
        range_40_60=range_40_60,
        range_60_80=range_60_80,
        range_80_100=range_80_100
    )

def get_job_metrics(db: Session) -> schemas.JobMetrics:
    total_jobs = db.query(models.Job).count()
    open_jobs = db.query(models.Job).filter(models.Job.status == 'open').count()
    closed_jobs = db.query(models.Job).filter(models.Job.status == 'closed').count()
    
    total_candidates = db.query(models.Candidate).count()
    avg_candidates = total_candidates / total_jobs if total_jobs > 0 else 0.0
    
    return schemas.JobMetrics(
        total_jobs=total_jobs,
        open_jobs=open_jobs,
        closed_jobs=closed_jobs,
        avg_candidates_per_job=round(avg_candidates, 1)
    )


# ==================
# Candidate portal: a candidate's own applications
# ==================
def round_to_dict(cr: models.CandidateRound) -> dict:
    return {
        "candidate_round_id": cr.candidate_round_id,
        "round_id": cr.round_id,
        "position": cr.job_round.position,
        "round_name": cr.job_round.name,
        "round_type": cr.job_round.round_type,
        "status": cr.status,
        "decision_notes": cr.decision_notes,
    }


def get_candidate_rounds(db: Session, candidate_id: int) -> List[dict]:
    rows = (db.query(models.CandidateRound)
              .join(models.JobRound, models.CandidateRound.round_id == models.JobRound.round_id)
              .filter(models.CandidateRound.candidate_id == candidate_id)
              .order_by(models.JobRound.position)
              .all())
    return [round_to_dict(r) for r in rows]


def latest_exam_for_round(db: Session, candidate_round_id: int) -> Optional[models.CandidateExam]:
    return (db.query(models.CandidateExam)
              .filter(models.CandidateExam.candidate_round_id == candidate_round_id)
              .order_by(models.CandidateExam.candidate_exam_id.desc())
              .first())


def get_round_work_items(db: Session, kind: str) -> List[dict]:
    """kind='start': exam rounds HR must start. kind='decision': rounds waiting for Pass/Fail."""
    q = (db.query(models.CandidateRound)
           .join(models.JobRound, models.CandidateRound.round_id == models.JobRound.round_id))
    is_exam = models.JobRound.round_type == "exam"
    if kind == "start":
        q = q.filter(is_exam, models.CandidateRound.status == "pending_approval")
    else:
        q = q.filter(((is_exam) & (models.CandidateRound.status == "awaiting_decision"))
                     | ((~is_exam) & (models.CandidateRound.status == "scheduled")))
    items = []
    for cr in q.order_by(models.CandidateRound.candidate_round_id).all():
        cand = cr.candidate
        job = db.get(models.Job, cand.job_id)
        exam = latest_exam_for_round(db, cr.candidate_round_id) if cr.job_round.round_type == "exam" else None
        items.append({
            "candidate_round_id": cr.candidate_round_id,
            "candidate_id": cand.candidate_id,
            "candidate_name": cand.name,
            "job_id": job.job_id,
            "job_title": job.title,
            "round_name": cr.job_round.name,
            "round_type": cr.job_round.round_type,
            "status": cr.status,
            "pass_percent": cr.job_round.pass_percent,
            "ai_status": exam.ai_status if exam else None,
            "ai_score": exam.ai_score if exam else None,
        })
    return items


def get_final_approvals(db: Session) -> List[dict]:
    candidates = (db.query(models.Candidate)
                    .filter(models.Candidate.pipeline_status == "final_approval")
                    .order_by(models.Candidate.candidate_id)
                    .all())
    return [{
        "candidate_id": c.candidate_id,
        "candidate_name": c.name,
        "job_title": db.get(models.Job, c.job_id).title,
        "fit_score": float(c.fit_score) if c.fit_score is not None else None,
        "detailed_score": c.detailed_score,
        "rounds": get_candidate_rounds(db, c.candidate_id),
    } for c in candidates]


_ACTIVE_ROUND = ("pending_approval", "scheduled", "awaiting_decision")


def get_applications_by_email(db: Session, email: str):
    """All applications for a candidate email, newest first, each with its latest interview and round tracker."""
    candidates = db.query(models.Candidate)\
        .filter(func.lower(models.Candidate.email) == email.strip().lower())\
        .order_by(models.Candidate.created_at.desc())\
        .all()
    result = []
    for c in candidates:
        interview = db.query(models.PendingInterview)\
            .filter(models.PendingInterview.candidate_id == c.candidate_id)\
            .order_by(models.PendingInterview.created_at.desc())\
            .first()
        by_round = {cr.round_id: cr for cr in c.rounds}
        job_rounds = get_job_rounds(db, c.job_id)
        steps, current = [], None
        for jr in job_rounds:
            cr = by_round.get(jr.round_id)
            status = cr.status if cr else "upcoming"
            if cr and cr.status in _ACTIVE_ROUND:
                current = jr.position
            steps.append({"name": jr.name, "round_type": jr.round_type, "status": status})
        result.append({
            "candidate_id": c.candidate_id,
            "job": {"job_id": c.job.job_id, "title": c.job.title},
            "interview": interview,
            "created_at": c.created_at,
            "fit_score": float(c.fit_score) if c.fit_score is not None else 0.0,
            "pipeline_status": c.pipeline_status or "legacy",
            "current_round": current,
            "total_rounds": len(job_rounds),
            "rounds": steps,
        })
    return result
