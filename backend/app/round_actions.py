"""Side effects of the round pipeline (exam invites, agent interview proposals, emails).

Stub: Task 5 implements these. rounds.py only depends on these names.
"""


class ActionFailed(Exception):
    """A side effect could not be completed (for example exam generation failed)."""


def send_exam_invite(db, candidate_round) -> bool:
    raise NotImplementedError


def send_rejection_email(candidate, job) -> bool:
    raise NotImplementedError


def send_selection_email(candidate, job) -> bool:
    raise NotImplementedError
