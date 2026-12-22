"""Automatic, decision-free work: reminders, joining-day actions, the HR digest.

`send_once` records a key in `automation_log` only after a successful send, so a
failed send is retried on the next run and a repeated run sends nothing twice.
The scheduler (every 15 minutes) runs only when AUTOMATION_ENABLED=true.
"""
import json
import re
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import crud, models, round_actions
from .config import settings
from .database import SessionLocal
from .tools.calendar_tool import CreateCalendarEventTool

IST = timezone(timedelta(hours=5, minutes=30))
REMINDER_GAP = timedelta(hours=48)
MAX_REMINDERS = 3
EXAM_REMINDER_MAX_AGE = timedelta(days=7)  # older unused links get no surprise email
JOINING_ACTIONS_HOUR = 8
DIGEST_HOUR = 9
DEFAULT_DAY1_TIME = (10, 0)


# ---- exactly-once bookkeeping ------------------------------------------------

def already_sent(db: Session, key: str) -> bool:
    return db.query(models.AutomationLog.log_id).filter_by(key=key).first() is not None


def _record(db: Session, key: str, to: str) -> None:
    db.add(models.AutomationLog(key=key, sent_to=to))
    try:
        db.commit()
    except IntegrityError:  # another run recorded the same key meanwhile
        db.rollback()


def send_once(db: Session, key: str, to: str, subject: str, body: str) -> bool:
    """Send unless `key` was sent before. Returns True only when this call sent it."""
    if not to or already_sent(db, key):
        return False
    if not round_actions.send_email(to, subject, body):
        return False
    _record(db, key, to)
    return True


def _portal() -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/candidate"


def _due_reminders(start, now) -> int:
    """How many 48-hour reminders are due since `start` (0..3)."""
    if start is None:
        return 0
    return min(int((now - start) / REMINDER_GAP), MAX_REMINDERS)


# ---- reminders ---------------------------------------------------------------

def exam_reminders(db: Session, now: datetime) -> None:
    exams = (db.query(models.CandidateExam)
               .filter(models.CandidateExam.status == "pending",
                       models.CandidateExam.created_at <= now - REMINDER_GAP,
                       models.CandidateExam.created_at >= now - EXAM_REMINDER_MAX_AGE)
               .all())
    for ce in exams:
        if ce.candidate_round_id:
            cr = db.get(models.CandidateRound, ce.candidate_round_id)
            if cr is None or cr.status != "scheduled":
                continue
        cand = ce.candidate
        job = db.get(models.Job, cand.job_id)
        link = f"{settings.FRONTEND_URL.rstrip('/')}/exam/{ce.access_token}"
        send_once(db, f"exam_reminder:{ce.candidate_exam_id}", cand.email,
                  f"Reminder: your assessment for {job.title}",
                  f"Hi {cand.name},\n\nA quick reminder that your online assessment for {job.title} "
                  f"is still waiting for you. Your personal link:\n{link}\n\nThe Hiring Team")


def offer_reminders(db: Session, now: datetime) -> None:
    for ob in db.query(models.Onboarding).filter_by(status="offer_sent").all():
        n = _due_reminders(ob.offer_sent_at, now)
        if n:
            cand = ob.candidate
            send_once(db, f"offer_reminder:{ob.onboarding_id}:{n}", cand.email,
                      f"Reminder: your offer for {ob.job.title} is waiting",
                      f"Hi {cand.name},\n\nYour offer for the {ob.job.title} position is waiting for your "
                      f"answer. Please log in at {_portal()} and open the New Hire tab to accept it and "
                      f"choose your joining date.\n\nThe Hiring Team")


def missing_documents(db: Session, ob: models.Onboarding) -> list:
    """Document types not uploaded yet or rejected, in the standard order."""
    have = {d.doc_type: d.status for d in
            db.query(models.OnboardingDocument).filter_by(onboarding_id=ob.onboarding_id)}
    return [t for t in models.DOC_TYPES if have.get(t) in (None, "rejected")]


def document_reminders(db: Session, now: datetime) -> None:
    from .onboarding import DOC_LABELS

    obs = db.query(models.Onboarding).filter(models.Onboarding.status.in_(("offer_accepted", "joined"))).all()
    for ob in obs:
        missing = missing_documents(db, ob)
        n = _due_reminders(ob.responded_at, now)
        if missing and n:
            cand = ob.candidate
            items = "\n".join(f"- {DOC_LABELS[t]}" for t in missing)
            send_once(db, f"doc_reminder:{ob.onboarding_id}:{n}", cand.email,
                      "Reminder: please upload your onboarding documents",
                      f"Hi {cand.name},\n\nThese documents are still needed for your onboarding:\n{items}\n\n"
                      f"Please upload them (PDF, JPG or PNG, up to 5 MB each) in the New Hire tab: "
                      f"{_portal()}\n\nThe Hiring Team")


# ---- joining day -------------------------------------------------------------

_TIME_RE = re.compile(r"^\s*(\d{1,2})(?:[:.](\d{2}))?\s*([ap])?\.?\s*m?\.?\s*$", re.IGNORECASE)


def parse_reporting_time(text):
    """'10:00 AM', '9:30 am', '2 PM', '14:30' -> (hour, minute); anything else -> None."""
    m = _TIME_RE.match(text or "")
    if not m:
        return None
    hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if ampm:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if ampm == "p" else 0)
    elif m.group(2) is None:
        return None  # a bare number like "10" is too ambiguous
    if hour > 23 or minute > 59:
        return None
    return hour, minute


def _day1_calendar(db: Session, ob: models.Onboarding) -> None:
    key = f"day1_calendar:{ob.onboarding_id}"
    if already_sent(db, key):
        return
    cand, job = ob.candidate, ob.job
    hour, minute = parse_reporting_time(job.reporting_time) or DEFAULT_DAY1_TIME
    start = datetime.combine(ob.joining_date, time(hour, minute), IST)
    try:
        reply = CreateCalendarEventTool().invoke({
            "summary": f"Day 1 orientation & buddy intro: {cand.name}",
            "start_time": start.isoformat(),
            "end_time": (start + timedelta(hours=1)).isoformat(),
            "attendees": [cand.email, settings.HR_EMAIL],
            "location": job.onboarding_location or "Office",
        })
        ok = "error" not in json.loads(reply)
    except Exception as exc:
        print(f"Day 1 calendar invite failed for onboarding {ob.onboarding_id}: {exc}")
        ok = False
    if ok:
        _record(db, key, cand.email)


def joining_day(db: Session, now: datetime) -> None:
    """From 08:00 IST on the joining date: invite, welcome email, training starts, status joined."""
    from .onboarding import joining_details_text

    local = now.astimezone(IST)
    if local.hour < JOINING_ACTIONS_HOUR:
        return
    today = local.date()
    M = models.Onboarding
    obs = (db.query(M)
             .filter(M.joining_date <= today,
                     or_(M.status.in_(("offer_accepted", "documents_verified")),
                         and_(M.status == "joined", M.joining_date == today)))  # same-day retries
             .all())
    for ob in obs:
        cand, job = ob.candidate, ob.job
        if ob.joining_date == today:
            _day1_calendar(db, ob)
        send_once(db, f"day1_welcome:{ob.onboarding_id}", cand.email,
                  f"Welcome to your first day: {job.title}",
                  f"Hi {cand.name},\n\nWelcome aboard! Today is your first day as {job.title}.\n\n"
                  f"Joining details:\n{joining_details_text(job)}\n\n"
                  f"Your training plan is in the New Hire tab: {_portal()}\n\nThe Hiring Team")
        plan = db.query(models.TrainingPlan).filter_by(candidate_id=ob.candidate_id).first()
        if plan is not None and plan.status == "approved":
            plan.status = "in_progress"
        if ob.status != "joined":
            ob.status = "joined"
            ob.joined_at = now
        db.commit()


# ---- HR digest ---------------------------------------------------------------

def _digest_sections(db: Session, today) -> list:
    M = models.Onboarding
    decisions = [i for i in crud.get_round_work_items(db, "decision")
                 if i["round_type"] != "exam" or i["ai_status"] == "failed"]
    docs = (db.query(models.OnboardingDocument).filter_by(status="uploaded").all())
    doc_names = {}
    for d in docs:
        name = db.get(M, d.onboarding_id).candidate.name
        doc_names[name] = doc_names.get(name, 0) + 1
    active = ("offer_accepted", "documents_verified", "joined")
    joining_today = db.query(M).filter(M.joining_date == today, M.status.in_(active)).all()
    joining_soon = (db.query(M).filter(M.joining_date > today, M.joining_date <= today + timedelta(days=7),
                                       M.status.in_(("offer_accepted", "documents_verified"))).all())
    unverified = [ob for ob in db.query(M).filter(M.status.in_(("offer_accepted", "joined")),
                                                  M.joining_date <= today + timedelta(days=7)).all()
                  if len({d.doc_type for d in db.query(models.OnboardingDocument)
                          .filter_by(onboarding_id=ob.onboarding_id, status="approved")}) < len(models.DOC_TYPES)]
    pending_slots = db.query(models.PendingInterview).filter_by(status="pending").all()
    plans = db.query(models.TrainingPlan).filter_by(status="pending_approval").all()
    return [
        ("Interview slots to approve", [p.candidate.name for p in pending_slots]),
        ("Exam rounds to start", [i["candidate_name"] for i in crud.get_round_work_items(db, "start")]),
        ("Rounds to decide", [f"{i['candidate_name']} ({i['round_name']})" for i in decisions]),
        ("Final approvals", [i["candidate_name"] for i in crud.get_final_approvals(db)]),
        ("Training plans to approve", [p.candidate.name for p in plans]),
        ("Documents to review", [f"{n} ({c})" for n, c in doc_names.items()], len(docs)),
        ("Joining today", [ob.candidate.name for ob in joining_today]),
        ("Joining in the next 7 days", [f"{ob.candidate.name} ({ob.joining_date.isoformat()})" for ob in joining_soon]),
        ("New hires with documents not verified", [ob.candidate.name for ob in unverified]),
    ]


def hr_digest(db: Session, now: datetime) -> None:
    """09:00 IST, once a day, only when something needs HR."""
    local = now.astimezone(IST)
    key = f"digest:{local.date().isoformat()}"
    if local.hour < DIGEST_HOUR or already_sent(db, key):
        return
    lines, total = [], 0
    for section in _digest_sections(db, local.date()):
        title, names = section[0], section[1]
        count = section[2] if len(section) > 2 else len(names)
        if count:
            total += count
            lines.append(f"{title}: {count}\n  " + ", ".join(names))
    if not lines:
        return
    send_once(db, key, settings.HR_EMAIL, f"HR daily summary for {local.date().isoformat()}",
              "Good morning! Here is what needs your attention today.\n\n" + "\n\n".join(lines)
              + f"\n\nOpen the dashboard: {settings.FRONTEND_URL.rstrip('/')}/hr\n")


# ---- screened-out applicants -------------------------------------------------

def send_screened_out_email(candidate_id: int) -> None:
    """Background task after upload: tell a screened-out applicant, once."""
    db = SessionLocal()
    try:
        cand = db.get(models.Candidate, candidate_id)
        if cand is None or cand.pipeline_status != "screened_out":
            return
        job = db.get(models.Job, cand.job_id)
        send_once(db, f"screened_out:{candidate_id}", cand.email, f"Update on your application: {job.title}",
                  f"Hi {cand.name},\n\nThank you for applying for the {job.title} position. After reviewing "
                  f"your profile we will not be moving forward with your application this time.\n\n"
                  f"We wish you the best in your search.\n\nThe Hiring Team")
    except Exception as exc:
        print(f"screened-out email failed for candidate {candidate_id}: {exc}")
    finally:
        db.close()


# ---- runner and scheduler ----------------------------------------------------

JOBS = ("exam_reminders", "offer_reminders", "document_reminders", "joining_day", "hr_digest")


def run_all(db: Session, now: datetime) -> dict:
    """Run every job; one failing job never stops the others. Returns emails/invites per job."""
    counts = {}
    for name in JOBS:
        before = db.query(models.AutomationLog).count()
        try:
            globals()[name](db, now)
        except Exception as exc:
            db.rollback()
            print(f"automation job {name} failed: {exc}")
        counts[name] = db.query(models.AutomationLog).count() - before
    return counts


_scheduler = None


def _tick() -> None:
    db = SessionLocal()
    try:
        run_all(db, datetime.now(IST))
    finally:
        db.close()


def start_scheduler():
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    from apscheduler.schedulers.background import BackgroundScheduler

    scheduler = BackgroundScheduler(timezone=IST)
    scheduler.add_job(_tick, "interval", minutes=15, id="automation", max_instances=1, coalesce=True,
                      next_run_time=datetime.now(IST) + timedelta(minutes=1))
    scheduler.start()
    _scheduler = scheduler
    return scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def scheduler_running() -> bool:
    return _scheduler is not None
