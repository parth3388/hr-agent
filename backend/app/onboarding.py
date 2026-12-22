"""New-hire onboarding: offer answer, joining date, personal details.

Every email from here goes through automation.send_once, keyed per onboarding.
"""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from . import automation, models
from .config import settings

IST = timezone(timedelta(hours=5, minutes=30))
MAX_JOINING_DAYS = 90
DETAIL_FIELDS = ("phone", "address", "emergency_name", "emergency_phone")


class InvalidState(Exception):
    """The onboarding is not in a state that allows this action (HTTP 409)."""


class InvalidJoiningDate(ValueError):
    """Joining date outside tomorrow..90 days ahead (HTTP 422)."""


def today_ist() -> date:
    return datetime.now(IST).date()


def portal_link() -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/candidate"


def joining_details_text(job: models.Job) -> str:
    """The Day 1 details HR entered for the job, one line each; missing ones are left out."""
    lines = []
    if job.onboarding_location:
        lines.append(f"Training location: {job.onboarding_location}")
    if job.reporting_time:
        lines.append(f"Reporting time: {job.reporting_time}")
    contact = ", ".join(x for x in (job.contact_email, job.contact_phone) if x)
    if job.contact_name or contact:
        who = job.contact_name or "Your contact"
        lines.append(f"Whom to meet: {who}" + (f" ({contact})" if contact else ""))
    if not lines:
        return "HR will share the training location, reporting time and whom to meet before you join."
    return "\n".join(lines)


def start(db: Session, candidate_id: int) -> models.Onboarding:
    """Create the onboarding for a selected candidate; returns the existing one if any."""
    ob = db.query(models.Onboarding).filter_by(candidate_id=candidate_id).first()
    if ob:
        return ob
    candidate = db.get(models.Candidate, candidate_id)
    ob = models.Onboarding(candidate_id=candidate_id, job_id=candidate.job_id, status="offer_sent",
                           offer_sent_at=datetime.now(timezone.utc))
    db.add(ob)
    db.commit()
    db.refresh(ob)
    return ob


def validate_joining_date(joining_date: date) -> None:
    today = today_ist()
    if not today < joining_date <= today + timedelta(days=MAX_JOINING_DAYS):
        raise InvalidJoiningDate(f"Joining date must be between tomorrow and {MAX_JOINING_DAYS} days from today")


def accept(db: Session, ob: models.Onboarding, joining_date: date) -> models.Onboarding:
    if ob.status != "offer_sent":
        raise InvalidState("The offer has already been answered")
    validate_joining_date(joining_date)
    ob.status = "offer_accepted"
    ob.joining_date = joining_date
    ob.responded_at = datetime.now(timezone.utc)
    db.commit()
    cand, job = ob.candidate, ob.job
    when = joining_date.isoformat()
    automation.send_once(
        db, f"offer_accepted_hr:{ob.onboarding_id}", settings.HR_EMAIL,
        f"Offer accepted: {cand.name} ({job.title})",
        f"{cand.name} ({cand.email}) accepted the offer for {job.title}.\nJoining date: {when}\n",
    )
    automation.send_once(
        db, f"offer_accepted_hire:{ob.onboarding_id}", cand.email,
        f"Welcome aboard! Your joining date: {when}",
        f"Hi {cand.name},\n\nThank you for accepting our offer for the {job.title} position. "
        f"Your joining date is {when}.\n\nJoining details:\n{joining_details_text(job)}\n\n"
        f"Please log in at {portal_link()} and open the New Hire tab to add your details "
        f"and upload your documents.\n\nThe Hiring Team",
    )
    db.refresh(ob)
    return ob


def decline(db: Session, ob: models.Onboarding, reason) -> models.Onboarding:
    if ob.status != "offer_sent":
        raise InvalidState("The offer has already been answered")
    ob.status = "offer_declined"
    ob.decline_reason = (reason or "").strip() or None
    ob.responded_at = datetime.now(timezone.utc)
    db.commit()
    cand, job = ob.candidate, ob.job
    automation.send_once(
        db, f"offer_declined_hr:{ob.onboarding_id}", settings.HR_EMAIL,
        f"Offer declined: {cand.name} ({job.title})",
        f"{cand.name} ({cand.email}) declined the offer for {job.title}.\n"
        f"Reason: {ob.decline_reason or 'not given'}\n",
    )
    db.refresh(ob)
    return ob


def update_details(db: Session, ob: models.Onboarding, details: dict) -> models.Onboarding:
    if ob.status == "offer_declined":
        raise InvalidState("The offer was declined")
    for field in DETAIL_FIELDS:
        if field in details:
            value = details[field]
            setattr(ob, field, value.strip() if isinstance(value, str) and value.strip() else None)
    db.commit()
    db.refresh(ob)
    return ob


def training_summary(db: Session, candidate_id: int):
    plan = db.query(models.TrainingPlan).filter_by(candidate_id=candidate_id).first()
    if plan is None:
        return None
    done = sorted(set(plan.completed_modules or []))
    return {"plan_id": plan.plan_id, "status": plan.status, "total": len(plan.modules or []),
            "done": len(done), "completed_modules": done, "modules": plan.modules or []}


def documents_out(db: Session, ob: models.Onboarding) -> list:
    return []  # documents arrive in the next step


def to_out(db: Session, ob: models.Onboarding) -> dict:
    cand, job = ob.candidate, ob.job
    out = {c: getattr(ob, c) for c in (
        "onboarding_id", "candidate_id", "job_id", "status", "joining_date", "decline_reason",
        *DETAIL_FIELDS, "offer_sent_at", "responded_at", "joined_at", "completed_at")}
    out.update(candidate_name=cand.name, candidate_email=cand.email, job_title=job.title,
               joining_details=job, documents=documents_out(db, ob),
               training=training_summary(db, ob.candidate_id))
    return out


def for_email(db: Session, email: str) -> list:
    return (db.query(models.Onboarding).join(models.Candidate)
              .filter(func.lower(models.Candidate.email) == (email or "").strip().lower())
              .order_by(models.Onboarding.onboarding_id.desc()).all())
