"""Optional portal login.

Disabled unless PORTAL_PASSWORD is set. When enabled, POST /api/auth/login
with the password sets a signed, HttpOnly session cookie that every
protected endpoint requires.
"""

import base64
import hashlib
import hmac
import os
import time

from fastapi import HTTPException, Request


COOKIE_NAME = "portal_session"
SESSION_SECONDS = 12 * 60 * 60


def is_enabled():
    return bool(os.getenv("PORTAL_PASSWORD"))


def _key():
    secret = os.getenv("PORTAL_SECRET") or os.getenv("PORTAL_PASSWORD", "")
    return hashlib.sha256(f"sf-testhub::{secret}".encode()).digest()


def _sign(payload):
    return hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()


def create_token():
    expires = str(int(time.time()) + SESSION_SECONDS)
    payload = base64.urlsafe_b64encode(expires.encode()).decode()
    return f"{payload}.{_sign(payload)}"


def verify_token(token):
    if not token or "." not in token:
        return False
    payload, signature = token.rsplit(".", 1)
    if not hmac.compare_digest(_sign(payload), signature):
        return False
    try:
        expires = int(base64.urlsafe_b64decode(payload.encode()).decode())
    except (ValueError, UnicodeDecodeError):
        return False
    return expires > time.time()


def check_password(password):
    expected = os.getenv("PORTAL_PASSWORD", "")
    return bool(expected) and hmac.compare_digest(
        (password or "").encode(), expected.encode()
    )


def is_authenticated(request: Request):
    return not is_enabled() or verify_token(request.cookies.get(COOKIE_NAME))


def require_auth(request: Request):
    """FastAPI dependency for protected endpoints."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Sign in required")
