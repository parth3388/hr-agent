import json
import pathlib

import pytest

from app import models, round_actions, scoring

PDF = (pathlib.Path(__file__).resolve().parents[2] / "testdata" / "sample_resume.pdf").read_bytes()


@pytest.fixture
def proposals(monkeypatch):
    calls = []
    monkeypatch.setattr(round_actions, "propose_interview", lambda crid: calls.append(crid))
    return calls


def _apply(client, job_id, email="rahul@example.com"):
    r = client.post(f"/jobs/{job_id}/candidates", data={"name": "Rahul", "email": email},
                    files={"resume": ("r.pdf", PDF, "application/pdf")})
    assert r.status_code == 201, r.text
    return r.json()


def _exam_round_submitted(client, db, make_job, rounds=None):
    job = make_job(rounds=rounds or [{"round_type": "exam", "pass_percent": 70},
                                     {"round_type": "hr_interview", "pass_percent": 50}])
    cand = _apply(client, job["job_id"])
    crid = client.get("/pending-round-starts").json()[0]["candidate_round_id"]
    assert client.post(f"/candidate-rounds/{crid}/start").status_code == 200
    token = db.query(models.CandidateExam).one().access_token
    assert client.post(f"/exam/{token}/submit", json={"answers": {"1": "a"}}).status_code == 200
    db.expire_all()
    return job, cand, crid


def test_pass_percent_validation(client, make_job):
    for bad in (0, 101):
        r = client.post("/jobs", json={"title": "J", "description_text": "d",
                                       "rounds": [{"round_type": "exam", "pass_percent": bad}]})
        assert r.status_code == 422
    job = make_job(rounds=[{"round_type": "exam"}])
    assert job["rounds"][0]["pass_percent"] == 60


def test_exam_submit_auto_passes_and_starts_next_round(client, db, make_job, exam_tool, ai_score, proposals, sent):
    ai_score(80)
    job, cand, crid = _exam_round_submitted(client, db, make_job)
    cr = db.get(models.CandidateRound, crid)
    assert cr.status == "passed" and cr.score == 80
    exam = db.query(models.CandidateExam).one()
    assert exam.ai_status == "scored" and exam.ai_score == 80 and exam.ai_summary == "scored 80"
    nxt = [r for r in client.get(f"/candidates/{cand['candidate_id']}/rounds").json() if r["position"] == 2][0]
    assert nxt["status"] == "pending_approval" and proposals == [nxt["candidate_round_id"]]


def test_exam_below_pass_percent_auto_fails_with_rejection_email(client, db, make_job, exam_tool, ai_score, sent):
    ai_score(69)
    job, cand, crid = _exam_round_submitted(client, db, make_job)
    assert db.get(models.CandidateRound, crid).status == "failed"
    assert db.get(models.Candidate, cand["candidate_id"]).pipeline_status == "rejected"
    assert any(to == "rahul@example.com" and subj.startswith("Update on your application")
               for to, subj, _ in sent[1:])  # sent[0] is the exam invite


def test_scoring_failure_leaves_round_for_hr(client, db, make_job, exam_tool, sent):
    job, cand, crid = _exam_round_submitted(client, db, make_job)  # default stub: scoring unavailable
    assert db.get(models.CandidateRound, crid).status == "awaiting_decision"
    assert db.query(models.CandidateExam).one().ai_status == "failed"
    items = client.get("/round-decisions").json()
    assert [(i["candidate_round_id"], i["ai_status"], i["pass_percent"]) for i in items] == [(crid, "failed", 70)]
    assert len(sent) == 1  # only the exam invite


def test_scoring_garbage_counts_as_failure(client, db, make_job, exam_tool, monkeypatch):
    monkeypatch.setattr(scoring, "call_llm", lambda s, u: "I think it was fine")
    job, cand, crid = _exam_round_submitted(client, db, make_job)
    assert db.query(models.CandidateExam).one().ai_status == "failed"


def test_rescore_after_failure(client, db, make_job, exam_tool, ai_score, proposals):
    job, cand, crid = _exam_round_submitted(client, db, make_job)
    ai_score(90)
    r = client.post(f"/candidate-rounds/{crid}/rescore")
    assert r.status_code == 200
    db.expire_all()
    assert db.get(models.CandidateRound, crid).status == "passed"
    assert client.post(f"/candidate-rounds/{crid}/rescore").status_code == 409  # already decided


def test_interview_score_decides(client, db, make_job, proposals, sent):
    job = make_job(rounds=[{"round_type": "technical_interview", "pass_percent": 65}])
    cand = _apply(client, job["job_id"])
    cr = db.query(models.CandidateRound).one()
    cr.status = "scheduled"
    db.commit()
    r = client.post(f"/candidate-rounds/{cr.candidate_round_id}/score", json={"score": 65, "notes": "solid"})
    body = r.json()
    assert r.status_code == 200 and body["candidate_round"]["status"] == "passed"
    assert body["pipeline_status"] == "final_approval"
    db.expire_all()
    assert db.get(models.CandidateRound, cr.candidate_round_id).score == 65


def test_interview_score_below_fails(client, db, make_job, proposals, sent):
    job = make_job(rounds=[{"round_type": "technical_interview", "pass_percent": 65}])
    _apply(client, job["job_id"])
    cr = db.query(models.CandidateRound).one()
    cr.status = "scheduled"
    db.commit()
    body = client.post(f"/candidate-rounds/{cr.candidate_round_id}/score", json={"score": 64}).json()
    assert body["candidate_round"]["status"] == "failed" and body["pipeline_status"] == "rejected"


def test_score_on_exam_round_is_409(client, db, make_job, exam_tool):
    job, cand, crid = _exam_round_submitted(client, db, make_job)
    assert client.post(f"/candidate-rounds/{crid}/score", json={"score": 90}).status_code == 409


def test_double_score_is_409(client, db, make_job, proposals):
    job = make_job(rounds=[{"round_type": "hr_interview"}, {"round_type": "hr_interview"}])
    _apply(client, job["job_id"])
    cr = db.query(models.CandidateRound).one()
    cr.status = "scheduled"
    db.commit()
    assert client.post(f"/candidate-rounds/{cr.candidate_round_id}/score", json={"score": 90}).status_code == 200
    assert client.post(f"/candidate-rounds/{cr.candidate_round_id}/score", json={"score": 90}).status_code == 409
    assert db.query(models.CandidateRound).count() == 2


def test_score_out_of_range_is_422(client):
    assert client.post("/candidate-rounds/1/score", json={"score": 101}).status_code == 422


def test_score_exam_sends_each_answer_with_its_question(monkeypatch):
    """The exam page sends answers as question_0, question_1, ... (0-based)."""
    from app import scoring

    seen = {}

    def fake_llm(system, user):
        seen["prompt"] = user
        return json.dumps({"score": 70, "summary": "ok"})

    monkeypatch.setattr(scoring, "call_llm", fake_llm)
    questions = {"questions": [
        {"question_text": "What is FastAPI?", "question_type": "short-answer"},
        {"question_text": "Pick a database", "question_type": "multiple-choice", "options": ["Postgres", "Excel"]},
    ]}
    assert scoring.score_exam(questions, {"question_0": "A Python web framework", "question_1": "Postgres"}) == (70, "ok")
    prompt = seen["prompt"]
    assert "(no answer)" not in prompt
    assert prompt.index("What is FastAPI?") < prompt.index("A Python web framework") < prompt.index("Pick a database")
    assert prompt.index("Pick a database") < prompt.index("Postgres, Excel") < prompt.rindex("Postgres")


def test_score_exam_marks_unanswered_questions(monkeypatch):
    from app import scoring

    seen = {}
    monkeypatch.setattr(scoring, "call_llm", lambda s, u: seen.setdefault("p", u) and json.dumps({"score": 10, "summary": ""}))
    scoring.score_exam({"questions": [{"question_text": "Q1"}, {"question_text": "Q2"}]}, {"question_0": "only one"})
    assert seen["p"].count("(no answer)") == 1
