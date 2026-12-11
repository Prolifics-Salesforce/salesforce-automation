"""Sign-in with Clerk (optional): each person has their own login.

Turned on by two Vercel variables from the Clerk dashboard (API keys):
- CLERK_PUBLISHABLE_KEY  pk_test_... / pk_live_...  (public; sent to the browser)
- CLERK_SECRET_KEY       sk_test_... / sk_live_...  (secret; server only)

Roles come from Clerk, never from Vercel: a user whose public metadata is
{"role": "admin"} is an admin, everyone else who can sign in is a member.
Optional extras:
- CLERK_ADMIN_EMAILS      comma list of emails that are always admin
                          (a way in for the first admin).
- CLERK_ALLOWED_DOMAINS   comma list (e.g. prolifics.com): only these
                          email domains get in, even if Clerk lets others sign up.
- CLERK_AUTHORIZED_PARTIES comma list of site origins allowed to use the
                          session token (default: the site serving the request).

The browser sends Clerk's short-lived session token (a signed JWT) in the
X-Clerk-Token header (or Clerk's own __session cookie). It is checked here
against Clerk's public keys; the user's role, name and email come from
Clerk's Backend API and are cached for a minute.
"""

import base64
import logging
import os
import re
import threading
import time

import jwt
import requests

logger = logging.getLogger(__name__)

HEADER = "x-clerk-token"
COOKIE = "__session"
API_BASE = "https://api.clerk.com/v1"
USER_CACHE_SECONDS = 60
LEEWAY_SECONDS = 10
_USER_ID = re.compile(r"^user_[A-Za-z0-9]{10,64}$")

_lock = threading.Lock()
_jwks = {"client": None, "url": None}
_users = {}


def publishable_key():
    return (os.getenv("CLERK_PUBLISHABLE_KEY") or os.getenv("VITE_CLERK_PUBLISHABLE_KEY") or "").strip()


def _secret_key():
    return (os.getenv("CLERK_SECRET_KEY") or "").strip()


def frontend_api():
    """Clerk's Frontend API host, which is encoded in the publishable key."""
    key = publishable_key()
    match = re.match(r"^pk_(test|live)_([A-Za-z0-9+/=_-]+)$", key)
    if not match:
        return None
    encoded = match.group(2)
    try:
        host = base64.b64decode(encoded + "=" * (-len(encoded) % 4)).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None
    host = host.rstrip("$").strip()
    return host if re.match(r"^[A-Za-z0-9.-]+$", host) else None


def enabled():
    return bool(frontend_api() and _secret_key())


def issuer():
    return f"https://{frontend_api()}"


def _csv(name):
    return [p.strip().lower() for p in (os.getenv(name) or "").split(",") if p.strip()]


def _jwk_client():
    url = f"{issuer()}/.well-known/jwks.json"
    with _lock:
        if _jwks["url"] != url:
            _jwks["client"] = jwt.PyJWKClient(url, cache_keys=True, lifespan=3600, timeout=8)
            _jwks["url"] = url
        return _jwks["client"]


def _allowed_parties(request):
    configured = [p.rstrip("/") for p in _csv("CLERK_AUTHORIZED_PARTIES")]
    if configured:
        return set(configured)
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip().lower()
    return {f"https://{host}", f"http://{host}"} if host else set()


def verify_token(token, request):
    """The claims of a valid Clerk session token for this site, else None."""
    if not token or not enabled() or token.count(".") != 2:
        return None
    try:
        if jwt.get_unverified_header(token).get("alg") != "RS256":
            return None
        key = _jwk_client().get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            issuer=issuer(),
            leeway=LEEWAY_SECONDS,
            options={"require": ["exp", "iat", "iss", "sub"], "verify_aud": False},
        )
    except Exception as exc:  # expired, bad signature, keys unreachable...
        logger.info("Clerk token rejected: %s", type(exc).__name__)
        return None
    azp = (claims.get("azp") or "").rstrip("/").lower()
    if azp and azp not in _allowed_parties(request):
        logger.warning("Clerk token for another site rejected (azp %s)", azp)
        return None
    if claims.get("sts") == "pending":
        return None
    return claims


def _fetch_user(user_id):
    response = requests.get(
        f"{API_BASE}/users/{user_id}",
        headers={"Authorization": f"Bearer {_secret_key()}"},
        timeout=8,
    )
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.json()


def _profile(user):
    emails = user.get("email_addresses") or []
    primary = next((e for e in emails if e.get("id") == user.get("primary_email_address_id")), emails[0] if emails else {})
    email = (primary.get("email_address") or "").strip().lower() or None
    full = " ".join(p for p in (user.get("first_name"), user.get("last_name")) if p).strip()
    meta = user.get("public_metadata") or {}
    return {
        "email": email,
        "name": full or user.get("username") or email or user.get("id"),
        "meta_role": str(meta.get("role") or "").strip().lower(),
        "blocked": bool(user.get("banned") or user.get("locked")),
    }


def user_profile(user_id):
    """{email, name, meta_role, blocked} for a Clerk user (cached), or None if
    the user no longer exists. If Clerk can't be reached, the last known
    profile is used."""
    if not _USER_ID.match(user_id or ""):
        return None
    now = time.time()
    cached = _users.get(user_id)
    if cached and now - cached[0] < USER_CACHE_SECONDS:
        return cached[1]
    try:
        user = _fetch_user(user_id)
    except Exception:
        logger.exception("Could not read the Clerk user")
        return cached[1] if cached else {"email": None, "name": None, "meta_role": "", "blocked": False}
    profile = _profile(user) if user else None
    _users[user_id] = (now, profile)
    return profile


def role_for(profile):
    """'admin', 'member', or None (not allowed in)."""
    if not profile or profile["blocked"] or profile["meta_role"] in ("none", "blocked", "disabled"):
        return None
    email = profile["email"] or ""
    domains = _csv("CLERK_ALLOWED_DOMAINS")
    if domains and email.rsplit("@", 1)[-1] not in domains:
        return None
    if profile["meta_role"] == "admin" or (email and email in _csv("CLERK_ADMIN_EMAILS")):
        return "admin"
    return "member"


def identify(request):
    """{role, name, email, user_id} of the Clerk user making the request, else None."""
    if not enabled():
        return None
    token = (request.headers.get(HEADER) or "").strip() or request.cookies.get(COOKIE)
    claims = verify_token(token, request)
    if not claims:
        return None
    profile = user_profile(claims["sub"])
    role = role_for(profile)
    if not role:
        return None
    return {"role": role, "name": profile["name"], "email": profile["email"], "user_id": claims["sub"]}
