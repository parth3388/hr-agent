from pydantic import BaseModel, EmailStr, ConfigDict, Field, field_validator
from typing import Optional, Any, List, Dict, Literal
from datetime import datetime, date

# ==================
# Job Schemas
# ==================
class JobBase(BaseModel):
    title: str
    description_text: str

RoundType = Literal["exam", "technical_interview", "hr_interview"]

class RoundIn(BaseModel):
    round_type: RoundType
    name: Optional[str] = None
    pass_percent: int = Field(60, ge=1, le=100)

class RoundOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    round_id: int
    position: int
    round_type: str
    name: str
    pass_percent: int = 60

class JoiningDetails(BaseModel):
    """Where and when a new hire reports on Day 1, and whom they meet."""
    model_config = ConfigDict(from_attributes=True)
    onboarding_location: Optional[str] = Field(None, max_length=500)
    reporting_time: Optional[str] = Field(None, max_length=50)
    contact_name: Optional[str] = Field(None, max_length=255)
    contact_email: Optional[EmailStr] = None
    contact_phone: Optional[str] = Field(None, max_length=50)

    @field_validator("*", mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

class JobCreate(JobBase, JoiningDetails):
    rounds: Optional[List[RoundIn]] = Field(default=None, min_length=1, max_length=6)

class Job(JobBase):
    model_config = ConfigDict(from_attributes=True)
    job_id: int
    status: str
    created_at: datetime
    requirements_structured: Optional[dict[str, Any]] = None
    rounds: List[RoundOut] = []

class JobWithJoining(Job):
    """HR view of a job: the public fields plus the joining details."""
    joining_details: JoiningDetails
    
# ==================
# Candidate Schemas
# ==================
class CandidateBase(BaseModel):
    name: str
    email: EmailStr

class CandidateCreate(CandidateBase):
    job_id: int

class Candidate(CandidateBase):
    model_config = ConfigDict(from_attributes=True)
    candidate_id: int
    job_id: int
    fit_score: Optional[float] = None
    created_at: datetime
    resume_raw_text: Optional[str] = None
    skills_parsed: Optional[dict[str, Any]] = None
    pipeline_status: Optional[str] = None
    resume_score: Optional[float] = None
    github_username: Optional[str] = None
    github_score: Optional[int] = None
    github_breakdown: Optional[dict[str, Any]] = None
    final_score: Optional[float] = None
    screening_status: Optional[str] = None
    screening_reason: Optional[str] = None
    missing_skills: Optional[List[str]] = None
    status_overridden_by: Optional[str] = None
    status_overridden_at: Optional[datetime] = None
    
    # --- NEW FIELDS ---
    deep_analysis_status: Optional[str] = None
    detailed_score: Optional[str] = None

# --- NEW SCHEMA FOR ANALYSIS MODAL ---
class CandidateAnalysis(BaseModel):
    status: Optional[str] = None
    detailed_score: Optional[str] = None
    detailed_validation: Optional[str] = None
    detailed_recommendation: Optional[str] = None
    
# ==================
# Pending Interview Schemas
# ==================
class PendingInterviewBase(BaseModel):
    summary: str
    proposed_start_time: datetime
    proposed_end_time: datetime

class PendingInterviewCreate(PendingInterviewBase):
    candidate_id: int
    job_id: int
    candidate_round_id: Optional[int] = None

class PendingInterview(PendingInterviewBase):
    model_config = ConfigDict(from_attributes=True)
    interview_id: int
    candidate_id: int
    job_id: int
    status: str
    created_at: datetime
    round_name: Optional[str] = None

# ==================
# Feedback Schemas
# ==================
class FeedbackBase(BaseModel):
    hr_decision: str
    hr_comments: Optional[str] = None

class FeedbackCreate(FeedbackBase):
    job_id: int
    candidate_id: int
    agent_score: Optional[float] = None

class Feedback(FeedbackBase):
    model_config = ConfigDict(from_attributes=True)
    feedback_id: int
    job_id: int
    candidate_id: int
    agent_score: Optional[float] = None
    created_at: datetime


class ChatMessage(BaseModel):
    role: str # "human" or "ai"
    content: str

class ChatRequest(BaseModel):
    question: str
    chat_history: List[ChatMessage]

class ChatResponse(BaseModel):
    answer: str


class ExamQuestion(BaseModel):
    """A single question, scrubbed of answers."""
    question_text: str
    question_type: str
    options: Optional[List[str]] = None

class CandidateExamData(BaseModel):
    """The data sent to the candidate to take the exam."""
    candidate_exam_id: int
    status: str
    job_title: str
    questions: List[ExamQuestion]

class CandidateExamAnswers(BaseModel):
    """The structure the candidate sends back."""
    answers: Dict[str, Any] # e.g., {"question_1": "answer", "question_5": "option_c"}

class CandidateExamResult(BaseModel):
    """The data HR sees."""
    model_config = ConfigDict(from_attributes=True)
    
    submitted_at: datetime
    job_title: str
    questions: List[ExamQuestion] # The original questions
    answers: Dict[str, Any] # The candidate's answers

class SkillInfo(BaseModel):
    name: str
    category: Optional[str] = None

class ExperienceInfo(BaseModel):
    organization: Optional[str] = None
    title: Optional[str] = None
    years: Optional[str] = None

class EducationInfo(BaseModel):
    degree: Optional[str] = None
    completion_year: Optional[str] = None
    percentage: Optional[str] = None

class CandidateAnalysis(BaseModel):
    """The rich data structure for the Deep Dive modal."""
    status: str
    detailed_score: Optional[str] = None
    detailed_validation: Optional[str] = None
    detailed_recommendation: Optional[str] = None
    
    # These lists explain the "Why"
    similar_skills: List[SkillInfo] = []
    missing_skills: List[SkillInfo] = []
    experiences: List[ExperienceInfo] = []
    education: List[EducationInfo] = []

# ==================
# Analytics Schemas
# ==================

class PipelineMetrics(BaseModel):
    total_candidates: int
    screened: int
    shortlisted: int
    interview_pending: int
    interview_scheduled: int
    offer_sent: int
    rejected: int

class ScoreDistribution(BaseModel):
    range_0_20: int
    range_20_40: int
    range_40_60: int
    range_60_80: int
    range_80_100: int

class JobMetrics(BaseModel):
    total_jobs: int
    open_jobs: int
    closed_jobs: int
    avg_candidates_per_job: float

class DashboardMetrics(BaseModel):
    pipeline: PipelineMetrics
    score_distribution: ScoreDistribution
    job_metrics: JobMetrics


# ==================
# Candidate portal schemas
# ==================
class ApplicationJob(BaseModel):
    job_id: int
    title: str

class TrackerStep(BaseModel):
    name: str
    round_type: str
    status: str

class ApplicationInterview(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    interview_id: int
    summary: str
    proposed_start_time: datetime
    proposed_end_time: datetime
    status: str
    meet_link: Optional[str] = None

class Application(BaseModel):
    candidate_id: int
    job: ApplicationJob
    interview: Optional[ApplicationInterview] = None
    created_at: datetime
    fit_score: float
    pipeline_status: str = "legacy"
    current_round: Optional[int] = None
    total_rounds: int = 0
    rounds: List[TrackerStep] = []


# ==================
# Hiring round schemas
# ==================
class CandidateRoundOut(BaseModel):
    candidate_round_id: int
    round_id: int
    position: int
    round_name: str
    round_type: str
    status: str
    decision_notes: Optional[str] = None

class DecisionIn(BaseModel):
    decision: Literal["pass", "fail"]
    notes: Optional[str] = None

class DecisionOut(BaseModel):
    candidate_round: CandidateRoundOut
    next_round: Optional[CandidateRoundOut] = None
    pipeline_status: str
    email_sent: bool

class RoundWorkItem(BaseModel):
    candidate_round_id: int
    candidate_id: int
    candidate_name: str
    job_id: int
    job_title: str
    round_name: str
    round_type: str
    status: str
    pass_percent: int = 60
    ai_status: Optional[str] = None
    ai_score: Optional[int] = None

class ScoreIn(BaseModel):
    score: int = Field(ge=0, le=100)
    notes: Optional[str] = None

class FinalDecisionIn(BaseModel):
    decision: Literal["select", "reject"]
    notes: Optional[str] = None

class FinalDecisionOut(BaseModel):
    pipeline_status: str
    email_sent: bool

class FinalApprovalItem(BaseModel):
    candidate_id: int
    candidate_name: str
    job_title: str
    fit_score: Optional[float] = None
    detailed_score: Optional[str] = None
    rounds: List[CandidateRoundOut]


# ==================
# Training plan schemas
# ==================
class SkillGap(BaseModel):
    skill: str
    priority: Literal["high", "medium", "low"] = "medium"
    reason: str = ""

class TrainingModule(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    skill: str = ""
    duration_days: int = Field(ge=1, le=30)
    type: Literal["course", "project", "mentor_session"] = "course"
    category: Literal["onboarding", "gap"] = "gap"

class TrainingPlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    plan_id: int
    candidate_id: int
    candidate_name: str
    job_id: int
    job_title: str
    path: str
    skill_gaps: List[SkillGap]
    modules: List[TrainingModule]
    total_duration_days: int
    summary: Optional[str] = None
    status: str
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None

class TrainingPlanUpdate(BaseModel):
    modules: List[TrainingModule] = Field(min_length=1, max_length=30)

class TrainingApproveIn(BaseModel):
    approved_by: Optional[str] = None


# ==================
# Onboarding schemas
# ==================
class AcceptOfferIn(BaseModel):
    joining_date: date

class DeclineOfferIn(BaseModel):
    reason: Optional[str] = Field(None, max_length=1000)

class OnboardingDetailsIn(BaseModel):
    phone: Optional[str] = Field(None, max_length=50)
    address: Optional[str] = Field(None, max_length=1000)
    emergency_name: Optional[str] = Field(None, max_length=255)
    emergency_phone: Optional[str] = Field(None, max_length=50)

class RejectDocumentIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v

class OnboardingDocumentOut(BaseModel):
    document_id: int
    doc_type: str
    filename: str
    status: str
    reject_reason: Optional[str] = None
    uploaded_at: Optional[datetime] = None

class TrainingSummary(BaseModel):
    plan_id: int
    status: str
    total: int
    done: int
    completed_modules: List[int] = []
    modules: List[Dict[str, Any]] = []

class OnboardingOut(BaseModel):
    onboarding_id: int
    candidate_id: int
    candidate_name: str
    candidate_email: str
    job_id: int
    job_title: str
    status: str
    joining_date: Optional[date] = None
    decline_reason: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    emergency_name: Optional[str] = None
    emergency_phone: Optional[str] = None
    offer_sent_at: Optional[datetime] = None
    responded_at: Optional[datetime] = None
    joined_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    joining_details: JoiningDetails
    documents: List[OnboardingDocumentOut] = []
    training: Optional[TrainingSummary] = None


class ScreeningOverrideIn(BaseModel):
    status: Literal["shortlisted", "on_hold", "rejected"]
