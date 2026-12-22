"""Automatic shortlisting: resume match + GitHub score -> final score -> Shortlisted / On Hold / Rejected.

GitHub is optional: when it is missing, not found or failing, the final score is the resume
score alone, so nobody is penalised for not having a profile. Nothing here may crash screening.
"""
import json
import math
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from .config import settings

# ---- weights and thresholds (change them here) --------------------------------
RESUME_WEIGHT = 0.7
GITHUB_WEIGHT = 0.3
GITHUB_MAX = {"jd_relevance": 30, "recent_activity": 25, "project_quality": 20, "popularity": 15, "profile": 10}
STATUS_LABELS = {"shortlisted": "Shortlisted", "on_hold": "On Hold", "rejected": "Rejected"}


def decide(final: float) -> str:
    """final >= SHORTLIST_MIN_SCORE -> shortlisted; >= HOLD_MIN_SCORE -> on_hold; else rejected."""
    if final >= settings.SHORTLIST_MIN_SCORE:
        return "shortlisted"
    if final >= settings.HOLD_MIN_SCORE:
        return "on_hold"
    return "rejected"


def final_score(resume: float, github) -> float:
    if github is None:
        return round(float(resume), 1)
    return round(RESUME_WEIGHT * resume + GITHUB_WEIGHT * github, 1)


def resume_score(candidate) -> float:
    """Resume/JD embedding similarity stretched to 0-100.

    Real similarities only land between ~0.45 (unrelated) and ~0.75 (strong match), so the raw
    value x 100 would put almost everyone between 50 and 70. The floor maps to 0, the ceiling to 100.
    """
    fit = float(candidate.fit_score) if candidate.fit_score is not None else 0.0
    floor, ceil = settings.RESUME_SIM_FLOOR, settings.RESUME_SIM_CEIL
    return round(max(0.0, min(1.0, (fit - floor) / (ceil - floor))) * 100, 1)


# ---- finding the GitHub username ------------------------------------------------
_GH_RE = re.compile(r"github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})", re.IGNORECASE)
_RESERVED = {
    "features", "orgs", "about", "pricing", "topics", "collections", "sponsors", "settings", "login", "join",
    "marketplace", "apps", "explore", "search", "site", "security", "enterprise", "team", "customer-stories",
    "readme", "trending", "events", "contact", "notifications", "new", "pulls", "issues", "codespaces",
}


def _username_in(text: str):
    for m in _GH_RE.finditer(text or ""):
        name = m.group(1).rstrip("-")
        if name and name.lower() not in _RESERVED:
            return name
    return None


def pdf_links(pdf_bytes) -> list:
    """Hyperlink targets embedded in the PDF (PyMuPDF). Never raises."""
    if not pdf_bytes:
        return []
    try:
        import pymupdf

        uris = []
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
            for page in doc:
                uris += [link.get("uri") for link in page.get_links() if link.get("uri")]
        return uris
    except Exception:
        return []


def find_github_username(text: str, links: list):
    """First GitHub username in the resume text, else in the PDF's hyperlinks."""
    return _username_in(text) or next((u for u in (_username_in(l) for l in links or []) if u), None)


# ---- GitHub REST API (cached per username for 1 hour) ----------------------------
CACHE_SECONDS = 3600
_cache: dict = {}


def _gh_get(path: str, raw: bool = False):
    headers = {"Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
               "User-Agent": "hr-agent-shortlisting", "X-GitHub-Api-Version": "2022-11-28"}
    if settings.GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {settings.GITHUB_TOKEN}"
    req = urllib.request.Request(f"https://api.github.com{path}", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    return data.decode("utf-8", "replace") if raw else json.loads(data)


def _top_repos(repos: list) -> list:
    own = [r for r in repos or [] if not r.get("fork")]
    return sorted(own, key=lambda r: (r.get("stargazers_count", 0), r.get("pushed_at") or ""), reverse=True)[:5]


def fetch_github_profile(username: str):
    """User, repos and (for the top 5 own repos) languages and README. None if the user does not exist."""
    key = username.lower()
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    user = _gh_get(f"/users/{username}")
    if user is None:
        _cache[key] = (time.time(), None)
        return None
    repos = _gh_get(f"/users/{username}/repos?per_page=100&sort=pushed") or []
    for repo in _top_repos(repos):
        try:
            repo["languages"] = _gh_get(f"/repos/{username}/{repo['name']}/languages") or {}
            repo["readme"] = (_gh_get(f"/repos/{username}/{repo['name']}/readme", raw=True) or "")[:3000]
        except Exception:
            repo.setdefault("languages", {})
            repo.setdefault("readme", "")
    profile = {"username": user.get("login", username), "user": user, "repos": repos}
    _cache[key] = (time.time(), profile)
    return profile


# ---- scoring --------------------------------------------------------------------
def call_llm(system: str, user: str) -> str:
    from .scoring import call_llm as _call

    return _call(system, user)


def _json_reply(raw: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip())
    return json.loads(text)


def _days_since(iso, now) -> float:
    if not iso:
        return 1e9
    then = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    return (now - then).total_seconds() / 86400


def _recent_activity(repos, now) -> float:
    own = [r for r in repos or [] if not r.get("fork")]
    if not own:
        return 0.0
    latest = min(_days_since(r.get("pushed_at"), now) for r in own)
    base = 15 if latest <= 30 else 11 if latest <= 90 else 7 if latest <= 180 else 3 if latest <= 365 else 0
    active = sum(1 for r in own if _days_since(r.get("pushed_at"), now) <= 180)
    return float(min(25, base + min(10, 3 * active)))


def _project_quality(top) -> float:
    total = 0.0
    for r in top:
        langs = r.get("languages") or ({r["language"]: 1} if r.get("language") else {})
        total += (1 if r.get("description") else 0) + (1.5 if len(r.get("readme") or "") >= 300 else 0) \
            + (0.5 if len(langs) >= 2 else 0) + (1 if r.get("topics") or r.get("homepage") else 0)
    return min(20.0, total)


def _popularity(repos) -> float:
    own = [r for r in repos or [] if not r.get("fork")]
    total = sum(r.get("stargazers_count", 0) for r in own) + 2 * sum(r.get("forks_count", 0) for r in own)
    return round(min(15.0, 15 * math.log10(1 + total) / math.log10(101)), 1)


def _profile(user) -> float:
    u = user or {}
    pts = (1 if u.get("name") else 0) + (2 if u.get("bio") else 0) + (1 if u.get("blog") else 0) \
        + (1 if u.get("company") or u.get("location") else 0) + (1 if u.get("hireable") or u.get("email") else 0)
    repos, followers = u.get("public_repos", 0) or 0, u.get("followers", 0) or 0
    pts += 2 if repos >= 5 else 1 if repos >= 1 else 0
    pts += 2 if followers >= 10 else 1 if followers >= 1 else 0
    return float(min(10, pts))


_STOP = {"and", "the", "with", "for", "you", "are", "our", "will", "have", "who", "need", "years", "experience",
         "work", "team", "role", "job", "strong", "good", "skills", "knowledge", "using", "able", "must"}


def _repo_text(top) -> str:
    parts = []
    for r in top:
        parts += [r.get("name", ""), r.get("description") or "", " ".join(r.get("topics") or []),
                  " ".join((r.get("languages") or {}).keys()), r.get("language") or "", (r.get("readme") or "")[:1500]]
    return " ".join(parts).lower()


def _keyword_relevance(top, jd_text: str) -> float:
    words = {w for w in re.findall(r"[a-z][a-z0-9+#.]{2,}", (jd_text or "").lower()) if w not in _STOP}
    text = _repo_text(top)
    hits = sum(1 for w in words if re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", text))
    return float(min(30, 6 * hits))


def _jd_relevance(top, jd_text: str) -> float:
    summary = "\n".join(
        f"- {r.get('name')}: {r.get('description') or ''} | languages: {', '.join((r.get('languages') or {}).keys())}"
        f" | README: {(r.get('readme') or '')[:600]}" for r in top)
    try:
        data = _json_reply(call_llm(
            "You rate how relevant a developer's GitHub projects are to a job. Judge only the projects. "
            'Return JSON only: {"relevance": <integer 0-30>, "notes": "<one short line>"}',
            f"Job description:\n{(jd_text or '')[:3000]}\n\nTop repositories:\n{summary or '(none)'}"))
        return float(max(0, min(30, int(data["relevance"]))))
    except Exception:
        return _keyword_relevance(top, jd_text)


def score_github(profile: dict, jd_text: str, now=None) -> tuple:
    """(score 0-100, breakdown) for a fetched GitHub profile."""
    now = now or datetime.now(timezone.utc)
    repos = profile.get("repos") or []
    top = _top_repos(repos)
    breakdown = {
        "jd_relevance": _jd_relevance(top, jd_text),
        "recent_activity": _recent_activity(repos, now),
        "project_quality": _project_quality(top),
        "popularity": _popularity(repos),
        "profile": _profile(profile.get("user")),
    }
    score = round(sum(breakdown[k] for k in GITHUB_MAX))
    breakdown.update(username=profile.get("username"), top_repos=[r.get("name") for r in top])
    return min(100, score), breakdown


# ---- reason and missing skills ---------------------------------------------------
def missing_skills(job, candidate) -> list:
    required = (job.requirements_structured or {}).get("required_skills") or []
    have = {s.strip().lower() for s in ((candidate.skills_parsed or {}).get("skills") or [])}
    return [s for s in required if s.strip().lower() not in have][:8]


def _reason(job, candidate, status, resume, github, final, missing) -> tuple:
    try:
        data = _json_reply(call_llm(
            "You explain an automatic shortlisting decision to HR in exactly 2 short lines: line 1 why the "
            "candidate was shortlisted / put on hold / rejected, line 2 the key missing skills. Ignore name, "
            'gender, age and college. Return JSON only: {"reason": "<line 1>\\n<line 2>", "missing_skills": ["..."]}',
            f"Decision: {STATUS_LABELS[status]} (final {final}/100; resume match {resume}; "
            f"GitHub {github if github is not None else 'not provided'})\n"
            f"Job:\n{(job.description_text or '')[:2500]}\n\nResume:\n{(candidate.resume_raw_text or '')[:3500]}\n"
            f"Required skills not found in the resume: {', '.join(missing) or 'none'}"))
        reason = str(data.get("reason", "")).strip()
        llm_missing = [str(s) for s in (data.get("missing_skills") or [])][:8]
        if reason:
            return reason, missing or llm_missing
    except Exception:
        pass
    gh = f"{github}/100" if github is not None else "not provided"
    line1 = f"{STATUS_LABELS[status]}: final score {final}/100 (resume match {resume}, GitHub {gh})."
    line2 = f"Missing skills: {', '.join(missing)}." if missing else "No key required skills missing."
    return f"{line1}\n{line2}", missing


# ---- the screening step -------------------------------------------------------------
def screen(db, candidate, pdf_bytes=None) -> None:
    """Score the candidate (resume + optional GitHub), decide, and save everything. Never raises for GitHub."""
    job = candidate.job
    resume = resume_score(candidate)
    username, github, breakdown = None, None, None
    try:
        username = find_github_username(candidate.resume_raw_text or "", pdf_links(pdf_bytes))
        if username:
            profile = fetch_github_profile(username)
            if profile:
                github, breakdown = score_github(profile, job.description_text)
            else:
                breakdown = {"username": username, "note": "GitHub profile not found"}
    except Exception as exc:
        print(f"GitHub score skipped for candidate {candidate.candidate_id}: {exc}")
        github, breakdown = None, ({"username": username, "note": "GitHub could not be reached"} if username else None)
    final = final_score(resume, github)
    status = decide(final)
    missing = missing_skills(job, candidate)
    reason, missing = _reason(job, candidate, status, resume, github, final, missing)
    candidate.resume_score, candidate.github_username, candidate.github_score = resume, username, github
    candidate.github_breakdown, candidate.final_score, candidate.screening_status = breakdown, final, status
    candidate.screening_reason, candidate.missing_skills = reason, missing
    db.commit()
