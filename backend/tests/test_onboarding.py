from datetime import timedelta

import pytest

from app import automation, models, onboarding
from app.config import settings

DETAILS = {
    "onboarding_location": "Tower B, 3rd floor, Cyber City, Gurugram",
    "reporting_time": "10:00 AM",
    "contact_name": "Priya Sharma",
    "contact_email": "priya@example.com",
    "contact_phone": "+91 98765 43210",
}


def _job_with_details(client, **overrides):
    body = {"title": "Backend Dev", "description_text": "A job description", **DETAILS, **overrides}
    r = client.post("/jobs", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _finalist(db, job_id, email="ann@example.com"):
    c = models.Candidate(job_id=job_id, name="Ann", email=email, fit_score=0.9,
                         resume_raw_text="resume", pipeline_status="final_approval")
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def _selected(client, db, job_id, email="ann@example.com"):
    c = _finalist(db, job_id, email)
    r = client.post(f"/candidates/{c.candidate_id}/final-decision", json={"decision": "select"})
    assert r.status_code == 200, r.text
    ob = client.get("/onboardings").json()
    return c, [o for o in ob if o["candidate_id"] == c.candidate_id][0]


def _day(n):
    return (onboarding.today_ist() + timedelta(days=n)).isoformat()


def test_job_joining_details_round_trip(client):
    job = _job_with_details(client, contact_email="")
    jd = job["joining_details"]
    assert jd["onboarding_location"] == DETAILS["onboarding_location"]
    assert jd["reporting_time"] == "10:00 AM"
    assert jd["contact_name"] == "Priya Sharma" and jd["contact_email"] is None
    assert client.get(f"/jobs/{job['job_id']}/joining-details").json()["contact_phone"] == "+91 98765 43210"

    r = client.put(f"/jobs/{job['job_id']}/joining-details", json={"reporting_time": "9:30 AM"})
    assert r.status_code == 200 and r.json()["reporting_time"] == "9:30 AM"
    assert r.json()["onboarding_location"] is None  # PUT replaces the whole set


def test_public_job_endpoints_hide_contact_details(client, as_user):
    job = _job_with_details(client)
    anon = as_user(None)
    public = anon.get(f"/jobs/{job['job_id']}").json()
    assert "contact_phone" not in str(public) and "joining_details" not in public
    assert anon.get(f"/jobs/{job['job_id']}/joining-details").status_code == 401


def test_selection_email_contains_joining_details(client, db, sent):
    job = _job_with_details(client)
    c, _ = _selected(client, db, job["job_id"])
    to, subject, body = [m for m in sent if m[1].startswith("Congratulations")][0]
    assert to == "ann@example.com"
    for text in ("Tower B, 3rd floor", "10:00 AM", "Priya Sharma", "+91 98765 43210",
                 f"{settings.FRONTEND_URL.rstrip('/')}/candidate", "New Hire"):
        assert text in body


def test_selection_email_without_details_says_hr_will_share(client, db, sent, make_job):
    job = make_job()
    _selected(client, db, job["job_id"])
    body = [m for m in sent if m[1].startswith("Congratulations")][0][2]
    assert "HR will share" in body


def test_select_creates_onboarding(client, db):
    job = _job_with_details(client)
    c, ob = _selected(client, db, job["job_id"])
    assert ob["status"] == "offer_sent" and ob["candidate_name"] == "Ann"
    assert ob["job_title"] == "Backend Dev" and ob["candidate_email"] == "ann@example.com"
    assert ob["joining_details"]["reporting_time"] == "10:00 AM"
    assert ob["documents"] == [] and ob["joining_date"] is None
    again = onboarding.start(db, c.candidate_id)  # idempotent
    assert again.onboarding_id == ob["onboarding_id"]
    assert db.query(models.Onboarding).count() == 1


def test_accept_sets_joining_date_and_emails_hr(client, db, sent, as_user):
    job = _job_with_details(client)
    _, ob = _selected(client, db, job["job_id"])
    sent.clear()
    me = as_user("candidate", "ann@example.com")
    r = me.post(f"/onboardings/{ob['onboarding_id']}/accept", json={"joining_date": _day(7)})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "offer_accepted" and r.json()["joining_date"] == _day(7)
    assert any(to == settings.HR_EMAIL and "accepted" in subj.lower() for to, subj, _ in sent)
    confirm = [b for to, s, b in sent if to == "ann@example.com"]
    assert confirm and _day(7) in confirm[0] and "Priya Sharma" in confirm[0] and "Tower B" in confirm[0]
    again = me.post(f"/onboardings/{ob['onboarding_id']}/accept", json={"joining_date": _day(8)})
    assert again.status_code == 409


@pytest.mark.parametrize("days,status", [(0, 422), (91, 422), (-3, 422), (1, 200), (90, 200)])
def test_joining_date_rules(client, db, as_user, days, status):
    job = _job_with_details(client)
    _, ob = _selected(client, db, job["job_id"])
    r = as_user("candidate", "ann@example.com").post(
        f"/onboardings/{ob['onboarding_id']}/accept", json={"joining_date": _day(days)})
    assert r.status_code == status, r.text


def test_decline(client, db, sent, as_user):
    job = _job_with_details(client)
    _, ob = _selected(client, db, job["job_id"])
    sent.clear()
    me = as_user("candidate", "ann@example.com")
    r = me.post(f"/onboardings/{ob['onboarding_id']}/decline", json={"reason": "Accepted another offer"})
    assert r.status_code == 200 and r.json()["status"] == "offer_declined"
    assert r.json()["decline_reason"] == "Accepted another offer"
    assert any(to == settings.HR_EMAIL and "declined" in subj.lower() for to, subj, _ in sent)
    assert me.post(f"/onboardings/{ob['onboarding_id']}/accept", json={"joining_date": _day(5)}).status_code == 409
    assert me.put(f"/onboardings/{ob['onboarding_id']}/details", json={"phone": "1"}).status_code == 409


def test_other_candidate_gets_403(client, db, as_user):
    job = _job_with_details(client)
    _, ob = _selected(client, db, job["job_id"])
    other = as_user("candidate", "other@example.com")
    oid = ob["onboarding_id"]
    assert other.post(f"/onboardings/{oid}/accept", json={"joining_date": _day(5)}).status_code == 403
    assert other.post(f"/onboardings/{oid}/decline", json={}).status_code == 403
    assert other.put(f"/onboardings/{oid}/details", json={"phone": "1"}).status_code == 403
    assert other.get("/my-onboarding").json() == []
    assert other.get("/onboardings").status_code == 403
    assert other.get(f"/onboardings/{oid}").status_code == 403
    assert other.post("/onboardings/9999/accept", json={"joining_date": _day(5)}).status_code == 404


def test_details_update(client, db, as_user):
    job = _job_with_details(client)
    _, ob = _selected(client, db, job["job_id"])
    me = as_user("candidate", "ann@example.com")
    me.post(f"/onboardings/{ob['onboarding_id']}/accept", json={"joining_date": _day(3)})
    details = {"phone": "+91 90000 00000", "address": "12 MG Road, Pune",
               "emergency_name": "Ravi", "emergency_phone": "+91 91111 11111"}
    r = me.put(f"/onboardings/{ob['onboarding_id']}/details", json=details)
    assert r.status_code == 200, r.text
    mine = me.get("/my-onboarding").json()
    assert len(mine) == 1 and {k: mine[0][k] for k in details} == details


def test_send_once_records_only_successful_sends(db, sent, email_ok):
    email_ok["value"] = False
    assert automation.send_once(db, "k1", "a@example.com", "S", "B") is False
    email_ok["value"] = True
    assert automation.send_once(db, "k1", "a@example.com", "S", "B") is True
    assert automation.send_once(db, "k1", "a@example.com", "S", "B") is False
    assert len(sent) == 2 and db.query(models.AutomationLog).count() == 1


def test_my_onboarding_email_match_is_exact(client, db, as_user):
    job = _job_with_details(client)
    _selected(client, db, job["job_id"], email="axb@example.com")
    assert as_user("candidate", "a_b@example.com").get("/my-onboarding").json() == []
    assert len(as_user("candidate", "AXB@example.com".lower()).get("/my-onboarding").json()) == 1
