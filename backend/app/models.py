from sqlalchemy import (
    Column, Integer, String, Text, DateTime, Date,
    ForeignKey, JSON, Numeric, Float, UniqueConstraint, func
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import relationship
from sqlalchemy.ext.declarative import declarative_base

Base = declarative_base()

ROUND_TYPES = ("exam", "technical_interview", "hr_interview")
DEFAULT_ROUNDS = [
    ("exam", "Online Exam"),
    ("technical_interview", "Technical Interview"),
    ("hr_interview", "HR Interview"),
]

class Job(Base):
    __tablename__ = "jobs"
    
    job_id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), nullable=False)
    description_text = Column(Text, nullable=False)
    requirements_structured = Column(JSON) 
    embedding = Column(ARRAY(Float))
    status = Column(String(50), nullable=False, default='open') 
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    # Joining details, sent to the new hire automatically (all optional)
    onboarding_location = Column(String(500))
    reporting_time = Column(String(50))
    contact_name = Column(String(255))
    contact_email = Column(String(255))
    contact_phone = Column(String(50))

    candidates = relationship("Candidate", back_populates="job")
    exams = relationship("Exam", back_populates="job") # <-- THIS IS THE MISSING LINE
    rounds = relationship("JobRound", back_populates="job", order_by="JobRound.position",
                          cascade="all, delete-orphan")

class Candidate(Base):
    __tablename__ = "candidates"
    
    candidate_id = Column(Integer, primary_key=True, index=True)
    job_id = Column(Integer, ForeignKey("jobs.job_id"), nullable=False)
    name = Column(String(255), nullable=False)
    email = Column(String(255), nullable=False, index=True)
    resume_raw_text = Column(Text) 
    skills_parsed = Column(JSON) 
    embedding = Column(ARRAY(Float))
    fit_score = Column(Numeric(5, 4))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    pipeline_status = Column(String(30), default='screened_out')
    final_notes = Column(Text)
    # automatic shortlisting (resume match + optional GitHub score)
    resume_score = Column(Float)
    github_username = Column(String(100))
    github_score = Column(Integer)  # None: no GitHub profile (not penalised)
    github_breakdown = Column(JSON)
    final_score = Column(Float)
    screening_status = Column(String(20))  # shortlisted | on_hold | rejected
    screening_reason = Column(Text)
    missing_skills = Column(JSON)
    status_overridden_by = Column(String(255))
    status_overridden_at = Column(DateTime(timezone=True))
    deep_analysis_status = Column(String(50), default='pending')
    detailed_score = Column(String(10))
    detailed_validation = Column(Text)
    detailed_recommendation = Column(Text)
    
    job = relationship("Job", back_populates="candidates")
    logs = relationship("AuditLog", back_populates="candidate")
    feedback = relationship("Feedback", back_populates="candidate")
    pending_interviews = relationship("PendingInterview", back_populates="candidate")
    candidate_exams = relationship("CandidateExam", back_populates="candidate") # <-- THIS IS THE MISSING LINE
    rounds = relationship("CandidateRound", back_populates="candidate",
                          order_by="CandidateRound.candidate_round_id")

class AuditLog(Base):
    __tablename__ = "audit_logs"
    
    log_id = Column(Integer, primary_key=True)
    candidate_id = Column(Integer, ForeignKey("candidates.candidate_id"), index=True)
    job_id = Column(Integer, ForeignKey("jobs.job_id"), index=True)
    action = Column(String(255), nullable=False) 
    details = Column(JSON) 
    timestamp = Column(DateTime(timezone=True), server_default=func.now())

    candidate = relationship("Candidate", back_populates="logs")
    job = relationship("Job")

class PendingInterview(Base):
    __tablename__ = "pending_interviews"
    
    interview_id = Column(Integer, primary_key=True)
    candidate_id = Column(Integer, ForeignKey("candidates.candidate_id"), index=True)
    job_id = Column(Integer, ForeignKey("jobs.job_id"), index=True)
    summary = Column(String(255), nullable=False)
    proposed_start_time = Column(DateTime(timezone=True), nullable=False)
    proposed_end_time = Column(DateTime(timezone=True), nullable=False)
    status = Column(String(50), nullable=False, default='pending') 
    meet_link = Column(String(500))
    candidate_round_id = Column(Integer, ForeignKey("candidate_rounds.candidate_round_id"), index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    candidate = relationship("Candidate", back_populates="pending_interviews")
    job = relationship("Job")
    candidate_round = relationship("CandidateRound")

    @property
    def round_name(self):
        return self.candidate_round.job_round.name if self.candidate_round else None

class Feedback(Base):
    __tablename__ = "feedback"
    
    feedback_id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey("jobs.job_id"), index=True)
    candidate_id = Column(Integer, ForeignKey("candidates.candidate_id"), index=True)
    agent_score = Column(Numeric(5, 4))
    hr_decision = Column(String(50), nullable=False)
    hr_comments = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    candidate = relationship("Candidate", back_populates="feedback")
    job = relationship("Job")

# --- NEW TABLES FOR EXAM PLATFORM ---

class Exam(Base):
    """Stores the master copy of the exam generated for a job."""
    __tablename__ = "exams"
    exam_id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey("jobs.job_id"), index=True)
    questions = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    job = relationship("Job", back_populates="exams")
    candidate_exams = relationship("CandidateExam", back_populates="exam") # <-- THIS IS THE MISSING LINE

class CandidateExam(Base):
    """Links a candidate to a specific exam instance."""
    __tablename__ = "candidate_exams"
    candidate_exam_id = Column(Integer, primary_key=True)
    candidate_id = Column(Integer, ForeignKey("candidates.candidate_id"), index=True)
    exam_id = Column(Integer, ForeignKey("exams.exam_id"), index=True)
    
    candidate_round_id = Column(Integer, ForeignKey("candidate_rounds.candidate_round_id"), index=True)
    access_token = Column(String(255), unique=True, index=True, nullable=False)
    status = Column(String(50), default='pending')
    answers = Column(JSON)
    ai_score = Column(Integer)
    ai_summary = Column(Text)
    ai_status = Column(String(20))  # pending | scored | failed (None: not scored)
    submitted_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    candidate = relationship("Candidate", back_populates="candidate_exams")
    exam = relationship("Exam", back_populates="candidate_exams") # <-- THIS IS THE FIX

# --- HIRING ROUNDS ---

class JobRound(Base):
    """One configured hiring round of a job (Final Approval is implicit, never stored)."""
    __tablename__ = "job_rounds"
    round_id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey("jobs.job_id"), nullable=False, index=True)
    position = Column(Integer, nullable=False)
    round_type = Column(String(30), nullable=False)
    name = Column(String(255), nullable=False)
    pass_percent = Column(Integer, nullable=False, default=60, server_default="60")

    job = relationship("Job", back_populates="rounds")


class CandidateRound(Base):
    """A candidate's progress through one job round."""
    __tablename__ = "candidate_rounds"
    candidate_round_id = Column(Integer, primary_key=True)
    candidate_id = Column(Integer, ForeignKey("candidates.candidate_id"), nullable=False, index=True)
    round_id = Column(Integer, ForeignKey("job_rounds.round_id"), nullable=False, index=True)
    status = Column(String(30), nullable=False, default="pending_approval")
    score = Column(Integer)  # 0-100: AI exam score or HR interview score
    decision_notes = Column(Text)
    decided_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    candidate = relationship("Candidate", back_populates="rounds")
    job_round = relationship("JobRound")


# --- POST-HIRING TRAINING ---

class TrainingPlan(Base):
    """Onboarding/training plan for a hired candidate. HR approves it before it is assigned."""
    __tablename__ = "training_plans"
    plan_id = Column(Integer, primary_key=True)
    candidate_id = Column(Integer, ForeignKey("candidates.candidate_id"), nullable=False, unique=True)
    job_id = Column(Integer, ForeignKey("jobs.job_id"), nullable=False)
    path = Column(String(20), nullable=False)  # personalised | general
    skill_gaps = Column(JSON, nullable=False, default=list)
    modules = Column(JSON, nullable=False, default=list)
    total_duration_days = Column(Integer, nullable=False, default=0)
    summary = Column(Text)
    source = Column(String(20), default="ai")  # ai | fallback | demo
    status = Column(String(30), nullable=False, default="pending_approval")
    completed_modules = Column(JSON, nullable=False, default=list, server_default="[]")  # module indexes
    approved_by = Column(String(255))
    approved_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    candidate = relationship("Candidate")
    job = relationship("Job")


ONBOARDING_STATUSES = ("offer_sent", "offer_accepted", "offer_declined", "documents_verified", "joined", "completed")


class Onboarding(Base):
    """A selected candidate's way from offer to finished training."""
    __tablename__ = "onboardings"
    onboarding_id = Column(Integer, primary_key=True)
    candidate_id = Column(Integer, ForeignKey("candidates.candidate_id"), nullable=False, unique=True)
    job_id = Column(Integer, ForeignKey("jobs.job_id"), nullable=False, index=True)
    status = Column(String(30), nullable=False, default="offer_sent")
    joining_date = Column(Date)
    decline_reason = Column(Text)
    phone = Column(String(50))
    address = Column(Text)
    emergency_name = Column(String(255))
    emergency_phone = Column(String(50))
    offer_sent_at = Column(DateTime(timezone=True), server_default=func.now())
    responded_at = Column(DateTime(timezone=True))
    joined_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))

    candidate = relationship("Candidate")
    job = relationship("Job")


DOC_TYPES = ("id_proof", "address_proof", "education_certificate", "pan_card")


class OnboardingDocument(Base):
    """The current file for one required document of a new hire (a re-upload replaces it)."""
    __tablename__ = "onboarding_documents"
    __table_args__ = (UniqueConstraint("onboarding_id", "doc_type", name="uq_onboarding_doc_type"),)
    document_id = Column(Integer, primary_key=True)
    onboarding_id = Column(Integer, ForeignKey("onboardings.onboarding_id"), nullable=False, index=True)
    doc_type = Column(String(40), nullable=False)
    filename = Column(String(255), nullable=False)
    content_type = Column(String(100), nullable=False)
    stored_path = Column(String(500), nullable=False)  # relative to settings.UPLOAD_DIR
    status = Column(String(20), nullable=False, default="uploaded")  # uploaded | approved | rejected
    reject_reason = Column(Text)
    uploaded_at = Column(DateTime(timezone=True), server_default=func.now())
    reviewed_at = Column(DateTime(timezone=True))


class AutomationLog(Base):
    """One row per automatic email that was sent; the unique key stops duplicates."""
    __tablename__ = "automation_log"
    log_id = Column(Integer, primary_key=True)
    key = Column(String(255), nullable=False, unique=True)
    sent_to = Column(String(255))
    sent_at = Column(DateTime(timezone=True), server_default=func.now())
