"""Idempotent schema updates (the project has no migration tool).

`Base.metadata.create_all` creates missing tables but never alters existing ones,
so new columns are added here with ALTER ... IF NOT EXISTS, then existing data is
backfilled.
"""
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import models

_ALTERS = [
    "ALTER TABLE pending_interviews ADD COLUMN IF NOT EXISTS meet_link VARCHAR(500)",
    "ALTER TABLE pending_interviews ADD COLUMN IF NOT EXISTS candidate_round_id INTEGER "
    "REFERENCES candidate_rounds(candidate_round_id)",
    "ALTER TABLE candidate_exams ADD COLUMN IF NOT EXISTS candidate_round_id INTEGER "
    "REFERENCES candidate_rounds(candidate_round_id)",
    "ALTER TABLE candidates ADD COLUMN IF NOT EXISTS pipeline_status VARCHAR(30)",
    "ALTER TABLE candidates ADD COLUMN IF NOT EXISTS final_notes TEXT",
    "ALTER TABLE job_rounds ADD COLUMN IF NOT EXISTS pass_percent INTEGER NOT NULL DEFAULT 60",
    "ALTER TABLE candidate_rounds ADD COLUMN IF NOT EXISTS score INTEGER",
    "ALTER TABLE candidate_exams ADD COLUMN IF NOT EXISTS ai_score INTEGER",
    "ALTER TABLE candidate_exams ADD COLUMN IF NOT EXISTS ai_summary TEXT",
    "ALTER TABLE candidate_exams ADD COLUMN IF NOT EXISTS ai_status VARCHAR(20)",
    "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS onboarding_location VARCHAR(500)",
    "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS reporting_time VARCHAR(50)",
    "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS contact_name VARCHAR(255)",
    "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS contact_email VARCHAR(255)",
    "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS contact_phone VARCHAR(50)",
    "ALTER TABLE training_plans ADD COLUMN IF NOT EXISTS completed_modules JSON NOT NULL DEFAULT '[]'",
    "ALTER TABLE candidates ADD COLUMN IF NOT EXISTS resume_score DOUBLE PRECISION",
    "ALTER TABLE candidates ADD COLUMN IF NOT EXISTS github_username VARCHAR(100)",
    "ALTER TABLE candidates ADD COLUMN IF NOT EXISTS github_score INTEGER",
    "ALTER TABLE candidates ADD COLUMN IF NOT EXISTS github_breakdown JSON",
    "ALTER TABLE candidates ADD COLUMN IF NOT EXISTS final_score DOUBLE PRECISION",
    "ALTER TABLE candidates ADD COLUMN IF NOT EXISTS screening_status VARCHAR(20)",
    "ALTER TABLE candidates ADD COLUMN IF NOT EXISTS screening_reason TEXT",
    "ALTER TABLE candidates ADD COLUMN IF NOT EXISTS missing_skills JSON",
    "ALTER TABLE candidates ADD COLUMN IF NOT EXISTS status_overridden_by VARCHAR(255)",
    "ALTER TABLE candidates ADD COLUMN IF NOT EXISTS status_overridden_at TIMESTAMPTZ",
]


def backfill_default_rounds(session: Session) -> None:
    jobs = (
        session.query(models.Job)
        .filter(~models.Job.rounds.any())
        .all()
    )
    for job in jobs:
        for position, (round_type, name) in enumerate(models.DEFAULT_ROUNDS, start=1):
            session.add(models.JobRound(job_id=job.job_id, position=position,
                                        round_type=round_type, name=name))
    session.commit()


def apply_schema_updates(engine) -> None:
    with engine.begin() as conn:
        for statement in _ALTERS:
            conn.execute(text(statement))
        conn.execute(text("UPDATE candidates SET pipeline_status = 'legacy' WHERE pipeline_status IS NULL"))
    with Session(engine) as session:
        backfill_default_rounds(session)
