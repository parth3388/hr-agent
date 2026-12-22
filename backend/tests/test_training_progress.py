from app import models
from app.config import settings
from tests.test_onboarding import _day, _job_with_details, _selected


def _hire_with_plan(client, db, as_user, approve=True):
    job = _job_with_details(client)
    _, ob = _selected(client, db, job["job_id"])  # selection builds the training plan (stub AI: general path)
    oid = ob["onboarding_id"]
    as_user("candidate", "ann@example.com").post(f"/onboardings/{oid}/accept", json={"joining_date": _day(4)})
    plan = db.query(models.TrainingPlan).one()
    if approve:
        hr = as_user("hr_admin", "hr@example.com")
        assert hr.post(f"/training-plans/{plan.plan_id}/approve", json={}).status_code == 200
    return oid, plan.plan_id, len(plan.modules)


def _tick(c, oid, i):
    return c.post(f"/onboardings/{oid}/training/{i}/toggle")


def test_tick_requires_approved_plan(client, db, as_user):
    oid, _, n = _hire_with_plan(client, db, as_user, approve=False)
    assert n > 1
    me = as_user("candidate", "ann@example.com")
    assert _tick(me, oid, 0).status_code == 409
    assert as_user("candidate", "other@example.com").post(f"/onboardings/{oid}/training/0/toggle").status_code == 403


def test_tick_without_plan_is_409(client, db, as_user):
    job = _job_with_details(client)
    _, ob = _selected(client, db, job["job_id"])
    db.query(models.TrainingPlan).delete()
    db.commit()
    assert _tick(as_user("candidate", "ann@example.com"), ob["onboarding_id"], 0).status_code == 409


def test_tick_bad_index(client, db, as_user):
    oid, _, n = _hire_with_plan(client, db, as_user)
    me = as_user("candidate", "ann@example.com")
    assert _tick(me, oid, n).status_code == 404
    assert _tick(me, oid, -1).status_code == 404


def test_first_tick_starts_training_and_flags_done(client, db, as_user):
    oid, plan_id, n = _hire_with_plan(client, db, as_user)
    me = as_user("candidate", "ann@example.com")
    r = _tick(me, oid, 1)
    assert r.status_code == 200, r.text
    training = r.json()["training"]
    assert training["status"] == "in_progress" and training["done"] == 1 and training["total"] == n
    assert [m["done"] for m in training["modules"]][:2] == [False, True]
    assert me.get("/my-onboarding").json()[0]["training"]["completed_modules"] == [1]


def test_untick(client, db, as_user):
    oid, _, _ = _hire_with_plan(client, db, as_user)
    me = as_user("candidate", "ann@example.com")
    _tick(me, oid, 0)
    r = _tick(me, oid, 0)
    assert r.json()["training"]["done"] == 0 and r.json()["training"]["status"] == "in_progress"


def test_all_ticked_completes_and_emails_hr_once(client, db, as_user, sent):
    oid, plan_id, n = _hire_with_plan(client, db, as_user)
    me = as_user("candidate", "ann@example.com")
    sent.clear()
    for i in range(n):
        r = _tick(me, oid, i)
    body = r.json()
    assert body["training"]["status"] == "completed" and body["status"] == "completed"
    assert body["completed_at"] is not None
    hr_mails = [s for to, s, _ in sent if to == settings.HR_EMAIL]
    assert len(hr_mails) == 1 and "completed" in hr_mails[0].lower()
    assert _tick(me, oid, 0).status_code == 409  # a completed plan is final
    assert len([1 for to, _, _ in sent if to == settings.HR_EMAIL]) == 1
