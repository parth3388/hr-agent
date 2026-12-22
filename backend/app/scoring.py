"""AI scoring of exam answers (0-100) used for automatic pass/fail."""
import json
import re


class ScoringFailed(Exception):
    pass


SYSTEM_PROMPT = (
    "You are a strict but fair technical examiner. Grade the candidate's answers to the exam "
    "questions. Judge only correctness and quality of the answers. Ignore name, gender, age and college.\n"
    'Return JSON only: {"score": <integer 0-100>, "summary": "<2 short lines for HR>"}'
)


def call_llm(system: str, user: str) -> str:
    from .llm import get_llm

    reply = get_llm().invoke([("system", system), ("human", user)]).content
    if isinstance(reply, list):
        reply = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in reply)
    return reply


def _questions_list(questions) -> list:
    if isinstance(questions, dict):
        questions = questions.get("questions", [])
    return questions if isinstance(questions, list) else []


def score_exam(questions, answers: dict) -> tuple:
    """Return (score 0-100, summary). Raises ScoringFailed on any problem."""
    qs = _questions_list(questions)
    answers = answers or {}
    lines = []
    for idx, q in enumerate(qs):
        text = q.get("question_text") if isinstance(q, dict) else str(q)
        options = q.get("options") if isinstance(q, dict) else None
        # the exam page sends answers keyed question_0, question_1, ... (0-based)
        answer = answers.get(f"question_{idx}", answers.get(str(idx)))
        block = f"Q{idx + 1}: {text}"
        if options:
            block += f"\nOptions: {', '.join(map(str, options))}"
        lines.append(f"{block}\nAnswer: {answer if answer not in (None, '') else '(no answer)'}")
    if not lines:  # no stored questions: grade the raw answers
        lines = [f"Answer {k}: {v}" for k, v in (answers or {}).items()]
    try:
        raw = call_llm(SYSTEM_PROMPT, "\n\n".join(lines))
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip())
        data = json.loads(text)
        score = int(data["score"])
    except Exception as exc:
        raise ScoringFailed(str(exc)) from exc
    if not 0 <= score <= 100:
        raise ScoringFailed(f"score out of range: {score}")
    return score, str(data.get("summary", "")).strip()
