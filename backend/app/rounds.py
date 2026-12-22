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
    status = candidate.screening_status or ("shortlisted" if fit >= MIN_FIT_SCORE else "rejected")
    if status != "shortlisted" or first is None:
        # On Hold waits for HR in the shortlist screen; Rejected is screened out (and emailed)
        candidate.pipeline_status = "on_hold" if status == "on_hold" and first is not None else "screened_out"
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
    score: Optional[int] = None,
) -> DecisionResult:
    cr = _lock_round(db, candidate_round_id)
    if cr.status != _decidable_status(cr.job_round.round_type):
        db.rollback()
        raise InvalidTransition(f"Round is '{cr.status}', it cannot be decided now")
    if score is not None:
        cr.score = score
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


# ---- pass criteria: decisions from a score ---------------------------------------

def passes(score: int, pass_percent: int) -> bool:
    return score >= pass_percent


def score_interview(db: Session, candidate_round_id: int, score: int, notes: Optional[str]) -> DecisionResult:
    """HR enters an interview score; the round's pass % decides."""
    cr = _lock_round(db, candidate_round_id)
    if cr.job_round.round_type == "exam":
        db.rollback()
        raise InvalidTransition("Exam rounds are scored automatically")
    decision = "pass" if passes(score, cr.job_round.pass_percent) else "fail"
    return decide_round(db, candidate_round_id, decision, notes, score=score)


def _propose_if_interview(result: DecisionResult) -> None:
    nxt = result.next_round
    if nxt is not None and nxt.job_round.round_type != "exam":
        round_actions.propose_interview(nxt.candidate_round_id)


def auto_score_exam(candidate_round_id: int) -> None:
    """Background task: AI-score the submitted exam, then pass/fail by the round's pass %."""
    from . import crud, scoring
    from .database import SessionLocal

    db = SessionLocal()
    try:
        cr = db.get(models.CandidateRound, candidate_round_id)
        exam = crud.latest_exam_for_round(db, candidate_round_id)
        if cr is None or exam is None or cr.status != "awaiting_decision":
            return
        try:
            score, summary = scoring.score_exam(exam.exam.questions if exam.exam else [], exam.answers or {})
        except scoring.ScoringFailed as exc:
            print(f"AI scoring failed for round {candidate_round_id}: {exc}")
            exam.ai_status = "failed"
            db.commit()
            return
        exam.ai_score, exam.ai_summary, exam.ai_status = score, summary, "scored"
        db.commit()
        pass_percent = cr.job_round.pass_percent
        decision = "pass" if passes(score, pass_percent) else "fail"
        try:
            result = decide_round(db, candidate_round_id, decision,
                                  f"AI score {score}% (pass mark {pass_percent}%). {summary}".strip(), score=score)
        except InvalidTransition:
            return  # decided meanwhile
        _propose_if_interview(result)
    except Exception as exc:  # background task: never crash the worker
        print(f"auto_score_exam failed for round {candidate_round_id}: {exc}")
    finally:
        db.close()


def prepare_rescore(db: Session, candidate_round_id: int) -> None:
    """Allow a new AI scoring attempt for an exam round whose scoring failed."""
    from . import crud

    cr = _lock_round(db, candidate_round_id)
    exam = crud.latest_exam_for_round(db, candidate_round_id)
    if cr.job_round.round_type != "exam" or cr.status != "awaiting_decision" or exam is None \
            or exam.ai_status == "scored":
        db.rollback()
        raise InvalidTransition("Only an exam round waiting for a decision can be scored again")
    exam.ai_status = "pending"
    db.commit()


# ---- HR override of the automatic shortlisting decision --------------------------

def override_screening(db: Session, candidate_id: int, status: str, by: str):
    """HR moves a candidate to shortlisted / on_hold / rejected.

    Returns (candidate, started_round): started_round is the new round 1 when a candidate is
    moved into the pipeline. Rounds that are only waiting for HR are withdrawn on hold/reject;
    once a round has started, decisions belong to Round Decisions (InvalidTransition).
    """
    from datetime import datetime, timezone

    candidate = (db.query(models.Candidate).filter(models.Candidate.candidate_id == candidate_id)
                   .with_for_update().one_or_none())
    if candidate is None:
        db.rollback()
        raise RoundNotFound(f"Candidate {candidate_id} not found")
    pipeline = candidate.pipeline_status
    started_round = None
    if status == "shortlisted":
        if pipeline in ("screened_out", "on_hold"):
            first = db.query(models.JobRound).filter_by(job_id=candidate.job_id, position=1).first()
            if first is not None:
                started_round = models.CandidateRound(candidate_id=candidate.candidate_id, round_id=first.round_id,
                                                      status="pending_approval")
                db.add(started_round)
                candidate.pipeline_status = "in_round"
        elif pipeline != "in_round":
            db.rollback()
            raise InvalidTransition("The candidate has already been decided in the hiring rounds")
    else:
        if pipeline == "in_round":
            crs = list(candidate.rounds)
            if any(cr.status != "pending_approval" for cr in crs):
                db.rollback()
                raise InvalidTransition("A round has already started; decide it in Round Decisions")
            ids = [cr.candidate_round_id for cr in crs]
            if ids:
                db.query(models.PendingInterview).filter(
                    models.PendingInterview.candidate_round_id.in_(ids)).delete(synchronize_session=False)
                for cr in crs:
                    db.delete(cr)
        elif pipeline not in ("screened_out", "on_hold"):
            db.rollback()
            raise InvalidTransition("The candidate has already been decided in the hiring rounds")
        candidate.pipeline_status = "on_hold" if status == "on_hold" else "screened_out"
    candidate.screening_status = status
    candidate.status_overridden_by = by
    candidate.status_overridden_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(candidate)
    if started_round is not None:
        db.refresh(started_round)
    return candidate, started_round
