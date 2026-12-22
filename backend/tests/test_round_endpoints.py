import pathlib

import pytest

from app import crud, models, round_actions

PDF = (pathlib.Path(__file__).resolve().parents[2] / "testdata" / "sample_resume.pdf").read_bytes()


@pytest.fixture
def proposals(monkeypatch):
    calls = []
    monkeypatch.setattr(round_actions, "propose_interview", lambda candidate_round_id: calls.append(candidate_round_id))
    return calls


@pytest.fixture
def upload(client):
    def _upload(job_id, name="Rahul", email="rahul@example.com"):
        r = client.post(
            f"/jobs/{job_id}/candidates",
            data={"name": name, "email": email},
            files={"resume": ("r.pdf", PDF, "application/pdf")},
        )
        assert r.status_code == 201, r.text
        return r.json()

    return _upload


def _only_round_id(client, kind="/pending-round-starts"):
    items = client.get(kind).json()
    assert len(items) == 1, items
    return items[0]["candidate_round_id"]


def test_upload_above_threshold_creates_round_one_pending_start(client, make_job, upload, sent, proposals):
    job = make_job()
    cand = upload(job["job_id"])
    items = client.get("/pending-round-starts").json()
    assert [(i["candidate_id"], i["round_name"], i["status"]) for i in items] == [
        (cand["candidate_id"], "Online Exam", "pending_approval")
    ]
    assert items[0]["candidate_name"] == "Rahul" and items[0]["job_title"] == "J"
    assert sent == [] and proposals == []  # nothing happens without HR


def test_upload_below_threshold_is_screened_out(client, make_job, upload, monkeypatch):
    job = make_job()
    monkeypatch.setattr(crud, "_create_embedding", lambda t: [0.0, 1.0] + [0.0] * 766)
    upload(job["job_id"], email="low@example.com")
    assert client.get("/pending-round-starts").json() == []
    app_row = client.get("/my-applications/low@example.com").json()[0]
    assert app_row["pipeline_status"] == "screened_out"


def test_upload_interview_first_round_asks_agent_for_a_slot(client, make_job, upload, proposals):
    job = make_job(rounds=[{"round_type": "technical_interview"}])
    upload(job["job_id"])
    assert client.get("/pending-round-starts").json() == []  # interviews use /pending-interviews
    assert len(proposals) == 1


def test_start_exam_round_emails_candidate(client, make_job, upload, exam_tool, sent):
    job = make_job()
    upload(job["job_id"], email="rahul@example.com")
    crid = _only_round_id(client)
    r = client.post(f"/candidate-rounds/{crid}/start")
    assert r.status_code == 200 and r.json()["status"] == "scheduled"
    assert [m[0] for m in sent] == ["rahul@example.com"]
    assert client.get("/pending-round-starts").json() == []


def test_start_failure_returns_502_and_round_unchanged(client, db, make_job, upload, exam_tool, sent):
    exam_tool["fail"] = True
    job = make_job()
    upload(job["job_id"])
    crid = _only_round_id(client)
    r = client.post(f"/candidate-rounds/{crid}/start")
    assert r.status_code == 502 and "quota" in r.json()["detail"]
    db.expire_all()
    assert db.get(models.CandidateRound, crid).status == "pending_approval"
    assert sent == []


def test_unknown_round_is_404(client):
    assert client.post("/candidate-rounds/999/start").status_code == 404
    assert client.post("/candidate-rounds/999/decision", json={"decision": "pass"}).status_code == 404


def _submit_exam(client, db):
    token = db.query(models.CandidateExam).one().access_token
    assert client.post(f"/exam/{token}/submit", json={"answers": {"1": "a"}}).status_code == 200


def test_full_default_flow(client, db, make_job, upload, exam_tool, sent, proposals):
    job = make_job()
    cand = upload(job["job_id"], email="rahul@example.com")
    cid = cand["candidate_id"]
    crid = _only_round_id(client)
    client.post(f"/candidate-rounds/{crid}/start")
    _submit_exam(client, db)

    items = client.get("/round-decisions").json()
    assert [i["candidate_round_id"] for i in items] == [crid]

    r = client.post(f"/candidate-rounds/{crid}/decision", json={"decision": "pass", "notes": "ok"})
    body = r.json()
    assert r.status_code == 200 and body["next_round"]["round_name"] == "Technical Interview"
    assert body["next_round"]["status"] == "pending_approval" and body["pipeline_status"] == "in_round"
    assert proposals == [body["next_round"]["candidate_round_id"]]

    for expected_next in ("HR Interview", None):  # HR approves the slot, then passes each interview
        db.expire_all()
        cur = db.query(models.CandidateRound).filter_by(status="pending_approval").one()
        cur.status = "scheduled"  # what the approval workflow does
        db.commit()
        body = client.post(f"/candidate-rounds/{cur.candidate_round_id}/decision", json={"decision": "pass"}).json()
        assert (body["next_round"] or {}).get("round_name") == expected_next

    assert body["pipeline_status"] == "final_approval"
    approvals = client.get("/final-approvals").json()
    assert [a["candidate_id"] for a in approvals] == [cid]
    assert len(approvals[0]["rounds"]) == 3
    r = client.post(f"/candidates/{cid}/final-decision", json={"decision": "select", "notes": "great"})
    assert r.json() == {"pipeline_status": "selected", "email_sent": True}
    assert client.get("/final-approvals").json() == []
    assert any("Congratulations" in subject for _, subject, _ in sent)


def test_double_decision_returns_409(client, db, make_job, upload, exam_tool):
    job = make_job()
    cand = upload(job["job_id"])
    crid = _only_round_id(client)
    client.post(f"/candidate-rounds/{crid}/start")
    _submit_exam(client, db)
    assert client.post(f"/candidate-rounds/{crid}/decision", json={"decision": "pass"}).status_code == 200
    assert client.post(f"/candidate-rounds/{crid}/decision", json={"decision": "pass"}).status_code == 409
    assert len(client.get(f"/candidates/{cand['candidate_id']}/rounds").json()) == 2


def test_final_decision_wrong_state_409(client, make_job, upload):
    job = make_job()
    cand = upload(job["job_id"])
    r = client.post(f"/candidates/{cand['candidate_id']}/final-decision", json={"decision": "select"})
    assert r.status_code == 409


def test_my_applications_tracker_and_two_jobs_are_independent(client, make_job, upload, exam_tool):
    j1, j2 = make_job(title="A"), make_job(title="B")
    upload(j1["job_id"], email="same@example.com")
    upload(j2["job_id"], email="same@example.com")
    apps = {a["job"]["title"]: a for a in client.get("/my-applications/same@example.com").json()}
    assert set(apps) == {"A", "B"}
    for a in apps.values():
        assert [s["status"] for s in a["rounds"]] == ["pending_approval", "upcoming", "upcoming"]
        assert (a["current_round"], a["total_rounds"], a["pipeline_status"]) == (1, 3, "in_round")
    first = next(i for i in client.get("/pending-round-starts").json() if i["job_title"] == "A")
    client.post(f"/candidate-rounds/{first['candidate_round_id']}/start")
    apps = {a["job"]["title"]: a for a in client.get("/my-applications/same@example.com").json()}
    assert apps["A"]["rounds"][0]["status"] == "scheduled"
    assert apps["B"]["rounds"][0]["status"] == "pending_approval"


def test_pending_interviews_report_round_name(client, db, make_job, make_candidate):
    job = make_job(rounds=[{"round_type": "hr_interview"}])
    cand = make_candidate(job["job_id"])
    from app import rounds
    cr = rounds.begin_pipeline(db, cand)
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    db.add(models.PendingInterview(candidate_id=cand.candidate_id, job_id=job["job_id"], candidate_round_id=cr.candidate_round_id,
                                   summary="HR Interview with Ann", proposed_start_time=now, proposed_end_time=now + timedelta(hours=1)))
    db.commit()
    items = client.get("/pending-interviews").json()
    assert items[0]["round_name"] == "HR Interview"
