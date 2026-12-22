"""Post-hiring training assignment.

When HR selects a candidate, an AI gap analysis (resume vs job description) decides
between a personalised plan (gap modules + general onboarding) and a general plan
(onboarding only). The plan always waits for HR approval before it is assigned.
"""
import json
import re
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from . import models
from .database import SessionLocal

SYSTEM_PROMPT = (
    "You are an HR learning specialist. Compare the candidate's resume with the job requirements.\n"
    "Judge only skills and experience. Ignore name, gender, age and college.\n"
    "Return JSON only:\n"
    "{\n"
    '  "training_path": "personalised" | "general",\n'
    '  "skill_gaps": [{"skill": "", "priority": "high|medium|low", "reason": ""}],\n'
    '  "recommended_modules": [{"title": "", "skill": "", "duration_days": 0, "type": "course|project|mentor_session"}],\n'
    '  "total_duration_days": 0,\n'
    '  "summary": "2 lines for HR"\n'
    "}\n"
    'If there are no important gaps, return training_path = "general" and empty skill_gaps.'
)

# (title, duration_days) - the same for everyone
GENERAL_ONBOARDING = [
    ("Company introduction & culture", 1),
    ("HR policies (leave, attendance, reimbursement)", 1),
    ("Code of conduct & data privacy (POSH, information security)", 1),
    ("Tools setup (email, Slack, internal systems)", 1),
    ("Meet your team & buddy assignment", 1),
]

PRIORITIES = {"high", "medium", "low"}
MODULE_TYPES = {"course", "project", "mentor_session"}
MAX_GAP_MODULES = 8
STATUSES = ["pending_approval", "approved", "in_progress", "completed"]


class InvalidAnalysis(ValueError):
    pass


class InvalidPlanState(Exception):
    """The plan's current status does not allow this action (API: 409)."""


def onboarding_modules() -> list:
    return [
        {"title": t, "skill": "Onboarding", "duration_days": d, "type": "course", "category": "onboarding"}
        for t, d in GENERAL_ONBOARDING
    ]


def call_llm(system: str, user: str) -> str:
    from .llm import get_llm

    reply = get_llm().invoke([("system", system), ("human", user)]).content
    if isinstance(reply, list):  # newer Gemini models return content blocks
        reply = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in reply)
    return reply


def validate_analysis(raw: str) -> dict:
    """Parse and sanitise the LLM answer. Raises InvalidAnalysis if it is unusable."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip())
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise InvalidAnalysis("not valid JSON") from exc
    if not isinstance(data, dict) or data.get("training_path") not in ("personalised", "general"):
        raise InvalidAnalysis("missing or unknown training_path")

    gaps = []
    for g in data.get("skill_gaps") or []:
        if isinstance(g, dict) and str(g.get("skill", "")).strip():
            pr = g.get("priority") if g.get("priority") in PRIORITIES else "medium"
            gaps.append({"skill": str(g["skill"]).strip(), "priority": pr, "reason": str(g.get("reason", "")).strip()})
    modules = []
    for m in data.get("recommended_modules") or []:
        if isinstance(m, dict) and str(m.get("title", "")).strip():
            try:
                days = int(m.get("duration_days"))
            except (TypeError, ValueError):
                days = 1
            modules.append({
                "title": str(m["title"]).strip(),
                "skill": str(m.get("skill", "")).strip(),
                "duration_days": max(1, min(days, 30)),
                "type": m.get("type") if m.get("type") in MODULE_TYPES else "course",
                "category": "gap",
            })
    modules = modules[:MAX_GAP_MODULES]

    path = data["training_path"]
    if path == "personalised" and not gaps:
        path = "general"
    if path == "general":
        gaps, modules = [], []
    return {
        "training_path": path,
        "skill_gaps": gaps,
        "modules": modules,
        "summary": str(data.get("summary", "")).strip(),
    }


def total_days(modules: list) -> int:
    return sum(int(m.get("duration_days", 0)) for m in modules)


def analyze(job: models.Job, candidate: models.Candidate) -> tuple:
    """Return (analysis dict, source). Any failure falls back to the general path."""
    user = f"JOB DESCRIPTION:\n{job.description_text}\n\nRESUME:\n{(candidate.resume_raw_text or '')[:6000]}"
    try:
        return validate_analysis(call_llm(SYSTEM_PROMPT, user)), "ai"
    except Exception as exc:
        print(f"training analysis failed, using general path: {exc}")
        return {
            "training_path": "general", "skill_gaps": [], "modules": [],
            "summary": "AI gap analysis was unavailable, so the general onboarding plan was assigned.",
        }, "fallback"


def _build(db: Session, candidate: models.Candidate, analysis: dict, source: str) -> models.TrainingPlan:
    modules = onboarding_modules() + analysis["modules"]
    plan = models.TrainingPlan(
        candidate_id=candidate.candidate_id,
        job_id=candidate.job_id,
        path=analysis["training_path"],
        skill_gaps=analysis["skill_gaps"],
        modules=modules,
        total_duration_days=total_days(modules),
        summary=analysis["summary"],
        source=source,
        status="pending_approval",
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan


def create_plan(db: Session, candidate_id: int) -> Optional[models.TrainingPlan]:
    """Create the plan for a hired candidate (idempotent). None if the candidate is not hired."""
    candidate = db.get(models.Candidate, candidate_id)
    if candidate is None or candidate.pipeline_status != "selected":
        return None
    existing = db.query(models.TrainingPlan).filter_by(candidate_id=candidate_id).first()
    if existing:
        return existing
    job = db.get(models.Job, candidate.job_id)
    analysis, source = analyze(job, candidate)
    return _build(db, candidate, analysis, source)


def create_plan_task(candidate_id: int) -> None:
    """Background task wrapper with its own session; never raises."""
    db = SessionLocal()
    try:
        create_plan(db, candidate_id)
    except Exception as exc:
        print(f"create_plan_task failed for candidate {candidate_id}: {exc}")
    finally:
        db.close()


# ---- HR actions -------------------------------------------------------------

def _require_pending(plan: models.TrainingPlan):
    if plan.status != "pending_approval":
        raise InvalidPlanState("Only a plan waiting for approval can be changed")


def update_modules(db: Session, plan: models.TrainingPlan, modules: list) -> models.TrainingPlan:
    _require_pending(plan)
    plan.modules = modules
    plan.total_duration_days = total_days(modules)
    db.commit()
    db.refresh(plan)
    return plan


def switch_to_general(db: Session, plan: models.TrainingPlan) -> models.TrainingPlan:
    _require_pending(plan)
    plan.path = "general"
    plan.skill_gaps = []
    plan.modules = onboarding_modules()
    plan.total_duration_days = total_days(plan.modules)
    db.commit()
    db.refresh(plan)
    return plan


def approve(db: Session, plan: models.TrainingPlan, approved_by: str) -> models.TrainingPlan:
    _require_pending(plan)
    plan.status = "approved"
    plan.approved_by = approved_by
    plan.approved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(plan)
    return plan


def advance(db: Session, plan: models.TrainingPlan) -> models.TrainingPlan:
    """approved -> in_progress -> completed."""
    if plan.status not in ("approved", "in_progress"):
        raise InvalidPlanState("The plan must be approved before training can progress")
    plan.status = STATUSES[STATUSES.index(plan.status) + 1]
    db.commit()
    db.refresh(plan)
    return plan


class ModuleNotFound(LookupError):
    """No module at that index (API: 404)."""


def toggle_module(db: Session, plan: models.TrainingPlan, index: int) -> models.TrainingPlan:
    """Tick or untick one module. The first tick starts training; the last one completes it."""
    if plan.status not in ("approved", "in_progress"):
        raise InvalidPlanState("Training can be ticked only after HR approves the plan")
    total = len(plan.modules or [])
    if not 0 <= index < total:
        raise ModuleNotFound("No such training module")
    done = set(plan.completed_modules or [])
    done.symmetric_difference_update({index})
    plan.completed_modules = sorted(done)  # a new list, so SQLAlchemy sees the change
    plan.status = "completed" if len(done) == total else "in_progress"
    db.commit()
    db.refresh(plan)
    return plan


# ---- demo data --------------------------------------------------------------

_DEMO = [
    {
        "title": "Demo: Backend Engineer",
        "jd": "Backend Engineer. Required: Python, FastAPI, PostgreSQL, Docker, Kubernetes. Preferred: AWS.",
        "name": "Demo Asha (has gaps)", "email": "demo.asha@example.com",
        "resume": "Python and FastAPI developer, 3 years. PostgreSQL. No container orchestration experience.",
        "analysis": {
            "training_path": "personalised",
            "skill_gaps": [
                {"skill": "Kubernetes", "priority": "high", "reason": "Required for the role, not on the resume"},
                {"skill": "Docker", "priority": "medium", "reason": "Required, only basic exposure"},
                {"skill": "AWS", "priority": "low", "reason": "Good to have, not on the resume"},
            ],
            "modules": [
                {"title": "Kubernetes fundamentals", "skill": "Kubernetes", "duration_days": 5, "type": "course", "category": "gap"},
                {"title": "Containerise a FastAPI service", "skill": "Docker", "duration_days": 3, "type": "project", "category": "gap"},
                {"title": "AWS basics with a mentor", "skill": "AWS", "duration_days": 2, "type": "mentor_session", "category": "gap"},
            ],
            "summary": "Strong Python/FastAPI base. Needs Kubernetes and Docker before owning deployments.",
        },
    },
    {
        "title": "Demo: Frontend Engineer",
        "jd": "Frontend Engineer. Required: React, TypeScript, Tailwind CSS. Preferred: testing.",
        "name": "Demo Ravi (full match)", "email": "demo.ravi@example.com",
        "resume": "React, TypeScript and Tailwind CSS developer, 5 years. Jest and Cypress testing.",
        "analysis": {"training_path": "general", "skill_gaps": [], "modules": [],
                     "summary": "Matches every key skill. General company onboarding is enough."},
    },
]


def seed_demo(db: Session) -> list:
    """Two hired demo candidates with plans: one personalised, one general. Idempotent."""
    plans = []
    for d in _DEMO:
        cand = db.query(models.Candidate).filter_by(email=d["email"]).first()
        if cand is None:
            job = models.Job(title=d["title"], description_text=d["jd"])
            db.add(job)
            db.flush()
            for pos, (rtype, name) in enumerate(models.DEFAULT_ROUNDS, start=1):
                db.add(models.JobRound(job_id=job.job_id, position=pos, round_type=rtype, name=name))
            cand = models.Candidate(job_id=job.job_id, name=d["name"], email=d["email"],
                                    resume_raw_text=d["resume"], fit_score=0.85, pipeline_status="selected")
            db.add(cand)
            db.commit()
            db.refresh(cand)
        plan = db.query(models.TrainingPlan).filter_by(candidate_id=cand.candidate_id).first()
        plans.append(plan or _build(db, cand, d["analysis"], "demo"))
    return plans
