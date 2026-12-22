"""Automatic emails that must go out exactly once.

`send_once` records a key in `automation_log` only after a successful send, so a
failed send is retried on the next run and a repeated run sends nothing twice.
"""
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models, round_actions


def already_sent(db: Session, key: str) -> bool:
    return db.query(models.AutomationLog.log_id).filter_by(key=key).first() is not None


def send_once(db: Session, key: str, to: str, subject: str, body: str) -> bool:
    """Send unless `key` was sent before. Returns True only when this call sent it."""
    if not to or already_sent(db, key):
        return False
    if not round_actions.send_email(to, subject, body):
        return False
    db.add(models.AutomationLog(key=key, sent_to=to))
    try:
        db.commit()
    except IntegrityError:  # another run recorded the same key meanwhile
        db.rollback()
    return True
