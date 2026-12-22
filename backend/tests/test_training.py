import json

from app import models, training


def _hired(db, make_job, make_candidate, status="selected"):
    job = make_job()
    c = make_candidate(job["job_id"])
    c.pipeline_status = status
    db.commit()
    return job, c


PERSONALISED = json.dumps({
    "training_path": "personalised",
    "skill_gaps": [{"skill": "Kubernetes", "priority": "high", "reason": "required, not in resume"}],
    "recommended_modules": [{"title": "K8s basics", "skill": "Kubernetes", "duration_days": 5, "type": "course"}],
    "total_duration_days": 999,
    "summary": "Needs Kubernetes.",
})


def test_validate_accepts_fenced_json_and_recomputes_total():
    out = training.validate_analysis("```json\n" + PERSONALISED + "\n```")
    assert out["training_path"] == "personalised"
    assert out["modules"][0]["duration_days"] == 5


def test_validate_rejects_garbage():
    for bad in ["not json", "[]", json.dumps({"training_path": "weird"})]:
        try:
            training.validate_analysis(bad)
        except training.InvalidAnalysis:
            continue
        raise AssertionError(f"accepted {bad!r}")


def test_personalised_without_gaps_becomes_general():
    raw = json.dumps({"training_path": "personalised", "skill_gaps": [], "recommended_modules": [], "summary": "ok"})
    assert training.validate_analysis(raw)["training_path"] == "general"


def test_plan_personalised_includes_onboarding_and_gap_modules(db, make_job, make_candidate, monkeypatch):
    _, c = _hired(db, make_job, make_candidate)
    monkeypatch.setattr(training, "call_llm", lambda system, user: PERSONALISED)
    plan = training.create_plan(db, c.candidate_id)
    assert plan.path == "personalised" and plan.status == "pending_approval"
    cats = [m["category"] for m in plan.modules]
    assert cats.count("onboarding") == 5 and cats.count("gap") == 1
    assert plan.total_duration_days == 5 + 5


def test_llm_failure_falls_back_to_general(db, make_job, make_candidate, monkeypatch):
    _, c = _hired(db, make_job, make_candidate)

    def boom(system, user):
        raise RuntimeError("gemini down")

    monkeypatch.setattr(training, "call_llm", boom)
    plan = training.create_plan(db, c.candidate_id)
    assert plan.path == "general" and plan.skill_gaps == [] and len(plan.modules) == 5


def test_create_plan_is_idempotent_and_only_for_hired(db, make_job, make_candidate, monkeypatch):
    _, c = _hired(db, make_job, make_candidate)
    monkeypatch.setattr(training, "call_llm", lambda s, u: PERSONALISED)
    a = training.create_plan(db, c.candidate_id)
    b = training.create_plan(db, c.candidate_id)
    assert a.plan_id == b.plan_id
    job2, c2 = _hired(db, make_job, make_candidate, status="in_round")
    assert training.create_plan(db, c2.candidate_id) is None


def test_final_select_creates_plan(client, db, make_job, make_candidate, monkeypatch):
    job, c = _hired(db, make_job, make_candidate, status="final_approval")
    monkeypatch.setattr(training, "call_llm", lambda s, u: PERSONALISED)
    r = client.post(f"/candidates/{c.candidate_id}/final-decision", json={"decision": "select"})
    assert r.status_code == 200
    plans = client.get("/training-plans").json()
    assert len(plans) == 1 and plans[0]["candidate_name"] == "Ann" and plans[0]["path"] == "personalised"


def test_edit_approve_and_lock(client, db, make_job, make_candidate, monkeypatch):
    _, c = _hired(db, make_job, make_candidate)
    monkeypatch.setattr(training, "call_llm", lambda s, u: PERSONALISED)
    pid = training.create_plan(db, c.candidate_id).plan_id
    plan = client.get(f"/training-plans/{pid}").json()
    kept = [m for m in plan["modules"] if m["title"] != "K8s basics"]
    kept.append({"title": "Docker lab", "skill": "Docker", "duration_days": 3, "type": "project", "category": "gap"})
    r = client.put(f"/training-plans/{pid}", json={"modules": kept})
    assert r.status_code == 200 and r.json()["total_duration_days"] == 5 + 3
    r = client.post(f"/training-plans/{pid}/approve", json={"approved_by": "hr@example.com"})
    body = r.json()
    assert body["status"] == "approved" and body["approved_by"] == "hr@example.com" and body["approved_at"]
    assert client.put(f"/training-plans/{pid}", json={"modules": kept}).status_code == 409
    assert client.post(f"/training-plans/{pid}/approve", json={}).status_code == 409
    assert client.post(f"/training-plans/{pid}/switch-general").status_code == 409


def test_switch_to_general_drops_gap_modules(client, db, make_job, make_candidate, monkeypatch):
    _, c = _hired(db, make_job, make_candidate)
    monkeypatch.setattr(training, "call_llm", lambda s, u: PERSONALISED)
    pid = training.create_plan(db, c.candidate_id).plan_id
    r = client.post(f"/training-plans/{pid}/switch-general").json()
    assert r["path"] == "general" and r["skill_gaps"] == [] and len(r["modules"]) == 5


def test_progress_requires_approval_then_advances(client, db, make_job, make_candidate, monkeypatch):
    _, c = _hired(db, make_job, make_candidate)
    monkeypatch.setattr(training, "call_llm", lambda s, u: PERSONALISED)
    pid = training.create_plan(db, c.candidate_id).plan_id
    assert client.post(f"/training-plans/{pid}/progress").status_code == 409
    client.post(f"/training-plans/{pid}/approve", json={})
    assert client.post(f"/training-plans/{pid}/progress").json()["status"] == "in_progress"
    assert client.post(f"/training-plans/{pid}/progress").json()["status"] == "completed"
    assert client.post(f"/training-plans/{pid}/progress").status_code == 409


def test_seed_demo_makes_one_of_each_and_is_idempotent(client):
    assert client.post("/training-plans/seed-demo").status_code == 200
    client.post("/training-plans/seed-demo")
    plans = client.get("/training-plans").json()
    assert sorted(p["path"] for p in plans) == ["general", "personalised"]
    assert all(p["status"] == "pending_approval" for p in plans)
