import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app import auth

PDF = "testdata_dummy"

HR_ONLY = [
    ("get", "/pending-interviews"),
    ("get", "/round-decisions"),
    ("get", "/final-approvals"),
    ("get", "/training-plans"),
    ("get", "/analytics/dashboard"),
    ("get", "/jobs/1/candidates"),
    ("post", "/jobs"),
]


# ---- who may call what ---------------------------------------------------------

def test_anonymous_gets_401_on_hr_endpoints(as_user):
    c = as_user(None)
    for method, path in HR_ONLY:
        assert getattr(c, method)(path).status_code == 401, path


def test_bad_token_is_401(as_user):
    c = as_user(None)
    r = c.get("/pending-interviews", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401


def test_candidate_gets_403_on_hr_endpoints(as_user):
    c = as_user("candidate")
    for method, path in HR_ONLY:
        assert getattr(c, method)(path).status_code == 403, path


def test_public_endpoints_need_no_login(as_user, make_job):
    make_job()
    c = as_user(None)
    assert c.get("/health").status_code == 200
    assert c.get("/jobs").status_code == 200
    assert c.get("/exam/does-not-exist").status_code == 404  # token link, not a login


def test_candidate_sees_only_own_applications(as_user):
    c = as_user("candidate", "me@example.com")
    assert c.get("/my-applications/me@example.com").status_code == 200
    assert c.get("/my-applications/ME@example.com").status_code == 200
    assert c.get("/my-applications/other@example.com").status_code == 403
    assert c.get("/candidate-status", params={"email": "other@example.com"}).status_code == 403


def test_hr_sees_any_applications(client):
    assert client.get("/my-applications/other@example.com").status_code == 200


def test_candidate_can_only_apply_with_own_email(as_user, make_job):
    import pathlib

    job = make_job()
    pdf = pathlib.Path(__file__).resolve().parents[2] / "testdata" / "sample_resume.pdf"
    c = as_user("candidate", "me@example.com")

    def apply(email):
        with open(pdf, "rb") as f:
            return c.post(f"/jobs/{job['job_id']}/candidates",
                          data={"name": "Me", "email": email},
                          files={"resume": ("r.pdf", f, "application/pdf")})

    assert apply("other@example.com").status_code == 403
    assert apply("me@example.com").status_code == 201


def test_training_approval_records_the_signed_in_hr(client, db, make_job, make_candidate):
    from app import training

    job = make_job()
    cand = make_candidate(job["job_id"])
    cand.pipeline_status = "selected"
    db.commit()
    pid = training.create_plan(db, cand.candidate_id).plan_id
    r = client.post(f"/training-plans/{pid}/approve", json={"approved_by": "someone-else@example.com"})
    assert r.json()["approved_by"] == "hr@example.com"


# ---- token verification ----------------------------------------------------------

@pytest.fixture
def signing(monkeypatch):
    key = ec.generate_private_key(ec.SECP256R1())
    monkeypatch.setattr(auth, "_public_key_for", lambda token: key.public_key())
    monkeypatch.setattr(auth.settings, "SUPABASE_URL", "https://proj.supabase.co")

    def make(**overrides):
        claims = {
            "sub": "user-1", "email": "u@example.com", "aud": "authenticated",
            "iss": "https://proj.supabase.co/auth/v1", "exp": int(time.time()) + 300,
        }
        claims.update(overrides)
        return jwt.encode(claims, key, algorithm="ES256", headers={"kid": "k1"})

    return make


def test_valid_token_decodes(signing):
    claims = auth.decode_token(signing())
    assert claims["sub"] == "user-1" and claims["email"] == "u@example.com"


@pytest.mark.parametrize("bad", [
    {"exp": int(time.time()) - 10},
    {"aud": "anon"},
    {"iss": "https://evil.supabase.co/auth/v1"},
])
def test_invalid_tokens_rejected(signing, bad):
    with pytest.raises(auth.AuthError):
        auth.decode_token(signing(**bad))


def test_role_comes_from_supabase_and_is_cached(signing, monkeypatch):
    calls = []

    def fake_remote(user_id, token):
        calls.append(user_id)
        return "hr_admin"

    monkeypatch.setattr(auth, "_fetch_role_remote", fake_remote)
    auth._role_cache.clear()
    token = signing()
    u1 = auth.get_current_user(auth.HTTPAuthorizationCredentials(scheme="Bearer", credentials=token))
    u2 = auth.get_current_user(auth.HTTPAuthorizationCredentials(scheme="Bearer", credentials=token))
    assert u1.role == "hr_admin" and u2.email == "u@example.com"
    assert calls == ["user-1"]


def test_hr_chat_works_with_real_user_object(client, monkeypatch):
    from app import chat

    monkeypatch.setattr(chat, "run_chat_analytics", lambda question, chat_history_dicts: "42 candidates")
    r = client.post("/hr/chat-analytics", json={"question": "how many?", "chat_history": []})
    assert r.status_code == 200 and r.json()["answer"] == "42 candidates"


def test_hr_chat_is_hr_only(as_user):
    assert as_user("candidate").post("/hr/chat-analytics", json={"question": "x", "chat_history": []}).status_code == 403
