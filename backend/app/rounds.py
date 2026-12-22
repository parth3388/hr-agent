"""Hiring-round state machine.

Pure database logic plus calls into `round_actions` for side effects. Every
transition that moves a candidate forward is triggered by an explicit HR action;
the HR endpoints call into this module.

Candidate pipeline_status: screened_out | in_round | final_approval | selected | rejected | legacy
Round status: pending_approval | scheduled | awaiting_decision | passed | failed
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal, Optional

from sqlalchemy.orm import Session

from . import models, round_actions

MIN_FIT_SCORE = 0.7


class InvalidTransition(Exception):
    """The requested move is not allowed from the current state."""


class RoundNotFound(InvalidTransition):
    """The candidate round or candidate does not exist (API maps this to 404)."""


@dataclass
class DecisionResult:
    candidate_round: models.CandidateRound
    next_round: Optional[models.CandidateRound]
    pipeline_status: str
    email_sent: bool


@dataclass
class FinalResult:
    candidate: models.Candidate
    email_sent: bool


def _safe_email(fn, *args) -> bool:
    """Run an email action; a failure is reported, never raised."""
    try:
        return bool(fn(*args))
    except Exception:
        return False


def _lock_round(db: Session, candidate_round_id: int) -> models.CandidateRound:
    cr = (
        db.query(models.CandidateRound)
        .filter(models.CandidateRound.candidate_round_id == candidate_round_id)
        .with_for_update()
        .one_or_none()
    )
    if cr is None:
        raise RoundNotFound(f"Candidate round {candidate_round_id} not found")
    return cr


def begin_pipeline(db: Session, candidate: models.Candidate) -> Optional[models.CandidateRound]:
    """After the stage-1 score: propose round 1 for strong matches, else screen out."""
    fit = float(candidate.fit_score) if candidate.fit_score is not None else 0.0
    first = (
        db.query(models.JobRound)
        .filter_by(job_id=candidate.job_id, position=1)
        .first()
    )
    if fit < MIN_FIT_SCORE or first is None:
        candidate.pipeline_status = "screened_out"
        db.commit()
        return None
    cr = models.CandidateRound(
        candidate_id=candidate.candidate_id, round_id=first.round_id, status="pending_approval"
    )
    candidate.pipeline_status = "in_round"
    db.add(cr)
    db.commit()
    db.refresh(cr)
    return cr


def _start_exam_round(db: Session, cr: models.CandidateRound) -> bool:
    """Send the exam invite and mark the round scheduled. Returns email_sent."""
    email_sent = round_actions.send_exam_invite(db, cr)  # may raise ActionFailed: nothing changes
    cr.status = "scheduled"
    return bool(email_sent)


def start_round(db: Session, candidate_round_id: int) -> models.CandidateRound:
    """HR starts an exam round that is waiting for approval."""
    cr = _lock_round(db, candidate_round_id)
    if cr.job_round.round_type != "exam" or cr.status != "pending_approval":
        db.rollback()
        raise InvalidTransition("Only an exam round waiting for approval can be started")
    try:
        _start_exam_round(db, cr)
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(cr)
    return cr


def _decidable_status(round_type: str) -> str:
    return "awaiting_decision" if round_type == "exam" else "scheduled"


def decide_round(
    db: Session,
    candidate_round_id: int,
    decision: Literal["pass", "fail"],
    notes: Optional[str],
) -> DecisionResult:
    cr = _lock_round(db, candidate_round_id)
    if cr.status != _decidable_status(cr.job_round.round_type):
        db.rollback()
        raise InvalidTransition(f"Round is '{cr.status}', it cannot be decided now")
    candidate = (
        db.query(models.Candidate)
        .filter(models.Candidate.candidate_id == cr.candidate_id)
        .with_for_update()
        .one()
    )
    cr.decision_notes = notes
    cr.decided_at = datetime.now(timezone.utc)

    if decision == "fail":
        cr.status = "failed"
        candidate.pipeline_status = "rejected"
        db.commit()  # the decision is final even if the email fails
        job = db.get(models.Job, candidate.job_id)
        email_sent = _safe_email(round_actions.send_rejection_email, candidate, job)
        return DecisionResult(cr, None, candidate.pipeline_status, email_sent)

    cr.status = "passed"
    email_sent = True
    next_round: Optional[models.CandidateRound] = None
    next_job_round = (
        db.query(models.JobRound)
        .filter_by(job_id=candidate.job_id, position=cr.job_round.position + 1)
        .first()
    )
    try:
        if next_job_round is None:
            candidate.pipeline_status = "final_approval"
        else:
            next_round = models.CandidateRound(
                candidate_id=candidate.candidate_id,
                round_id=next_job_round.round_id,
                status="pending_approval",
            )
            db.add(next_round)
            db.flush()
            if next_job_round.round_type == "exam":
                email_sent = _start_exam_round(db, next_round)
        db.commit()
    except Exception:
        db.rollback()  # decision and next round are one atomic step
        raise
    return DecisionResult(cr, next_round, candidate.pipeline_status, email_sent)


def final_decision(
    db: Session,
    candidate_id: int,
    decision: Literal["select", "reject"],
    notes: Optional[str],
) -> FinalResult:
    candidate = (
        db.query(models.Candidate)
        .filter(models.Candidate.candidate_id == candidate_id)
        .with_for_update()
        .one_or_none()
    )
    if candidate is None:
        db.rollback()
        raise RoundNotFound(f"Candidate {candidate_id} not found")
    if candidate.pipeline_status != "final_approval":
        db.rollback()
        raise InvalidTransition("Candidate is not waiting for final approval")
    candidate.pipeline_status = "selected" if decision == "select" else "rejected"
    candidate.final_notes = notes
    db.commit()
    job = db.get(models.Job, candidate.job_id)
    send = round_actions.send_selection_email if decision == "select" else round_actions.send_rejection_email
    email_sent = _safe_email(send, candidate, job)
    return FinalResult(candidate, email_sent)
