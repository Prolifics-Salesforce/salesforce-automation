"""Portal sign-in with two roles.

- PORTAL_PASSWORD (optional): when set, everyone must sign in to view the
  portal or run tests ("member"). When unset, the portal is open.
- ADMIN_PASSWORD: signing in with it gives the "admin" role, required to
  manage orgs, schedules, alerts, API tokens and browser-written tests.
  When unset, none of that can be changed from the browser at all: the
  portal never lets anonymous visitors change its setup.
- Clerk (backend/clerk.py), when CLERK_PUBLISHABLE_KEY and CLERK_SECRET_KEY
  are set: each person signs in with their own account; admins are the
  Clerk users marked {"role": "admin"} in public metadata. While Clerk is
  on it is the ONLY way in: the passwords above are ignored and password
  sessions are not accepted.
- API tokens (backend/tokens.py), sent as "Authorization: Bearer ...",
  act like a signed-in member: start and read runs, never manage.

A signed, HttpOnly cookie carries the role, the person's name (asked at
sign-in, for the activity log) and its expiry.
"""

import base64
import hashlib
import hmac
import os
import time

from fastapi import HTTPException, Request

from backend import clerk


COOKIE_NAME = "portal_session"
SESSION_SECONDS = 12 * 60 * 60
ROLES = ("member", "admin")


def is_enabled():
    """Is sign-in required to use the portal at all?"""
    return bool(os.getenv("PORTAL_PASSWORD")) or clerk.enabled()


def admin_enabled():
    return bool(os.getenv("ADMIN_PASSWORD")) or clerk.enabled()


def password_login_enabled():
    """Shared-password sign-in: only when Clerk is not configured."""
    if clerk.enabled():
        return False
    return bool(os.getenv("PORTAL_PASSWORD") or os.getenv("ADMIN_PASSWORD"))


def _key():
    secret = os.getenv("PORTAL_SECRET") or (
        os.getenv("PORTAL_PASSWORD", "") + "|" + os.getenv("ADMIN_PASSWORD", "")
    )
    return hashlib.sha256(f"sf-testhub::{secret}".encode()).digest()


def _sign(payload):
    return hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()


def create_token(role="member", name=None):
    expires = int(time.time()) + SESSION_SECONDS
    who = base64.urlsafe_b64encode((name or "").strip()[:60].encode()).decode()
    payload = base64.urlsafe_b64encode(f"{expires}:{role}:{who}".encode()).decode()
    return f"{payload}.{_sign(payload)}"


def _token_claims(token):
    """(role, name) from a valid, unexpired token, else (None, None)."""
    if not token or "." not in token:
        return None, None
    payload, signature = token.rsplit(".", 1)
    if not hmac.compare_digest(_sign(payload), signature):
        return None, None
    try:
        expires, role, who = (base64.urlsafe_b64decode(payload.encode()).decode().split(":") + [""])[:3]
        expires = int(expires)
        name = base64.urlsafe_b64decode(who.encode()).decode() if who else None
    except (ValueError, UnicodeDecodeError):
        return None, None
    if expires <= time.time() or role not in ROLES:
        return None, None
    # A password session only counts while password sign-in is in use and
    # that password is set: never alongside Clerk, and the signing key is
    # never a guessable default.
    if not password_login_enabled():
        return None, None
    if not os.getenv("ADMIN_PASSWORD" if role == "admin" else "PORTAL_PASSWORD"):
        return None, None
    return role, name or None


def token_role(token):
    """Role from a valid, unexpired token, else None."""
    return _token_claims(token)[0]


def _matches(password, env_name):
    expected = os.getenv(env_name, "")
    return bool(expected) and hmac.compare_digest(
        (password or "").encode(), expected.encode()
    )


def role_for_password(password):
    if not password_login_enabled():
        return None
    if _matches(password, "ADMIN_PASSWORD"):
        return "admin"
    if _matches(password, "PORTAL_PASSWORD"):
        return "member"
    return None


def clerk_identity(request: Request):
    """The Clerk user making the request ({role, name, email, user_id}), else None."""
    state = getattr(request, "state", None)
    if state is not None and hasattr(state, "clerk_identity"):
        return state.clerk_identity
    found = clerk.identify(request) if clerk.enabled() else None
    if state is not None:
        state.clerk_identity = found
    return found


def request_role(request: Request):
    role = token_role(request.cookies.get(COOKIE_NAME))
    if role:
        return role
    person = clerk_identity(request)
    return person["role"] if person else None


def request_name(request: Request):
    name = _token_claims(request.cookies.get(COOKIE_NAME))[1]
    if name or token_role(request.cookies.get(COOKIE_NAME)):
        return name
    person = clerk_identity(request)
    return person["name"] if person else None


def request_session_id(request: Request):
    person = clerk_identity(request)
    return person.get("session_id") if person else None


def request_email(request: Request):
    if token_role(request.cookies.get(COOKIE_NAME)):
        return None
    person = clerk_identity(request)
    return person["email"] if person else None


def _bearer(request: Request):
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return None


def api_token(request: Request):
    """The valid API token sent with the request ({id, name}), else None."""
    cached = getattr(request.state, "api_token", None)
    if cached:
        return cached
    raw = _bearer(request)
    if not raw:
        return None
    from backend import tokens

    found = tokens.verify(raw)
    if found:
        request.state.api_token = found
    return found


def is_authenticated(request: Request):
    if api_token(request):
        return True
    return not is_enabled() or request_role(request) is not None


def is_admin(request: Request):
    return admin_enabled() and request_role(request) == "admin"


def require_auth(request: Request):
    """FastAPI dependency: portal access."""
    if _bearer(request) and not api_token(request):
        raise HTTPException(status_code=401, detail="Invalid or revoked API token")
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Sign in required")


LOCKED_MESSAGE = (
    "Locked: set up Clerk sign-in (CLERK_PUBLISHABLE_KEY and CLERK_SECRET_KEY) or "
    "ADMIN_PASSWORD in Vercel (Settings > Environment Variables) and redeploy to "
    "manage orgs, schedules, alerts and tokens, then sign in as admin."
)


def can_manage(request):
    """Who may change setup: only signed-in admins (by ADMIN_PASSWORD or a
    Clerk admin). API tokens never may."""
    if getattr(request.state, "api_token", None) or _bearer(request):
        return False
    return admin_enabled() and request_role(request) == "admin"


def require_admin(request: Request):
    """FastAPI dependency: managing the portal."""
    if not admin_enabled():
        raise HTTPException(status_code=403, detail=LOCKED_MESSAGE)
    if not can_manage(request):
        raise HTTPException(status_code=403, detail="Admin sign-in required")
