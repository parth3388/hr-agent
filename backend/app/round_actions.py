"""Side effects of the round pipeline: exam invites, agent interview proposals, emails.

rounds.py decides *when* these run; this module does the work. Emails never raise:
they return False when Gmail fails so HR can be warned without losing a decision.
"""
import json

from . import crud, models
from .config import settings
from .database import SessionLocal
from .tools.exam_tool import GenerateExamTool
from .tools.gmail import SendGmailTool


class ActionFailed(Exception):
    """A side effect could not be completed (for example exam generation failed)."""


def send_email(to: str, subject: str, body: str) -> bool:
    try:
        reply = SendGmailTool().invoke({"to": to, "subject": subject, "body": body})
    except Exception:
        return False
    return str(reply).startswith("Email sent")


def ensure_exam_for_job(db, job_id: int) -> int:
    """Reuse the job's latest exam; generate one (Gemini) only if none exists."""
    exam = crud.get_latest_exam_for_job(db, job_id)
    if exam:
        return exam.exam_id
    any_candidate = db.query(models.Candidate).filter_by(job_id=job_id).first()
    result = json.loads(
        GenerateExamTool().invoke(
            {"candidate_id": any_candidate.candidate_id if any_candidate else 0, "job_id": job_id}
        )
    )
    if not result.get("success"):
        raise ActionFailed(result.get("error", "Exam generation failed"))
    db.expire_all()
    return result["exam_id"]


def send_exam_invite(db, candidate_round) -> bool:
    """Create the candidate's one-time exam link for this round and email it."""
    candidate = db.get(models.Candidate, candidate_round.candidate_id)
    job = db.get(models.Job, candidate.job_id)
    exam_id = ensure_exam_for_job(db, job.job_id)
    candidate_exam = crud.create_candidate_exam(
        db, candidate.candidate_id, exam_id, candidate_round_id=candidate_round.candidate_round_id
    )
    link = f"{settings.FRONTEND_URL.rstrip('/')}/exam/{candidate_exam.access_token}"
    body = (
        f"Hi {candidate.name},\n\n"
        f"Thank you for applying for {job.title}. The next step is a short online assessment "
        f"({candidate_round.job_round.name}).\n\n"
        f"Please use this personal, one-time link to take it:\n{link}\n\n"
        f"Best regards,\nThe Hiring Team"
    )
    return send_email(candidate.email, f"Your assessment for {job.title}", body)


def send_rejection_email(candidate, job) -> bool:
    body = (
        f"Hi {candidate.name},\n\n"
        f"Thank you for your interest in the {job.title} position and for the time you put "
        f"into the process. After careful consideration we will not be moving forward with "
        f"your application.\n\nWe wish you the best in your search.\n\nThe Hiring Team"
    )
    return send_email(candidate.email, f"Update on your application: {job.title}", body)


def send_selection_email(candidate, job) -> bool:
    from . import onboarding

    body = (
        f"Hi {candidate.name},\n\n"
        f"Congratulations! You have been selected for the {job.title} position.\n\n"
        f"Please log in to the portal at {onboarding.portal_link()} and open the New Hire tab "
        f"to accept your offer, choose your joining date and complete onboarding.\n\n"
        f"Joining details:\n{onboarding.joining_details_text(job)}\n\nThe Hiring Team"
    )
    return send_email(candidate.email, f"Congratulations! You have been selected: {job.title}", body)


def propose_interview(candidate_round_id: int) -> None:
    """Background task: let the agent find a slot and create the pending interview."""
    from . import agent  # imported lazily: heavy, and tests replace agent.app

    db = SessionLocal()
    try:
        candidate_round = db.get(models.CandidateRound, candidate_round_id)
        if candidate_round is None:
            return
        candidate = db.get(models.Candidate, candidate_round.candidate_id)
        job = db.get(models.Job, candidate.job_id)
        agent.app.invoke(agent.build_initial_state(candidate, job, candidate_round_id))
    except Exception as exc:  # background task: never crash the worker
        print(f"propose_interview failed for round {candidate_round_id}: {exc}")
    finally:
        db.close()
