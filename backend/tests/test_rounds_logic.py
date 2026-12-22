from types import SimpleNamespace

import pytest

from app import models, rounds, round_actions


@pytest.fixture
def actions(monkeypatch):
    calls = {"invites": [], "rejections": [], "selections": []}
    state = {"ok": True}

    def invite(db, cr):
        calls["invites"].append(cr.candidate_round_id)
        return state["ok"]

    def reject(candidate, job):
        calls["rejections"].append(candidate.candidate_id)
        return state["ok"]

    def select(candidate, job):
        calls["selections"].append(candidate.candidate_id)
        return state["ok"]

    monkeypatch.setattr(round_actions, "send_exam_invite", invite)
    monkeypatch.setattr(round_actions, "send_rejection_email", reject)
    monkeypatch.setattr(round_actions, "send_selection_email", select)
    return SimpleNamespace(calls=calls, state=state)


def _set_status(db, cr, status):
    cr.status = status
    db.commit()


def test_begin_pipeline_above_threshold_creates_round_one(db, make_job, make_candidate):
    job = make_job()
    cand = make_candidate(job["job_id"], fit=0.9)
    cr = rounds.begin_pipeline(db, cand)
    assert cr.status == "pending_approval"
    assert cr.job_round.position == 1
    assert cand.pipeline_status == "in_round"


def test_begin_pipeline_below_threshold_is_screened_out(db, make_job, make_candidate):
    job = make_job()
    cand = make_candidate(job["job_id"], fit=0.5)
    assert rounds.begin_pipeline(db, cand) is None
    assert cand.pipeline_status == "screened_out"
    assert db.query(models.CandidateRound).count() == 0


def test_start_round_only_for_pending_exam_rounds(db, actions, make_job, make_candidate):
    job = make_job(rounds=[{"round_type": "technical_interview"}, {"round_type": "exam"}])
    cand = make_candidate(job["job_id"])
    cr = rounds.begin_pipeline(db, cand)
    with pytest.raises(rounds.InvalidTransition):  # interview round: Pending Approvals handles it
        rounds.start_round(db, cr.candidate_round_id)
    job2 = make_job(rounds=[{"round_type": "exam"}])
    cr2 = rounds.begin_pipeline(db, make_candidate(job2["job_id"], email="b@example.com"))
    rounds.start_round(db, cr2.candidate_round_id)
    assert cr2.status == "scheduled"
    assert actions.calls["invites"] == [cr2.candidate_round_id]
    with pytest.raises(rounds.InvalidTransition):  # already started
        rounds.start_round(db, cr2.candidate_round_id)


def test_pass_exam_round_starts_next_and_interview_waits(db, actions, make_job, make_candidate):
    job = make_job()
    cand = make_candidate(job["job_id"])
    cr = rounds.begin_pipeline(db, cand)
    rounds.start_round(db, cr.candidate_round_id)
    _set_status(db, cr, "awaiting_decision")  # candidate submitted the exam
    result = rounds.decide_round(db, cr.candidate_round_id, "pass", "good")
    assert result.candidate_round.status == "passed"
    assert result.candidate_round.decision_notes == "good"
    assert result.next_round.job_round.position == 2
    assert result.next_round.status == "pending_approval"
    assert actions.calls["invites"] == [cr.candidate_round_id]  # none for the interview round
    assert result.pipeline_status == "in_round"


def test_pass_into_exam_round_sends_invite_immediately(db, actions, make_job, make_candidate):
    job = make_job(rounds=[{"round_type": "hr_interview"}, {"round_type": "exam"}])
    cr = rounds.begin_pipeline(db, make_candidate(job["job_id"]))
    _set_status(db, cr, "scheduled")
    result = rounds.decide_round(db, cr.candidate_round_id, "pass", None)
    assert result.next_round.status == "scheduled"
    assert actions.calls["invites"] == [result.next_round.candidate_round_id]
    assert result.email_sent is True


def test_pass_last_round_goes_to_final_approval(db, actions, make_job, make_candidate):
    job = make_job(rounds=[{"round_type": "hr_interview"}])
    cand = make_candidate(job["job_id"])
    cr = rounds.begin_pipeline(db, cand)
    _set_status(db, cr, "scheduled")
    result = rounds.decide_round(db, cr.candidate_round_id, "pass", None)
    assert result.next_round is None
    assert result.pipeline_status == "final_approval"
    assert cand.pipeline_status == "final_approval"


def test_fail_rejects_and_emails_once(db, actions, make_job, make_candidate):
    job = make_job()
    cand = make_candidate(job["job_id"])
    cr = rounds.begin_pipeline(db, cand)
    _set_status(db, cr, "awaiting_decision")
    result = rounds.decide_round(db, cr.candidate_round_id, "fail", "weak")
    assert result.candidate_round.status == "failed"
    assert result.pipeline_status == "rejected"
    assert actions.calls["rejections"] == [cand.candidate_id]


def test_decide_twice_raises(db, actions, make_job, make_candidate):
    job = make_job()
    cr = rounds.begin_pipeline(db, make_candidate(job["job_id"]))
    _set_status(db, cr, "awaiting_decision")
    rounds.decide_round(db, cr.candidate_round_id, "pass", None)
    with pytest.raises(rounds.InvalidTransition):
        rounds.decide_round(db, cr.candidate_round_id, "pass", None)
    assert db.query(models.CandidateRound).count() == 2  # round 1 and round 2 only
    assert actions.calls["rejections"] == []


def test_cannot_decide_exam_round_before_submission(db, actions, make_job, make_candidate):
    job = make_job()
    cr = rounds.begin_pipeline(db, make_candidate(job["job_id"]))
    rounds.start_round(db, cr.candidate_round_id)  # status scheduled, exam not submitted
    with pytest.raises(rounds.InvalidTransition):
        rounds.decide_round(db, cr.candidate_round_id, "pass", None)


@pytest.mark.parametrize("decision,expected,key", [("select", "selected", "selections"), ("reject", "rejected", "rejections")])
def test_final_decision(db, actions, make_job, make_candidate, decision, expected, key):
    job = make_job(rounds=[{"round_type": "hr_interview"}])
    cand = make_candidate(job["job_id"])
    cr = rounds.begin_pipeline(db, cand)
    _set_status(db, cr, "scheduled")
    rounds.decide_round(db, cr.candidate_round_id, "pass", None)
    result = rounds.final_decision(db, cand.candidate_id, decision, "notes")
    assert result.candidate.pipeline_status == expected
    assert result.candidate.final_notes == "notes"
    assert result.email_sent is True
    assert actions.calls[key] == [cand.candidate_id]
    with pytest.raises(rounds.InvalidTransition):  # double click
        rounds.final_decision(db, cand.candidate_id, decision, None)
    assert actions.calls[key] == [cand.candidate_id]


def test_final_decision_requires_final_approval_state(db, actions, make_job, make_candidate):
    job = make_job()
    cand = make_candidate(job["job_id"])
    rounds.begin_pipeline(db, cand)  # in_round
    with pytest.raises(rounds.InvalidTransition):
        rounds.final_decision(db, cand.candidate_id, "select", None)


def test_email_failure_does_not_roll_back(db, actions, make_job, make_candidate):
    actions.state["ok"] = False
    job = make_job()
    cand = make_candidate(job["job_id"])
    cr = rounds.begin_pipeline(db, cand)
    _set_status(db, cr, "awaiting_decision")
    result = rounds.decide_round(db, cr.candidate_round_id, "fail", None)
    assert result.email_sent is False
    db.expire_all()
    assert db.get(models.Candidate, cand.candidate_id).pipeline_status == "rejected"
