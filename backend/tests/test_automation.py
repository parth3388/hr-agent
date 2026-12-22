import json
from datetime import datetime, timedelta

import pytest

from app import automation, models
from app.config import settings
from app.onboarding import IST
from tests.test_round_endpoints import PDF

NOW = datetime(2027, 1, 11, 9, 30, tzinfo=IST)  # a Monday, 09:30 IST
TODAY = NOW.date()


@pytest.fixture
def calendar(monkeypatch):
    """Fake Google Calendar: records every event; set ["fail"] to make it fail."""
    state = {"events": [], "fail": False}

    class FakeCalendarTool:
        def invoke(self, args):
            if state["fail"]:
                return json.dumps({"error": "calendar down"})
            state["events"].append(args)
            return json.dumps({"status": "Event created successfully!", "html_link": "x"})

    monkeypatch.setattr(automation, "CreateCalendarEventTool", FakeCalendarTool)
    return state


def _job(db, **details):
    job = models.Job(title="Backend Dev", description_text="jd", status="open", **details)
    db.add(job)
    db.commit()
    return job


def _candidate(db, job, email="ann@example.com", status="selected"):
    c = models.Candidate(job_id=job.job_id, name="Ann", email=email, fit_score=0.9, pipeline_status=status)
    db.add(c)
    db.commit()
    return c


def _onboarding(db, status="offer_sent", email="ann@example.com", job=None, **fields):
    job = job or _job(db, onboarding_location="Tower B, Gurugram", reporting_time="9:30 AM",
                      contact_name="Priya Sharma")
    c = _candidate(db, job, email=email)
    ob = models.Onboarding(candidate_id=c.candidate_id, job_id=job.job_id, status=status, **fields)
    db.add(ob)
    db.commit()
    return ob


def _plan(db, ob, status="approved"):
    plan = models.TrainingPlan(candidate_id=ob.candidate_id, job_id=ob.job_id, path="general",
                               modules=[{"title": "Orientation"}], status=status)
    db.add(plan)
    db.commit()
    return plan


def _doc(db, ob, doc_type, status):
    db.add(models.OnboardingDocument(onboarding_id=ob.onboarding_id, doc_type=doc_type, filename="f.pdf",
                                     content_type="application/pdf", stored_path="x", status=status))
    db.commit()


def test_send_once_is_idempotent_and_retries_failures(db, sent, email_ok):
    email_ok["value"] = False
    assert automation.send_once(db, "k", "a@example.com", "S", "B") is False
    email_ok["value"] = True
    assert automation.send_once(db, "k", "a@example.com", "S", "B") is True
    assert automation.send_once(db, "k", "a@example.com", "S", "B") is False
    assert len(sent) == 2 and db.query(models.AutomationLog).count() == 1


def _pending_exam(db, created_at, status="pending", round_status="scheduled"):
    job = _job(db)
    c = _candidate(db, job, email="rahul@example.com", status="in_round")
    jr = models.JobRound(job_id=job.job_id, position=1, round_type="exam", name="Online Exam")
    db.add(jr)
    db.flush()
    cr = models.CandidateRound(candidate_id=c.candidate_id, round_id=jr.round_id, status=round_status)
    exam = models.Exam(job_id=job.job_id, questions={"questions": []})
    db.add_all([cr, exam])
    db.flush()
    ce = models.CandidateExam(candidate_id=c.candidate_id, exam_id=exam.exam_id, access_token="tok123",
                              candidate_round_id=cr.candidate_round_id, status=status, created_at=created_at)
    db.add(ce)
    db.commit()
    return ce


def test_exam_reminder_after_48h_once(db, sent):
    _pending_exam(db, created_at=NOW - timedelta(hours=49))
    automation.exam_reminders(db, NOW - timedelta(hours=2))  # only 47 h old then
    assert sent == []
    automation.exam_reminders(db, NOW)
    automation.exam_reminders(db, NOW + timedelta(days=1))
    assert len(sent) == 1
    to, subject, body = sent[0]
    assert to == "rahul@example.com" and "reminder" in subject.lower() and "/exam/tok123" in body


@pytest.mark.parametrize("kwargs", [
    {"status": "completed"},                     # already submitted
    {"round_status": "failed"},                  # round closed
    {"created_at": NOW - timedelta(days=10)},    # stale link from long ago: no surprise email
])
def test_exam_reminder_skips(db, sent, kwargs):
    _pending_exam(db, **{"created_at": NOW - timedelta(hours=49), **kwargs})
    automation.exam_reminders(db, NOW)
    assert sent == []


def test_offer_reminder_every_48h_max_3(db, sent):
    start = NOW - timedelta(hours=1)
    _onboarding(db, offer_sent_at=start)
    for hours, expected in [(47, 0), (49, 1), (50, 1), (97, 2), (145, 3), (193, 3), (400, 3)]:
        automation.offer_reminders(db, start + timedelta(hours=hours))
        assert len(sent) == expected, hours
    assert all(to == "ann@example.com" and "/candidate" in body for to, _, body in sent)


def test_offer_reminder_stops_after_answer(db, sent):
    _onboarding(db, status="offer_accepted", offer_sent_at=NOW - timedelta(days=5))
    automation.offer_reminders(db, NOW)
    assert sent == []


def test_document_reminder_counts_missing_and_rejected(db, sent):
    ob = _onboarding(db, status="offer_accepted", responded_at=NOW - timedelta(hours=49),
                     joining_date=TODAY + timedelta(days=10))
    _doc(db, ob, "id_proof", "approved")
    _doc(db, ob, "address_proof", "rejected")
    _doc(db, ob, "education_certificate", "uploaded")
    automation.document_reminders(db, NOW - timedelta(hours=2))
    assert sent == []
    automation.document_reminders(db, NOW)
    automation.document_reminders(db, NOW)
    assert len(sent) == 1
    body = sent[0][2]
    assert "Address proof" in body and "PAN card" in body
    assert "ID proof" not in body and "Education certificate" not in body


def test_document_reminder_not_sent_when_nothing_missing(db, sent):
    ob = _onboarding(db, status="offer_accepted", responded_at=NOW - timedelta(days=3))
    for t in models.DOC_TYPES:
        _doc(db, ob, t, "uploaded")
    automation.document_reminders(db, NOW)
    assert sent == []


def test_joining_day_actions_once(db, sent, calendar):
    ob = _onboarding(db, status="offer_accepted", joining_date=TODAY)
    plan = _plan(db, ob)
    automation.joining_day(db, NOW.replace(hour=7, minute=30))  # before 08:00 IST
    assert calendar["events"] == [] and sent == []
    automation.joining_day(db, NOW)
    automation.joining_day(db, NOW + timedelta(hours=2))
    assert len(calendar["events"]) == 1
    event = calendar["events"][0]
    start = datetime.fromisoformat(event["start_time"]).astimezone(IST)
    assert (start.date(), start.hour, start.minute) == (TODAY, 9, 30)
    assert datetime.fromisoformat(event["end_time"]) - datetime.fromisoformat(event["start_time"]) == timedelta(hours=1)
    assert event["location"] == "Tower B, Gurugram"
    assert set(event["attendees"]) == {"ann@example.com", settings.HR_EMAIL}
    welcome = [m for m in sent if m[0] == "ann@example.com"]
    assert len(welcome) == 1 and "Priya Sharma" in welcome[0][2] and "Tower B" in welcome[0][2]
    db.expire_all()
    assert db.get(models.TrainingPlan, plan.plan_id).status == "in_progress"
    ob = db.get(models.Onboarding, ob.onboarding_id)
    assert ob.status == "joined" and ob.joined_at is not None


def test_joining_day_defaults_to_10am_and_retries_calendar(db, sent, calendar):
    job = _job(db, reporting_time="after lunch")
    ob = _onboarding(db, status="documents_verified", joining_date=TODAY, job=job)
    calendar["fail"] = True
    automation.joining_day(db, NOW)
    db.expire_all()
    assert db.get(models.Onboarding, ob.onboarding_id).status == "joined"  # Day 1 still happens
    calendar["fail"] = False
    automation.joining_day(db, NOW + timedelta(minutes=15))
    automation.joining_day(db, NOW + timedelta(minutes=30))
    assert len(calendar["events"]) == 1
    start = datetime.fromisoformat(calendar["events"][0]["start_time"]).astimezone(IST)
    assert (start.hour, start.minute) == (10, 0)
    welcome = [m for m in sent if m[0] == "ann@example.com"]
    assert len(welcome) == 1 and "Reporting time: after lunch" in welcome[0][2]  # shown as HR typed it


def test_joining_day_skips_future_and_declined(db, sent, calendar):
    _onboarding(db, status="offer_accepted", joining_date=TODAY + timedelta(days=1))
    _onboarding(db, status="offer_declined", joining_date=TODAY, email="bob@example.com")
    automation.joining_day(db, NOW)
    assert calendar["events"] == [] and sent == []


@pytest.mark.parametrize("text,expected", [
    ("10:00 AM", (10, 0)), ("9:30 am", (9, 30)), ("2 PM", (14, 0)), ("14:30", (14, 30)),
    ("12:15 PM", (12, 15)), ("12 AM", (0, 0)), ("after lunch", None), ("25:00", None), (None, None),
])
def test_parse_reporting_time(text, expected):
    assert automation.parse_reporting_time(text) == expected


def test_digest_only_when_pending_and_once_per_day(db, sent):
    automation.hr_digest(db, NOW)
    assert sent == []  # nothing pending: no email
    ob = _onboarding(db, status="offer_accepted", joining_date=TODAY + timedelta(days=3))
    _doc(db, ob, "id_proof", "uploaded")
    automation.hr_digest(db, NOW.replace(hour=8, minute=59))
    assert sent == []  # before 09:00 IST
    automation.hr_digest(db, NOW)
    automation.hr_digest(db, NOW + timedelta(hours=3))
    assert len(sent) == 1
    to, subject, body = sent[0]
    assert to == settings.HR_EMAIL
    assert "Documents to review: 1" in body and "Joining in the next 7 days: 1" in body and "Ann" in body
    automation.hr_digest(db, NOW + timedelta(days=1))
    assert len(sent) == 2


def test_run_all_keeps_going_when_one_job_fails(db, sent, monkeypatch):
    _onboarding(db, offer_sent_at=NOW - timedelta(hours=49))

    def boom(db, now):
        raise RuntimeError("broken job")

    monkeypatch.setattr(automation, "exam_reminders", boom)
    counts = automation.run_all(db, NOW)
    assert counts["offer_reminders"] == 1 and counts["exam_reminders"] == 0
    assert len(sent) == 1


def test_screened_out_email_once(client, make_job, monkeypatch, sent):
    from app import crud

    job = make_job()
    monkeypatch.setattr(crud, "_create_embedding", lambda t: [0.0, 1.0] + [0.0] * 766)  # low fit
    r = client.post(f"/jobs/{job['job_id']}/candidates", data={"name": "Low", "email": "low@example.com"},
                    files={"resume": ("r.pdf", PDF, "application/pdf")})
    assert r.status_code == 201
    mails = [m for m in sent if m[0] == "low@example.com"]
    assert len(mails) == 1 and mails[0][1].startswith("Update on your application")
    automation.send_screened_out_email(r.json()["candidate_id"])
    assert len([m for m in sent if m[0] == "low@example.com"]) == 1


def test_no_screened_out_email_for_strong_match(client, make_job, sent):
    job = make_job()
    r = client.post(f"/jobs/{job['job_id']}/candidates", data={"name": "Top", "email": "top@example.com"},
                    files={"resume": ("r.pdf", PDF, "application/pdf")})
    assert r.status_code == 201
    assert [m for m in sent if m[0] == "top@example.com"] == []


def test_scheduler_off_by_default(client):
    assert settings.AUTOMATION_ENABLED is False
    assert automation.scheduler_running() is False


def test_scheduler_runs_every_15_minutes_when_started():
    scheduler = automation.start_scheduler()
    try:
        assert automation.scheduler_running() is True
        assert automation.start_scheduler() is scheduler  # starting twice keeps one scheduler
        job = scheduler.get_job("automation")
        assert job.trigger.interval == timedelta(minutes=15)
    finally:
        automation.stop_scheduler()
    assert automation.scheduler_running() is False


def test_manual_run_endpoint_is_hr_only(client, as_user):
    r = client.post("/automation/run")
    assert r.status_code == 200 and "offer_reminders" in r.json()
    assert as_user("candidate", "ann@example.com").post("/automation/run").status_code == 403
