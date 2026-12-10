"""Portal sign-in with two roles.

- PORTAL_PASSWORD (optional): when set, everyone must sign in to view the
  portal or run tests ("member"). When unset, the portal is open.
- ADMIN_PASSWORD: signing in with it gives the "admin" role, required to
  manage Salesforce connections and browser-written tests. When unset,
  nothing can be managed from the browser.

A signed, HttpOnly cookie carries the role and its expiry.
"""

import base64
import hashlib
import hmac
import os
import time

from fastapi import HTTPException, Request


COOKIE_NAME = "portal_session"
SESSION_SECONDS = 12 * 60 * 60
ROLES = ("member", "admin")


def is_enabled():
    """Is sign-in required to use the portal at all?"""
    return bool(os.getenv("PORTAL_PASSWORD"))


def admin_enabled():
    return bool(os.getenv("ADMIN_PASSWORD"))


def _key():
    secret = os.getenv("PORTAL_SECRET") or (
        os.getenv("PORTAL_PASSWORD", "") + "|" + os.getenv("ADMIN_PASSWORD", "")
    )
    return hashlib.sha256(f"sf-testhub::{secret}".encode()).digest()


def _sign(payload):
    return hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()


def create_token(role="member"):
    expires = int(time.time()) + SESSION_SECONDS
    payload = base64.urlsafe_b64encode(f"{expires}:{role}".encode()).decode()
    return f"{payload}.{_sign(payload)}"


def token_role(token):
    """Role from a valid, unexpired token, else None."""
    if not token or "." not in token:
        return None
    payload, signature = token.rsplit(".", 1)
    if not hmac.compare_digest(_sign(payload), signature):
        return None
    try:
        expires, _, role = base64.urlsafe_b64decode(payload.encode()).decode().partition(":")
        expires = int(expires)
    except (ValueError, UnicodeDecodeError):
        return None
    if expires <= time.time() or role not in ROLES:
        return None
    return role


def _matches(password, env_name):
    expected = os.getenv(env_name, "")
    return bool(expected) and hmac.compare_digest(
        (password or "").encode(), expected.encode()
    )


def role_for_password(password):
    if _matches(password, "ADMIN_PASSWORD"):
        return "admin"
    if _matches(password, "PORTAL_PASSWORD"):
        return "member"
    return None


def request_role(request: Request):
    return token_role(request.cookies.get(COOKIE_NAME))


def is_authenticated(request: Request):
    return not is_enabled() or request_role(request) is not None


def is_admin(request: Request):
    return admin_enabled() and request_role(request) == "admin"


def require_auth(request: Request):
    """FastAPI dependency: portal access."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Sign in required")


def can_manage(request):
    """Who may change setup (orgs). Without ADMIN_PASSWORD the portal is
    open: everyone with access may. With it, only signed-in admins."""
    if not admin_enabled():
        return is_authenticated(request)
    return request_role(request) == "admin"


def require_admin(request: Request):
    """FastAPI dependency: managing connections."""
    if not can_manage(request):
        raise HTTPException(status_code=403, detail="Admin sign-in required")
