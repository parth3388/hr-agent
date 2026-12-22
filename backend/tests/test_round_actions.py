import json

import pytest

from app import agent, crud, models, round_actions, rounds, schemas
from app.config import settings
from app.database import SessionLocal


@pytest.fixture
def exam_tool(monkeypatch):
    """Replace the Gemini exam generator; records how often it ran."""
    state = {"calls": 0, "fail": False}

    class FakeExamTool:
        def invoke(self, args):
            state["calls"] += 1
            if state["fail"]:
                return json.dumps({"error": "429 quota", "success": False})
            s = SessionLocal()
            try:
                exam = crud.create_exam(s, args["job_id"], {"questions": [{"question_text": "Q1"}]})
                return json.dumps({"exam_id": exam.exam_id, "success": True})
            finally:
                s.close()

    monkeypatch.setattr(round_actions, "GenerateExamTool", FakeExamTool)
    return state


def _exam_round(db, make_job, make_candidate, email="ann@example.com"):
    job = make_job(title="Backend Engineer", rounds=[{"round_type": "exam"}])
    cand = make_candidate(job["job_id"], email=email)
    return cand, rounds.begin_pipeline(db, cand)


def test_send_exam_invite_creates_linked_candidate_exam_and_emails_link(
    db, make_job, make_candidate, exam_tool, sent
):
    cand, cr = _exam_round(db, make_job, make_candidate)
    assert round_actions.send_exam_invite(db, cr) is True
    ce = db.query(models.CandidateExam).one()
    assert ce.candidate_round_id == cr.candidate_round_id
    assert ce.candidate_id == cand.candidate_id
    to, subject, body = sent[0]
    assert to == cand.email
    assert "Backend Engineer" in subject + body
    assert f"{settings.FRONTEND_URL.rstrip('/')}/exam/{ce.access_token}" in body


def test_exam_is_reused_for_second_candidate(db, make_job, make_candidate, exam_tool):
    job = make_job(rounds=[{"round_type": "exam"}])
    for i in range(2):
        cand = make_candidate(job["job_id"], email=f"c{i}@example.com")
        cr = rounds.begin_pipeline(db, cand)
        round_actions.send_exam_invite(db, cr)
    assert exam_tool["calls"] == 1
    assert db.query(models.Exam).count() == 1
    assert db.query(models.CandidateExam).count() == 2


def test_exam_generation_failure_raises_and_creates_nothing(db, make_job, make_candidate, exam_tool, sent):
    exam_tool["fail"] = True
    cand, cr = _exam_round(db, make_job, make_candidate)
    with pytest.raises(round_actions.ActionFailed):
        round_actions.send_exam_invite(db, cr)
    assert db.query(models.CandidateExam).count() == 0
    assert db.query(models.Exam).count() == 0
    assert sent == []


def test_email_failure_returns_false(db, make_job, make_candidate, exam_tool, email_ok):
    email_ok["value"] = False
    cand, cr = _exam_round(db, make_job, make_candidate)
    assert round_actions.send_exam_invite(db, cr) is False


def test_selection_and_rejection_emails(db, make_job, make_candidate, sent):
    job = make_job(title="Data Analyst")
    cand = make_candidate(job["job_id"], name="Ann", email="ann@example.com")
    jobrow = db.get(models.Job, job["job_id"])
    assert round_actions.send_selection_email(cand, jobrow) is True
    assert round_actions.send_rejection_email(cand, jobrow) is True
    (to1, subj1, body1), (to2, subj2, body2) = sent
    assert to1 == to2 == "ann@example.com"
    assert "Data Analyst" in subj1 + body1 and "Data Analyst" in subj2 + body2
    assert "salary" not in body1.lower()  # congratulations, not an offer letter


def test_build_initial_state_contains_round_id(db, make_job, make_candidate):
    job = make_job()
    cand = make_candidate(job["job_id"], name="Ann")
    state = agent.build_initial_state(cand, db.get(models.Job, job["job_id"]), 42)
    assert state["candidate_round_id"] == 42
    assert state["candidate_id"] == cand.candidate_id
    assert state["job_id"] == job["job_id"]
    assert "Ann" in state["messages"][0].content


def test_pending_interview_stores_candidate_round_id_and_round_name(db, make_job, make_candidate):
    job = make_job(rounds=[{"round_type": "technical_interview"}])
    cand = make_candidate(job["job_id"], name="Ann")
    cr = rounds.begin_pipeline(db, cand)
    state = agent.build_initial_state(cand, db.get(models.Job, job["job_id"]), cr.candidate_round_id)
    msg = agent.call_create_pending_interview(
        state, {"start_time": "2026-12-30T10:00:00+00:00", "end_time": "2026-12-30T11:00:00+00:00"}
    )
    assert json.loads(msg.content)["success"] is True
    pi = db.query(models.PendingInterview).one()
    assert pi.candidate_round_id == cr.candidate_round_id
    assert pi.summary == "Technical Interview with Ann"


def test_propose_interview_runs_agent_with_round_state(db, make_job, make_candidate, monkeypatch):
    job = make_job(rounds=[{"round_type": "hr_interview"}])
    cand = make_candidate(job["job_id"])
    cr = rounds.begin_pipeline(db, cand)
    seen = []

    class FakeAgent:
        def invoke(self, state):
            seen.append(state)

    monkeypatch.setattr(agent, "app", FakeAgent())
    round_actions.propose_interview(cr.candidate_round_id)
    assert seen[0]["candidate_round_id"] == cr.candidate_round_id
