"""New-hire onboarding: offer answer, joining date, personal details.

Every email from here goes through automation.send_once, keyed per onboarding.
"""
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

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
    modules = [{**m, "done": i in done} for i, m in enumerate(plan.modules or [])]
    return {"plan_id": plan.plan_id, "status": plan.status, "total": len(modules),
            "done": len(done), "completed_modules": done, "modules": modules}


def toggle_training(db: Session, ob: models.Onboarding, index: int) -> models.Onboarding:
    """New hire ticks a module; finishing the plan completes the onboarding and tells HR."""
    from . import training

    if ob.status == "offer_declined":
        raise InvalidState("The offer was declined")
    plan = db.query(models.TrainingPlan).filter_by(candidate_id=ob.candidate_id).first()
    if plan is None:
        raise InvalidState("The training plan is not ready yet")
    try:
        plan = training.toggle_module(db, plan, index)
    except training.InvalidPlanState as exc:
        raise InvalidState(str(exc))
    if plan.status == "completed" and ob.status != "completed":
        ob.status = "completed"
        ob.completed_at = datetime.now(timezone.utc)
        db.commit()
        cand = ob.candidate
        automation.send_once(
            db, f"training_completed:{ob.onboarding_id}", settings.HR_EMAIL,
            f"Training completed: {cand.name} ({ob.job.title})",
            f"{cand.name} ({cand.email}) has completed every training module for {ob.job.title}. "
            f"Onboarding is complete.\n",
        )
    db.refresh(ob)
    return ob


# ---- documents ----------------------------------------------------------------

MAX_DOC_BYTES = 5 * 1024 * 1024
# extension -> (content type, magic bytes the file must start with)
ALLOWED_FILES = {
    ".pdf": ("application/pdf", (b"%PDF-",)),
    ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
}
UPLOAD_STATUSES = ("offer_accepted", "documents_verified", "joined", "completed")


class BadDocument(ValueError):
    """Unknown document type or a file that is not a real PDF/JPG/PNG (HTTP 400)."""


class DocumentTooLarge(ValueError):
    """Over MAX_DOC_BYTES (HTTP 413)."""


class DocumentNotFound(LookupError):
    """No upload for this document type (HTTP 404)."""


def _doc(db: Session, ob: models.Onboarding, doc_type: str):
    return db.query(models.OnboardingDocument).filter_by(onboarding_id=ob.onboarding_id, doc_type=doc_type).first()


def document_path(doc: models.OnboardingDocument) -> Path:
    return Path(settings.UPLOAD_DIR) / doc.stored_path


def _clean_filename(name) -> str:
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    return (base or "document")[:200]


def save_document(db: Session, ob: models.Onboarding, doc_type: str, filename, data: bytes):
    """Store (or replace) one document. Checks run before anything is written."""
    if ob.status not in UPLOAD_STATUSES:
        raise InvalidState("Accept the offer before uploading documents")
    if doc_type not in models.DOC_TYPES:
        raise BadDocument(f"Unknown document type '{doc_type}'")
    if len(data) > MAX_DOC_BYTES:
        raise DocumentTooLarge("Each document can be at most 5 MB")
    name = _clean_filename(filename)
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_FILES:
        raise BadDocument("Only PDF, JPG and PNG files are accepted")
    content_type, magics = ALLOWED_FILES[ext]
    if not data.startswith(magics):
        raise BadDocument(f"The file is not a valid {ext.lstrip('.').upper()}")
    doc = _doc(db, ob, doc_type)
    if doc is not None and doc.status == "approved":
        raise InvalidState("This document is already approved")

    ext = ".jpg" if ext == ".jpeg" else ext
    rel = f"{ob.onboarding_id}/{doc_type}{ext}"
    target = Path(settings.UPLOAD_DIR) / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, target)
    if doc is not None and doc.stored_path != rel:
        try:
            document_path(doc).unlink()
        except OSError:
            pass
    if doc is None:
        doc = models.OnboardingDocument(onboarding_id=ob.onboarding_id, doc_type=doc_type)
        db.add(doc)
    doc.filename, doc.content_type, doc.stored_path = name, content_type, rel
    doc.status, doc.reject_reason, doc.reviewed_at = "uploaded", None, None
    doc.uploaded_at = datetime.now(timezone.utc)
    db.commit()
    return doc


def get_document(db: Session, ob: models.Onboarding, doc_type: str) -> models.OnboardingDocument:
    doc = _doc(db, ob, doc_type)
    if doc is None or not document_path(doc).is_file():
        raise DocumentNotFound("Document not uploaded")
    return doc


def _reviewable(db: Session, ob: models.Onboarding, doc_type: str) -> models.OnboardingDocument:
    doc = _doc(db, ob, doc_type)
    if doc is None:
        raise DocumentNotFound("Document not uploaded")
    if doc.status != "uploaded":
        raise InvalidState(f"This document is already {doc.status}")
    return doc


DOC_LABELS = {"id_proof": "ID proof", "address_proof": "Address proof",
              "education_certificate": "Education certificate", "pan_card": "PAN card"}


def approve_document(db: Session, ob: models.Onboarding, doc_type: str) -> models.Onboarding:
    doc = _reviewable(db, ob, doc_type)
    doc.status, doc.reviewed_at = "approved", datetime.now(timezone.utc)
    db.commit()
    approved = {d.doc_type for d in db.query(models.OnboardingDocument)
                .filter_by(onboarding_id=ob.onboarding_id, status="approved")}
    if approved >= set(models.DOC_TYPES):
        if ob.status == "offer_accepted":
            ob.status = "documents_verified"
            db.commit()
        cand = ob.candidate
        automation.send_once(
            db, f"docs_verified:{ob.onboarding_id}", cand.email,
            f"Your documents are verified: {ob.job.title}",
            f"Hi {cand.name},\n\nAll your onboarding documents have been verified. Thank you!\n\n"
            f"Joining details:\n{joining_details_text(ob.job)}\n\nThe Hiring Team",
        )
    db.refresh(ob)
    return ob


def reject_document(db: Session, ob: models.Onboarding, doc_type: str, reason: str) -> models.Onboarding:
    doc = _reviewable(db, ob, doc_type)
    doc.status, doc.reject_reason, doc.reviewed_at = "rejected", reason, datetime.now(timezone.utc)
    db.commit()
    cand, label = ob.candidate, DOC_LABELS.get(doc_type, doc_type)
    automation.send_once(  # one email per uploaded file
        db, f"doc_rejected:{doc.document_id}:{doc.uploaded_at.isoformat()}", cand.email,
        f"Please upload your {label} again",
        f"Hi {cand.name},\n\nYour {label} could not be accepted.\nReason: {reason}\n\n"
        f"Please upload it again in the New Hire tab: {portal_link()}\n\nThe Hiring Team",
    )
    db.refresh(ob)
    return ob


def documents_out(db: Session, ob: models.Onboarding) -> list:
    docs = (db.query(models.OnboardingDocument).filter_by(onboarding_id=ob.onboarding_id)
              .order_by(models.OnboardingDocument.document_id).all())
    return [{"document_id": d.document_id, "doc_type": d.doc_type, "filename": d.filename,
             "status": d.status, "reject_reason": d.reject_reason, "uploaded_at": d.uploaded_at}
            for d in docs]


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
