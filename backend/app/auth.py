"""Supabase login check for the API.

The frontend sends the Supabase access token as `Authorization: Bearer <token>`.
The token is verified locally with the project's public signing key (JWKS), and the
user's role is read from Supabase's `user_roles` table with the user's own token
(RLS lets a user read only their own role). Roles are cached for a few minutes.
"""
import json
import time
import urllib.request
from dataclasses import dataclass
from typing import Optional

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings

ROLE_CACHE_SECONDS = 300
HR_ROLE = "hr_admin"

_bearer = HTTPBearer(auto_error=False)
_role_cache: dict = {}
_jwks_client: Optional[jwt.PyJWKClient] = None


class AuthError(Exception):
    pass


@dataclass
class CurrentUser:
    id: str
    email: str
    role: Optional[str]

    @property
    def is_hr(self) -> bool:
        return self.role == HR_ROLE


def _issuer() -> str:
    return settings.SUPABASE_URL.rstrip("/") + "/auth/v1"


def _public_key_for(token: str):
    global _jwks_client
    if _jwks_client is None:
        _jwks_client = jwt.PyJWKClient(_issuer() + "/.well-known/jwks.json", cache_keys=True, lifespan=3600)
    return _jwks_client.get_signing_key_from_jwt(token).key


def decode_token(token: str) -> dict:
    if not settings.SUPABASE_URL:
        raise AuthError("SUPABASE_URL is not configured on the server")
    try:
        return jwt.decode(
            token,
            _public_key_for(token),
            algorithms=["ES256", "RS256"],
            audience="authenticated",
            issuer=_issuer(),
        )
    except Exception as exc:  # expired, wrong signature/audience/issuer, unknown key, garbage
        raise AuthError(str(exc)) from exc


def _fetch_role_remote(user_id: str, token: str) -> Optional[str]:
    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/user_roles?select=role&user_id=eq.{user_id}"
    req = urllib.request.Request(url, headers={
        "apikey": settings.SUPABASE_PUBLISHABLE_KEY,
        "Authorization": f"Bearer {token}",
    })
    with urllib.request.urlopen(req, timeout=10) as resp:
        rows = json.load(resp)
    roles = {r.get("role") for r in rows}
    if HR_ROLE in roles:
        return HR_ROLE
    return "candidate" if "candidate" in roles else None


def _role_for(user_id: str, token: str) -> Optional[str]:
    hit = _role_cache.get(user_id)
    if hit and hit[1] > time.time():
        return hit[0]
    role = _fetch_role_remote(user_id, token)
    _role_cache[user_id] = (role, time.time() + ROLE_CACHE_SECONDS)
    return role


def get_current_user(creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer)) -> CurrentUser:
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Login required")
    try:
        claims = decode_token(creds.credentials)
    except AuthError:
        raise HTTPException(status_code=401, detail="Invalid or expired login, please sign in again")
    try:
        role = _role_for(claims["sub"], creds.credentials)
    except Exception:
        raise HTTPException(status_code=503, detail="Could not check your role, try again")
    return CurrentUser(id=claims["sub"], email=(claims.get("email") or "").lower(), role=role)


def require_hr(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if not user.is_hr:
        raise HTTPException(status_code=403, detail="HR access only")
    return user


def require_self_or_hr(user: CurrentUser, email: str) -> None:
    """Candidates may only act on their own email; HR may act on anyone's."""
    if not user.is_hr and email.strip().lower() != user.email:
        raise HTTPException(status_code=403, detail="You can only access your own applications")
