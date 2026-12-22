import json
from datetime import datetime, timedelta, timezone

import pytest

from app import agent, crud, models, rounds
from app.database import SessionLocal

CAL_OK = '{"status": "Event created successfully!", "html_link": "x", "meet_link": "https://meet.google.com/abc-defg-hij"}'


@pytest.fixture
def google(monkeypatch):
    """Fake Calendar, Gmail and exam generator used by the approval workflow."""
    rec = {"emails": [], "events": []}

    class FakeGmail:
        def invoke(self, args):
            rec["emails"].append(args)
            return "Email sent successfully! Message ID: 1"

    class FakeCalendar:
        def invoke(self, args):
            rec["events"].append(args)
            return CAL_OK

    class FakeExam:
        def invoke(self, args):
            s = SessionLocal()
            try:
                exam = crud.create_exam(s, args["job_id"], {"questions": [{"question_text": "Q"}]})
                return json.dumps({"exam_id": exam.exam_id, "success": True})
            finally:
                s.close()

    monkeypatch.setattr(agent, "SendGmailTool", FakeGmail)
    monkeypatch.setattr(agent, "CreateCalendarEventTool", FakeCalendar)
    monkeypatch.setattr(agent, "GenerateExamTool", FakeExam)
    return rec


def _approved_interview(db, cand, job_id, candidate_round_id=None, summary="Technical Interview with Ann"):
    start = datetime.now(timezone.utc) + timedelta(days=2)
    pi = models.PendingInterview(
        candidate_id=cand.candidate_id,
        job_id=job_id,
        candidate_round_id=candidate_round_id,
        summary=summary,
        proposed_start_time=start,
        proposed_end_time=start + timedelta(hours=1),
        status="approved",
    )
    db.add(pi)
    db.commit()
    db.refresh(pi)
    return pi


def test_round_interview_approval_schedules_round_without_exam(db, make_job, make_candidate, google):
    job = make_job(rounds=[{"round_type": "technical_interview"}])
    cand = make_candidate(job["job_id"], email="ann@example.com")
    cr = rounds.begin_pipeline(db, cand)
    pi = _approved_interview(db, cand, job["job_id"], cr.candidate_round_id)

    agent.run_approval_workflow(pi.interview_id)

    db.expire_all()
    pi = db.get(models.PendingInterview, pi.interview_id)
    assert pi.status == "scheduled"
    assert pi.meet_link == "https://meet.google.com/abc-defg-hij"
    assert db.get(models.CandidateRound, cr.candidate_round_id).status == "scheduled"
    assert db.query(models.CandidateExam).count() == 0
    assert [e["to"] for e in google["emails"]] == ["ann@example.com"]
    assert "https://meet.google.com/abc-defg-hij" in google["emails"][0]["body"]
    assert "ann@example.com" in google["events"][0]["attendees"]


def test_legacy_interview_approval_unchanged(db, make_job, make_candidate, google):
    job = make_job()
    cand = make_candidate(job["job_id"], email="old@example.com")
    pi = _approved_interview(db, cand, job["job_id"], candidate_round_id=None, summary="Interview with Old")

    agent.run_approval_workflow(pi.interview_id)

    db.expire_all()
    assert db.get(models.PendingInterview, pi.interview_id).status == "scheduled"
    assert db.query(models.CandidateExam).count() == 1  # legacy flow still sends an exam
    assert [e["to"] for e in google["emails"]] == ["old@example.com"]


def _scheduled_exam_round(db, make_job, make_candidate):
    job = make_job(rounds=[{"round_type": "exam"}])
    cand = make_candidate(job["job_id"])
    cr = rounds.begin_pipeline(db, cand)
    exam = crud.create_exam(db, job["job_id"], {"questions": []})
    ce = crud.create_candidate_exam(db, cand.candidate_id, exam.exam_id, candidate_round_id=cr.candidate_round_id)
    cr.status = "scheduled"
    db.commit()
    return cr, ce


def test_exam_submit_moves_round_to_awaiting_decision(client, db, make_job, make_candidate):
    cr, ce = _scheduled_exam_round(db, make_job, make_candidate)
    r = client.post(f"/exam/{ce.access_token}/submit", json={"answers": {"1": "a"}})
    assert r.status_code == 200
    db.expire_all()
    assert db.get(models.CandidateRound, cr.candidate_round_id).status == "awaiting_decision"


def test_exam_submit_twice_is_rejected(client, db, make_job, make_candidate):
    cr, ce = _scheduled_exam_round(db, make_job, make_candidate)
    assert client.post(f"/exam/{ce.access_token}/submit", json={"answers": {"1": "a"}}).status_code == 200
    cr_row = db.get(models.CandidateRound, cr.candidate_round_id)
    cr_row.status = "passed"  # HR already moved on
    db.commit()
    again = client.post(f"/exam/{ce.access_token}/submit", json={"answers": {"1": "changed"}})
    assert again.status_code == 404
    db.expire_all()
    assert db.get(models.CandidateRound, cr.candidate_round_id).status == "passed"
    assert db.get(models.CandidateExam, ce.candidate_exam_id).answers == {"1": "a"}
