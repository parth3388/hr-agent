import json
from datetime import datetime, timedelta, timezone

import pytest

from app import crud, models, shortlisting
from tests.test_round_endpoints import PDF

NOW = datetime(2027, 1, 10, tzinfo=timezone.utc)


def _repo(name, stars=0, forks=0, days_ago=10, desc="A project", readme="# Project\n" + "Details. " * 60,
          languages=None, fork=False, topics=None, homepage=None):
    return {"name": name, "description": desc, "stargazers_count": stars, "forks_count": forks, "fork": fork,
            "pushed_at": (NOW - timedelta(days=days_ago)).isoformat().replace("+00:00", "Z"),
            "topics": topics or [], "homepage": homepage, "language": "Python",
            "languages": languages or {"Python": 9000, "HTML": 100}, "readme": readme}


STRONG = {
    "username": "devjane",
    "user": {"login": "devjane", "name": "Jane Dev", "bio": "Backend engineer", "blog": "https://jane.dev",
             "company": "Acme", "location": "Pune", "public_repos": 25, "followers": 40, "hireable": True},
    "repos": [_repo("fastapi-shop", stars=120, forks=30, topics=["fastapi"], homepage="https://shop.dev"),
              _repo("pg-tools", stars=40, forks=5, days_ago=40), _repo("ml-notes", stars=3, days_ago=100),
              _repo("dotfiles", days_ago=400, desc=None, readme=""), _repo("forked", stars=999, fork=True)],
}


def test_extract_github_username_from_text_and_links():
    assert shortlisting.find_github_username("Code: https://github.com/octo-cat/my-repo, more text", []) == "octo-cat"
    assert shortlisting.find_github_username("see github.com/features and github.com/orgs/x", []) is None
    assert shortlisting.find_github_username("no link here", ["https://www.github.com/DevJane"]) == "DevJane"
    assert shortlisting.find_github_username("", ["mailto:a@b.com", "https://linkedin.com/in/x"]) is None


def test_pdf_links_never_crash():
    assert shortlisting.pdf_links(b"not a pdf") == []
    assert shortlisting.pdf_links(None) == []
    assert isinstance(shortlisting.pdf_links(PDF), list)


def test_github_score_components_bounded_and_summed(monkeypatch):
    monkeypatch.setattr(shortlisting, "call_llm", lambda s, u: json.dumps({"relevance": 24, "notes": "FastAPI work"}))
    score, b = shortlisting.score_github(STRONG, "Python FastAPI PostgreSQL developer", now=NOW)
    limits = {"jd_relevance": 30, "recent_activity": 25, "project_quality": 20, "popularity": 15, "profile": 10}
    for key, top in limits.items():
        assert 0 <= b[key] <= top, key
    assert b["jd_relevance"] == 24
    assert score == round(sum(b[k] for k in limits))
    assert b["recent_activity"] >= 20 and b["profile"] >= 8 and b["popularity"] >= 10
    assert "forked" not in b["top_repos"] and len(b["top_repos"]) <= 5


def test_github_score_weak_profile_is_low(monkeypatch):
    monkeypatch.setattr(shortlisting, "call_llm", lambda s, u: json.dumps({"relevance": 2}))
    weak = {"username": "x", "user": {"login": "x", "public_repos": 1, "followers": 0},
            "repos": [_repo("hello", days_ago=900, desc=None, readme="", languages={"HTML": 10})]}
    score, b = shortlisting.score_github(weak, "Python developer", now=NOW)
    assert score < 20 and b["recent_activity"] == 0


def test_llm_failure_uses_keyword_fallback(monkeypatch):
    monkeypatch.setattr(shortlisting, "call_llm", lambda s, u: (_ for _ in ()).throw(RuntimeError("429")))
    score, b = shortlisting.score_github(STRONG, "We need Python and FastAPI", now=NOW)
    assert 0 < b["jd_relevance"] <= 30


def _resume(fit):
    return shortlisting.resume_score(models.Candidate(fit_score=fit))


def test_resume_score_spreads_the_similarity_range_over_0_to_100():
    # resume/JD cosine similarity only lands between ~0.45 and ~0.75, so it is stretched to 0-100
    assert _resume(0.45) == 0.0
    assert _resume(0.60) == 50.0
    assert _resume(0.75) == 100.0
    assert _resume(0.30) == 0.0 and _resume(0.95) == 100.0 and _resume(None) == 0.0


def test_resume_score_separates_real_applicants():
    # similarities measured on the live site: accountant 0.516, Java developer 0.624, Python backend devs 0.676-0.704
    assert shortlisting.decide(_resume(0.516)) == "rejected"
    assert shortlisting.decide(_resume(0.624)) == "on_hold"
    assert shortlisting.decide(_resume(0.676)) == "shortlisted"
    assert shortlisting.decide(_resume(0.704)) == "shortlisted"


def test_final_score_and_decision():
    assert shortlisting.final_score(80, 50) == 71.0
    assert shortlisting.final_score(80, None) == 80.0  # no GitHub: no penalty
    assert shortlisting.decide(70) == "shortlisted"
    assert shortlisting.decide(69.9) == "on_hold"
    assert shortlisting.decide(50) == "on_hold"
    assert shortlisting.decide(49.9) == "rejected"


@pytest.fixture
def upload(client):
    def _upload(job_id, email="rahul@example.com", name="Rahul"):
        r = client.post(f"/jobs/{job_id}/candidates", data={"name": name, "email": email},
                        files={"resume": ("r.pdf", PDF, "application/pdf")})
        assert r.status_code == 201, r.text
        return r.json()
    return _upload


def _github(monkeypatch, profile, relevance=24):
    monkeypatch.setattr(shortlisting, "find_github_username", lambda text, links: "devjane")
    monkeypatch.setattr(shortlisting, "fetch_github_profile", lambda u: profile)
    monkeypatch.setattr(shortlisting, "call_llm", lambda s, u: json.dumps(
        {"relevance": relevance, "reason": "Strong backend projects.\nMissing: Kubernetes.", "missing_skills": ["Kubernetes"]}))


def _fit(monkeypatch, x):
    """Resume embedding with cosine similarity x to the job's [1, 0, ...] embedding."""
    monkeypatch.setattr(crud, "_create_embedding", lambda t: [x, (1 - x * x) ** 0.5] + [0.0] * 766)


def test_upload_with_github_is_scored_and_saved(client, make_job, upload, monkeypatch):
    job = make_job()
    _github(monkeypatch, STRONG)
    _fit(monkeypatch, 0.69)  # 80 on the stretched scale
    cand = upload(job["job_id"])
    assert cand["resume_score"] == 80.0 and cand["github_username"] == "devjane"
    assert cand["github_score"] is not None and cand["github_breakdown"]["jd_relevance"] == 24
    assert cand["final_score"] == round(0.7 * 80 + 0.3 * cand["github_score"], 1)
    assert cand["screening_status"] == ("shortlisted" if cand["final_score"] >= 70 else "on_hold")
    assert cand["screening_reason"]


def test_github_not_found_does_not_penalise(client, make_job, upload, monkeypatch):
    job = make_job()
    _github(monkeypatch, None)
    _fit(monkeypatch, 0.675)  # 75 on the stretched scale
    cand = upload(job["job_id"])
    assert cand["github_score"] is None and cand["final_score"] == 75.0
    assert cand["screening_status"] == "shortlisted"
    assert client.get("/pending-round-starts").json()[0]["candidate_id"] == cand["candidate_id"]


def test_github_crash_never_breaks_screening(client, make_job, upload, monkeypatch):
    job = make_job()
    monkeypatch.setattr(shortlisting, "find_github_username", lambda text, links: "devjane")

    def boom(u):
        raise RuntimeError("GitHub down")

    monkeypatch.setattr(shortlisting, "fetch_github_profile", boom)
    cand = upload(job["job_id"])
    assert cand["github_score"] is None and cand["final_score"] == cand["resume_score"] == 100.0


def test_on_hold_band_waits_for_hr_without_email(client, make_job, upload, monkeypatch, sent):
    job = make_job()
    _fit(monkeypatch, 0.63)  # 60 on the stretched scale
    cand = upload(job["job_id"])
    assert cand["screening_status"] == "on_hold" and cand["final_score"] == 60.0
    assert client.get("/pending-round-starts").json() == []
    assert [m for m in sent if m[0] == "rahul@example.com"] == []
    app_row = client.get("/my-applications/rahul@example.com").json()[0]
    assert app_row["pipeline_status"] == "on_hold"


def test_rejected_candidates_listed_with_reason_sorted_by_final_score(client, make_job, upload, monkeypatch):
    job = make_job()
    _fit(monkeypatch, 0.3)
    upload(job["job_id"], email="low@example.com", name="Low")
    _fit(monkeypatch, 0.9)
    upload(job["job_id"], email="top@example.com", name="Top")
    _fit(monkeypatch, 0.55)
    upload(job["job_id"], email="mid@example.com", name="Mid")
    rows = client.get(f"/jobs/{job['job_id']}/candidates").json()
    assert [r["name"] for r in rows] == ["Top", "Mid", "Low"]
    low = rows[-1]
    assert low["screening_status"] == "rejected" and low["screening_reason"] and isinstance(low["missing_skills"], list)
    assert low["github_score"] is None


def test_missing_skills_from_job_requirements(db, make_job, make_candidate):
    job = make_job()
    j = db.get(models.Job, job["job_id"])
    j.requirements_structured = {"required_skills": ["Python", "Kubernetes", "SQL"]}
    c = make_candidate(job["job_id"])
    c.skills_parsed = {"skills": ["python", "sql"]}
    db.commit()
    assert shortlisting.missing_skills(j, c) == ["Kubernetes"]


def test_hr_override_moves_between_statuses(client, make_job, upload, monkeypatch, as_user, sent):
    job = make_job()
    _fit(monkeypatch, 0.3)
    cand = upload(job["job_id"])
    cid = cand["candidate_id"]
    r = client.post(f"/candidates/{cid}/screening-status", json={"status": "shortlisted"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["screening_status"] == "shortlisted" and body["status_overridden_by"] == "hr@example.com"
    assert body["status_overridden_at"] is not None
    assert client.get("/pending-round-starts").json()[0]["candidate_id"] == cid  # round 1 waits for Start

    r = client.post(f"/candidates/{cid}/screening-status", json={"status": "on_hold"})
    assert r.status_code == 200 and r.json()["screening_status"] == "on_hold"
    assert client.get("/pending-round-starts").json() == []  # the unstarted round is withdrawn
    assert client.get("/my-applications/rahul@example.com").json()[0]["pipeline_status"] == "on_hold"

    r = client.post(f"/candidates/{cid}/screening-status", json={"status": "rejected"})
    assert r.status_code == 200 and r.json()["screening_status"] == "rejected"
    assert client.get("/my-applications/rahul@example.com").json()[0]["pipeline_status"] == "screened_out"

    assert client.post(f"/candidates/{cid}/screening-status", json={"status": "maybe"}).status_code == 422
    assert client.post("/candidates/9999/screening-status", json={"status": "rejected"}).status_code == 404
    assert as_user("candidate", "rahul@example.com").post(
        f"/candidates/{cid}/screening-status", json={"status": "shortlisted"}).status_code == 403


def test_override_refused_once_rounds_started(client, db, make_job, upload, exam_tool):
    job = make_job()
    cand = upload(job["job_id"])
    crid = client.get("/pending-round-starts").json()[0]["candidate_round_id"]
    assert client.post(f"/candidate-rounds/{crid}/start").status_code == 200
    r = client.post(f"/candidates/{cand['candidate_id']}/screening-status", json={"status": "rejected"})
    assert r.status_code == 409
