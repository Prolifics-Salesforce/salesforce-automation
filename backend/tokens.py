"""API tokens: let CI pipelines and scripts start runs and read results.

A token is shown once when created; only its SHA-256 hash is stored. It
is sent as "Authorization: Bearer <token>" and can do what a signed-in
member can (start and stop runs, read results) but never manage the
portal (orgs, schedules, alerts, tokens, browser-written tests).
"""

import hashlib
import secrets

from backend import db


TOKEN_PREFIX = "sfth_"


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create(name, created_by=None):
    name = (name or "").strip()
    if not name or len(name) > 60:
        raise ValueError("Give the token a name of 1-60 characters (e.g. 'GitHub Actions')")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    db.ensure_schema()
    with db._connect() as conn:
        row = conn.execute(
            "INSERT INTO api_tokens (name, token_hash, prefix, created_by) VALUES (%s, %s, %s, %s) "
            "RETURNING id, name, prefix, created_by, created_at",
            (name, _hash(token), token[:9], created_by),
        ).fetchone()
    return {**row, "token": token}


def list_all():
    if not db.is_enabled():
        return []
    db.ensure_schema()
    with db._connect() as conn:
        return conn.execute(
            "SELECT id, name, prefix, created_by, created_at, last_used_at, revoked_at "
            "FROM api_tokens ORDER BY revoked_at IS NOT NULL, id DESC"
        ).fetchall()


def revoke(token_id):
    with db._connect() as conn:
        row = conn.execute(
            "UPDATE api_tokens SET revoked_at = now() WHERE id = %s AND revoked_at IS NULL RETURNING name",
            (token_id,),
        ).fetchone()
    if not row:
        raise ValueError("Token not found or already revoked")
    return row["name"]


def verify(token):
    """The token's {id, name} when valid and not revoked, else None."""
    if not token or not token.startswith(TOKEN_PREFIX) or not db.is_enabled():
        return None
    db.ensure_schema()
    with db._connect() as conn:
        return conn.execute(
            "UPDATE api_tokens SET last_used_at = now() WHERE token_hash = %s AND revoked_at IS NULL "
            "RETURNING id, name",
            (_hash(token),),
        ).fetchone()
