import json
import os
import pathlib

import pytest
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

# --- Point the app at a separate test database BEFORE importing `app` ---------
_env = dotenv_values(pathlib.Path(__file__).resolve().parents[1] / ".env")
_real_url = make_url(_env["DATABASE_URL"])
_test_url = _real_url.set(database="hrms_test")


def _ensure_test_db():
    admin = create_engine(_real_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.execute(text("select 1 from pg_database where datname = 'hrms_test'")).scalar()
        if not exists:
            conn.execute(text("CREATE DATABASE hrms_test"))
    admin.dispose()


_ensure_test_db()
os.environ["DATABASE_URL"] = _test_url.render_as_string(hide_password=False)

from fastapi.testclient import TestClient  # noqa: E402

from app import crud, models, round_actions  # noqa: E402
from app.database import SessionLocal, engine  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _schema():
    models.Base.metadata.drop_all(engine)
    models.Base.metadata.create_all(engine)
    yield


@pytest.fixture(autouse=True)
def _clean_tables(_schema):
    names = ", ".join(f'"{t.name}"' for t in models.Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE TABLE {names} RESTART IDENTITY CASCADE"))
    yield


class _Parsed:
    def dict(self):
        return {}


class _FakeChain:
    def invoke(self, *_args, **_kwargs):
        return _Parsed()


@pytest.fixture(autouse=True)
def _stub_ai(monkeypatch):
    """No test touches Gemini."""

    def fake_embedding(text_in: str):
        if "LOWFIT" in text_in:
            return [0.0, 1.0] + [0.0] * 766
        return [1.0] + [0.0] * 767

    monkeypatch.setattr(crud, "_create_embedding", fake_embedding)
    monkeypatch.setattr(crud, "get_job_parser_chain", lambda: _FakeChain())
    monkeypatch.setattr(crud, "get_resume_parser_chain", lambda: _FakeChain())
    monkeypatch.setattr(crud, "run_deep_analysis_task", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _stub_training_llm(monkeypatch):
    from app import training

    monkeypatch.setattr(
        training, "call_llm",
        lambda system, user: '{"training_path": "general", "skill_gaps": [], "recommended_modules": [], "summary": "ok"}',
    )


@pytest.fixture(autouse=True)
def _stub_scoring_llm(monkeypatch):
    """AI exam scoring is 'unavailable' unless a test sets a score with `ai_score`."""
    from app import scoring

    def unavailable(system, user):
        raise RuntimeError("scoring disabled in tests")

    monkeypatch.setattr(scoring, "call_llm", unavailable)


@pytest.fixture(autouse=True)
def _stub_shortlisting(monkeypatch):
    """No test calls GitHub; the AI reason falls back to its template unless a test sets call_llm."""
    from app import shortlisting

    def unavailable(*_a, **_k):
        raise RuntimeError("disabled in tests")

    monkeypatch.setattr(shortlisting, "fetch_github_profile", lambda username: None)
    monkeypatch.setattr(shortlisting, "call_llm", unavailable)


@pytest.fixture
def ai_score(monkeypatch):
    """ai_score(75) makes the AI grade every exam 75/100."""
    from app import scoring

    def _set(score):
        monkeypatch.setattr(scoring, "call_llm",
                            lambda system, user: json.dumps({"score": score, "summary": f"scored {score}"}))

    return _set


@pytest.fixture
def sent():
    """Every email attempted, as (to, subject, body)."""
    return []


@pytest.fixture
def email_ok():
    """Flip ["value"] to False to simulate Gmail failing."""
    return {"value": True}


@pytest.fixture(autouse=True)
def _stub_email(monkeypatch, sent, email_ok):
    def fake_send_email(to, subject, body):
        sent.append((to, subject, body))
        return email_ok["value"]

    try:
        monkeypatch.setattr("app.round_actions.send_email", fake_send_email, raising=False)
    except ImportError:  # round_actions arrives in a later task
        pass


HR_USER = {"id": "test-hr", "email": "hr@example.com", "role": "hr_admin"}


@pytest.fixture
def client():
    """Test client signed in as HR by default; use `as_user` to change who is calling."""
    from app import auth
    from app.main import app

    app.dependency_overrides[auth.get_current_user] = lambda: auth.CurrentUser(**HR_USER)
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def as_user(client):
    """as_user(None) -> anonymous (real token check); as_user("candidate", "me@x.com") -> that user."""
    from app import auth
    from app.main import app

    def _switch(role, email="cand@example.com"):
        if role is None:
            app.dependency_overrides.pop(auth.get_current_user, None)
        else:
            app.dependency_overrides[auth.get_current_user] = lambda: auth.CurrentUser(
                id="test-" + role, email=email, role=role
            )
        return client

    return _switch


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def make_job(client):
    def _make(title="J", rounds=None):
        body = {"title": title, "description_text": "A job description"}
        if rounds is not None:
            body["rounds"] = rounds
        r = client.post("/jobs", json=body)
        assert r.status_code == 201, r.text
        return r.json()

    return _make


@pytest.fixture
def make_candidate(db):
    def _make(job_id, name="Ann", email="ann@example.com", fit=0.9):
        c = models.Candidate(
            job_id=job_id, name=name, email=email, fit_score=fit, resume_raw_text="resume"
        )
        db.add(c)
        db.commit()
        db.refresh(c)
        return c

    return _make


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
