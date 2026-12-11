"""Activity log: who did what in the portal, and when.

Every sign-in (and failed attempt), run started or stopped, and change to
orgs, schedules, alerts, API tokens, known issues and browser-written
tests is recorded with the person's name (asked at sign-in), their role
and IP address. Background jobs are recorded as "system".
"""

import json

from backend import db
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

FAILED_LOGIN_LIMIT = 10
FAILED_LOGIN_WINDOW_MIN = 15
RETENTION_DAYS = 180


def client_ip(request):
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else None)


def actor_of(request):
    """(name, role) of whoever made the request."""
    from backend import auth

    token = getattr(request.state, "api_token", None)
    if token:
        return f"API token: {token['name']}", "token"
    role = auth.request_role(request)
    name = auth.request_name(request)
    email = auth.request_email(request) if role else None
    if email and email != name:
        name = f"{name} ({email})" if name else email
    if not auth.is_enabled() and not role:
        return name or "Anyone with the link", "open"
    return name or (role or "unknown"), role


def record(request, action, target=None, detail=None):
    """Log an action taken through the portal. Never raises."""
    if not db.is_enabled():
        return
    try:
        actor, role = actor_of(request)
        _insert(actor, role, client_ip(request), action, target, detail)
    except Exception:
        logger.exception("Could not record activity %s", action)


def record_system(action, target=None, detail=None, actor="system"):
    if not db.is_enabled():
        return
    try:
        _insert(actor, "system", None, action, target, detail)
    except Exception:
        logger.exception("Could not record activity %s", action)


def _insert(actor, role, ip, action, target, detail):
    db.ensure_schema()
    with db._connect() as conn:
        conn.execute(
            "INSERT INTO activity_log (actor, role, ip, action, target, detail) VALUES (%s, %s, %s, %s, %s, %s)",
            (actor, role, ip, action, None if target is None else str(target)[:300],
             json.dumps(detail) if detail is not None else None),
        )


def recent(limit=100, offset=0, action=None):
    if not db.is_enabled():
        return [], 0
    db.ensure_schema()
    where, params = "", []
    if action:
        where = "WHERE action LIKE %s"
        params.append(action.rstrip("*") + "%")
    with db._connect() as conn:
        total = conn.execute(f"SELECT count(*) AS n FROM activity_log {where}", params).fetchone()["n"]
        rows = conn.execute(
            f"SELECT id, at, actor, role, ip, action, target, detail FROM activity_log {where} "
            "ORDER BY id DESC LIMIT %s OFFSET %s",
            params + [limit, offset],
        ).fetchall()
    return rows, total


def prune(days=RETENTION_DAYS):
    """Forget activity older than `days`."""
    if not db.is_enabled():
        return 0
    with db._connect() as conn:
        return conn.execute(
            "DELETE FROM activity_log WHERE at < now() - make_interval(days => %s)", (days,)
        ).rowcount


def too_many_failed_logins(ip):
    """True when this IP failed to sign in too often recently."""
    if not db.is_enabled() or not ip:
        return False
    db.ensure_schema()
    with db._connect() as conn:
        n = conn.execute(
            "SELECT count(*) AS n FROM activity_log WHERE action = 'auth.login_failed' AND ip = %s "
            "AND at > now() - make_interval(mins => %s)",
            (ip, FAILED_LOGIN_WINDOW_MIN),
        ).fetchone()["n"]
    return n >= FAILED_LOGIN_LIMIT
