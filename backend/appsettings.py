"""Small key/value settings kept in the database (app_settings table).

Secret values (an alert webhook address) are stored encrypted with
secretbox, like org client secrets.
"""

import json
import secrets as _secrets

from backend import db, secretbox


def get(key, default=None):
    if not db.is_enabled():
        return default
    db.ensure_schema()
    with db._connect() as conn:
        row = conn.execute("SELECT value FROM app_settings WHERE key = %s", (key,)).fetchone()
    return row["value"] if row else default


def put(key, value):
    db.ensure_schema()
    with db._connect() as conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value) VALUES (%s, %s)
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()
            """,
            (key, json.dumps(value)),
        )


def claim_interval(key, seconds):
    """True for exactly one caller per `seconds` (across serverless
    instances): used for jobs that run every so often, e.g. the sweeper."""
    db.ensure_schema()
    with db._connect() as conn:
        row = conn.execute(
            """
            INSERT INTO app_settings (key, value) VALUES (%s, to_jsonb(now()))
            ON CONFLICT (key) DO UPDATE SET value = to_jsonb(now()), updated_at = now()
              WHERE app_settings.updated_at <= now() - make_interval(secs => %s)
            RETURNING key
            """,
            (key, seconds),
        ).fetchone()
    return bool(row)


def server_secret():
    """A random secret shared by every instance of this deployment, made on
    first use. Signs the requests the worker sends to itself."""
    db.ensure_schema()
    with db._connect() as conn:
        conn.execute(
            "INSERT INTO app_settings (key, value) VALUES ('server_secret', %s) ON CONFLICT (key) DO NOTHING",
            (json.dumps(_secrets.token_hex(32)),),
        )
        return conn.execute("SELECT value FROM app_settings WHERE key = 'server_secret'").fetchone()["value"]


def get_secret(key):
    value = get(key)
    if not value:
        return None
    try:
        return secretbox.decrypt(value)
    except secretbox.SecretError:
        return None


def put_secret(key, value):
    put(key, secretbox.encrypt(value) if value else None)
