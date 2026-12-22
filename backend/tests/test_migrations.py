from sqlalchemy import text

from app import models
from app.database import engine
from app.migrations import apply_schema_updates


def _add_bare_job(db, title="Old job"):
    job = models.Job(title=title, description_text="old", status="open")
    db.add(job)
    db.commit()
    db.refresh(job)
    db.commit()  # end the read transaction, or ALTER TABLE jobs waits for its lock
    return job


def test_backfill_gives_legacy_job_default_rounds(db):
    job = _add_bare_job(db)
    apply_schema_updates(engine)
    db.expire_all()
    rounds = (
        db.query(models.JobRound)
        .filter_by(job_id=job.job_id)
        .order_by(models.JobRound.position)
        .all()
    )
    assert [(r.position, r.round_type, r.name) for r in rounds] == [
        (1, "exam", "Online Exam"),
        (2, "technical_interview", "Technical Interview"),
        (3, "hr_interview", "HR Interview"),
    ]


def test_backfill_marks_existing_candidates_legacy(db):
    job = _add_bare_job(db)
    cand = models.Candidate(job_id=job.job_id, name="Old", email="old@example.com", fit_score=0.8)
    db.add(cand)
    db.commit()
    with engine.begin() as conn:  # simulate a row created before the column existed
        conn.execute(text("UPDATE candidates SET pipeline_status = NULL"))
    apply_schema_updates(engine)
    db.expire_all()
    assert db.query(models.Candidate).one().pipeline_status == "legacy"


def test_apply_schema_updates_is_idempotent(db):
    job = _add_bare_job(db)
    apply_schema_updates(engine)
    apply_schema_updates(engine)
    assert db.query(models.JobRound).filter_by(job_id=job.job_id).count() == 3
