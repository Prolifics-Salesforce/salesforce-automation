"""Named Salesforce org connections (Dev, QA, UAT, ...).

Stored in the database with the client secret encrypted; secrets never
leave the server. A connection defined by SF_* environment variables, if
present, is listed too (read-only, id "env").
"""

import os
import re
import time
from urllib.parse import urlparse

import requests

from backend import db, secretbox
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

ENV_ID = "env"
API_VERSION_RE = re.compile(r"^v\d{2,3}\.\d$")
NAME_RE = re.compile(r"^[\w .()\-]{2,60}$")
ENVIRONMENT_RE = re.compile(r"^[A-Za-z0-9_\-]{1,20}$")
CHECK_TIMEOUT = 15


class ConnectionError_(ValueError):
    """User-facing validation error."""


# ----------------------------------------------------------- validation

def normalise_login_url(url):
    url = (url or "").strip().rstrip("/")
    if url and "://" not in url:
        url = f"https://{url}"
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host.endswith(".salesforce.com"):
        raise ConnectionError_(
            "Login URL must be your org's My Domain URL, e.g. "
            "https://yourcompany.my.salesforce.com"
        )
    if host in ("login.salesforce.com", "test.salesforce.com"):
        raise ConnectionError_(
            "The client credentials flow needs your My Domain URL "
            "(…my.salesforce.com), not login/test.salesforce.com"
        )
    return f"https://{host}"


def validate(data, partial=False):
    """Clean and validate connection fields; raises ConnectionError_."""
    out = {}
    if not partial or "name" in data:
        name = (data.get("name") or "").strip()
        if not NAME_RE.match(name):
            raise ConnectionError_("Name must be 2–60 characters (letters, numbers, spaces, . - ( ))")
        out["name"] = name
    if not partial or "login_url" in data:
        out["login_url"] = normalise_login_url(data.get("login_url"))
    if not partial or "api_version" in data:
        version = (data.get("api_version") or "").strip()
        if not version.startswith("v"):
            version = f"v{version}"
        if not API_VERSION_RE.match(version):
            raise ConnectionError_("API version looks like v68.0")
        out["api_version"] = version
    if not partial or "client_id" in data:
        client_id = (data.get("client_id") or "").strip()
        if not 10 <= len(client_id) <= 255:
            raise ConnectionError_("Client ID (consumer key) is required")
        out["client_id"] = client_id
    if data.get("client_secret"):
        secret = data["client_secret"].strip()
        if not 8 <= len(secret) <= 255:
            raise ConnectionError_("Client secret looks too short")
        out["client_secret"] = secret
    elif not partial:
        raise ConnectionError_("Client secret (consumer secret) is required")
    if "environment" in data:
        env = (data.get("environment") or "").strip()
        if env and not ENVIRONMENT_RE.match(env):
            raise ConnectionError_("Environment label: up to 20 letters, numbers, - or _")
        out["environment"] = env.lower() or None
    if "is_default" in data:
        out["is_default"] = bool(data["is_default"])
    if "allow_writes" in data:
        out["allow_writes"] = bool(data["allow_writes"])
    return out


# --------------------------------------------------------------- reading

def _hint(client_id):
    return f"…{client_id[-6:]}" if client_id else None


def _public(row):
    return {
        "id": row["id"],
        "source": "database",
        "name": row["name"],
        "login_url": row["login_url"],
        "login_host": urlparse(row["login_url"]).hostname,
        "api_version": row["api_version"],
        "client_id_hint": _hint(row["client_id"]),
        "environment": row["environment"],
        "is_default": row["is_default"],
        "org_name": row["org_name"],
        "last_check_at": row["last_check_at"].isoformat() if row["last_check_at"] else None,
        "last_check_ok": row["last_check_ok"],
        "last_check_message": row["last_check_message"],
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
        "editable": True,
        # Edition as Salesforce reports it on the last check; production orgs
        # only run tests that create records when allow_writes is on.
        "org_type": row.get("org_type"),
        "is_production": row.get("is_production"),
        "allow_writes": bool(row.get("allow_writes")),
        "can_run_apex": row.get("can_run_apex"),
    }


def env_connection():
    if not (os.getenv("SF_CLIENT_ID") and os.getenv("SF_CLIENT_SECRET")):
        return None
    login_url = os.getenv("SF_LOGIN_URL", "")
    return {
        "id": ENV_ID,
        "source": "env",
        "name": "Server environment",
        "login_url": login_url,
        "login_host": urlparse(login_url).hostname,
        "api_version": os.getenv("SF_API_VERSION"),
        "client_id_hint": _hint(os.getenv("SF_CLIENT_ID")),
        "environment": os.getenv("SF_ENV"),
        "is_default": False,
        "org_name": None,
        "last_check_at": None,
        "last_check_ok": None,
        "last_check_message": None,
        "updated_at": None,
        "editable": False,
        "org_type": None,
        "is_production": None,
        "allow_writes": os.getenv("SF_ALLOW_PRODUCTION_WRITES") == "1",
        "can_run_apex": None,
    }


def list_connections():
    items = []
    if db.is_enabled():
        db.ensure_schema()
        with db._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sf_connections ORDER BY is_default DESC, name"
            ).fetchall()
        items = [_public(r) for r in rows]
    env = env_connection()
    if env:
        env["is_default"] = not any(i["is_default"] for i in items)
        items.append(env)
    return items


def any_configured():
    try:
        return bool(list_connections())
    except Exception:
        logger.exception("Could not list connections")
        return bool(env_connection())


def _row(conn_id):
    db.ensure_schema()
    with db._connect() as conn:
        return conn.execute(
            "SELECT * FROM sf_connections WHERE id = %s", (conn_id,)
        ).fetchone()


def get_public(conn_id):
    if str(conn_id) == ENV_ID:
        return env_connection()
    row = _row(int(conn_id)) if db.is_enabled() else None
    return _public(row) if row else None


def resolve(conn_id=None):
    """Credentials for a run: the given connection, else the default one.

    Returns None when nothing is configured (tests then use whatever the
    process environment provides). Raises ConnectionError_ for an unknown id.
    """
    if conn_id in (None, ""):
        if db.is_enabled():
            db.ensure_schema()
            with db._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM sf_connections ORDER BY is_default DESC, id LIMIT 1"
                ).fetchone()
            if row:
                return _credentials(row)
        return _env_credentials()

    if str(conn_id) == ENV_ID:
        creds = _env_credentials()
        if not creds:
            raise ConnectionError_("The server environment connection is not configured")
        return creds

    try:
        row = _row(int(conn_id)) if db.is_enabled() else None
    except ValueError:
        row = None
    if not row:
        raise ConnectionError_("Unknown Salesforce connection")
    return _credentials(row)


def _credentials(row):
    try:
        secret = secretbox.decrypt(row["client_secret_enc"])
    except secretbox.SecretError as exc:
        raise ConnectionError_(f"{row['name']}: {exc}") from exc
    return {
        "db_id": row["id"],
        "name": row["name"],
        "login_url": row["login_url"],
        "api_version": row["api_version"],
        "client_id": row["client_id"],
        "client_secret": secret,
        "environment": row["environment"],
        "allow_writes": bool(row.get("allow_writes")),
    }


def _env_credentials():
    env = env_connection()
    if not env:
        return None
    return {
        "db_id": None,
        "name": env["name"],
        "login_url": env["login_url"],
        "api_version": env["api_version"],
        "client_id": os.environ["SF_CLIENT_ID"],
        "client_secret": os.environ["SF_CLIENT_SECRET"],
        "environment": env["environment"],
        "allow_writes": env["allow_writes"],
    }


def run_env(creds):
    """Environment variables handed to the pytest process for a run."""
    if not creds:
        return {}
    env = {
        "SF_CLIENT_ID": creds["client_id"],
        "SF_CLIENT_SECRET": creds["client_secret"],
        "SF_LOGIN_URL": creds["login_url"],
        "SF_API_VERSION": creds["api_version"],
    }
    if creds.get("environment"):
        env["SF_ENV"] = creds["environment"]
    # Tests detect a production org themselves and then refuse to create or
    # change records unless the org allows it (conftest.py).
    env["SF_ALLOW_PRODUCTION_WRITES"] = "1" if creds.get("allow_writes") else "0"
    return env


# --------------------------------------------------------------- writing

def _require_db():
    if not db.is_enabled():
        raise ConnectionError_("A database is required to save connections")
    db.ensure_schema()


def create(data):
    _require_db()
    clean = validate(data)
    with db._connect() as conn:
        exists = conn.execute(
            "SELECT 1 FROM sf_connections WHERE lower(name) = lower(%s)", (clean["name"],)
        ).fetchone()
        if exists:
            raise ConnectionError_(f"A connection named '{clean['name']}' already exists")
        first = conn.execute("SELECT count(*) AS n FROM sf_connections").fetchone()["n"] == 0
        is_default = clean.get("is_default", False) or first
        if is_default:
            conn.execute("UPDATE sf_connections SET is_default = FALSE")
        row = conn.execute(
            """
            INSERT INTO sf_connections
                (name, login_url, api_version, client_id, client_secret_enc,
                 environment, is_default)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (
                clean["name"], clean["login_url"], clean["api_version"],
                clean["client_id"], secretbox.encrypt(clean["client_secret"]),
                clean.get("environment"), is_default,
            ),
        ).fetchone()
    return _public(row)


def update(conn_id, data):
    _require_db()
    clean = validate(data, partial=True)
    if not _row(conn_id):
        raise ConnectionError_("Unknown Salesforce connection")
    sets, params = [], []
    for field in ("name", "login_url", "api_version", "client_id", "environment", "allow_writes"):
        if field in clean:
            sets.append(f"{field} = %s")
            params.append(clean[field])
    if "client_secret" in clean:
        sets.append("client_secret_enc = %s")
        params.append(secretbox.encrypt(clean["client_secret"]))
    if any(k in clean for k in ("login_url", "client_id", "client_secret", "api_version")):
        # Credentials changed: the last check no longer applies.
        sets.append("last_check_ok = NULL, last_check_message = NULL, last_check_at = NULL")
    with db._connect() as conn:
        if "name" in clean:
            clash = conn.execute(
                "SELECT 1 FROM sf_connections WHERE lower(name) = lower(%s) AND id <> %s",
                (clean["name"], conn_id),
            ).fetchone()
            if clash:
                raise ConnectionError_(f"A connection named '{clean['name']}' already exists")
        if clean.get("is_default"):
            conn.execute("UPDATE sf_connections SET is_default = FALSE")
            sets.append("is_default = TRUE")
        sets.append("updated_at = now()")
        row = conn.execute(
            f"UPDATE sf_connections SET {', '.join(sets)} WHERE id = %s RETURNING *",
            params + [conn_id],
        ).fetchone()
    return _public(row)


def delete(conn_id):
    _require_db()
    with db._connect() as conn:
        row = conn.execute(
            "DELETE FROM sf_connections WHERE id = %s RETURNING is_default", (conn_id,)
        ).fetchone()
        if not row:
            raise ConnectionError_("Unknown Salesforce connection")
        if row["is_default"]:
            conn.execute(
                "UPDATE sf_connections SET is_default = TRUE "
                "WHERE id = (SELECT id FROM sf_connections ORDER BY id LIMIT 1)"
            )


def set_default(conn_id):
    _require_db()
    with db._connect() as conn:
        if not conn.execute("SELECT 1 FROM sf_connections WHERE id = %s", (conn_id,)).fetchone():
            raise ConnectionError_("Unknown Salesforce connection")
        conn.execute("UPDATE sf_connections SET is_default = (id = %s)", (conn_id,))


# --------------------------------------------------------------- checking

def check(login_url, api_version, client_id, client_secret):
    """Sign in with the client credentials flow and read the org name."""
    t0 = time.monotonic()
    try:
        token = requests.post(
            f"{login_url}/services/oauth2/token",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
            },
            timeout=CHECK_TIMEOUT,
        )
    except requests.RequestException as exc:
        return {"ok": False, "message": f"Could not reach {urlparse(login_url).hostname}: {exc.__class__.__name__}"}

    if token.status_code != 200:
        try:
            body = token.json()
            reason = body.get("error_description") or body.get("error") or token.text[:200]
        except ValueError:
            reason = f"HTTP {token.status_code}"
        return {"ok": False, "message": f"Sign-in failed: {reason}"}

    data = token.json()
    instance = data.get("instance_url", login_url)
    try:
        org = requests.get(
            f"{instance}/services/data/{api_version}/query",
            params={"q": "SELECT Name, OrganizationType, IsSandbox FROM Organization LIMIT 1"},
            headers={"Authorization": f"Bearer {data['access_token']}"},
            timeout=CHECK_TIMEOUT,
        )
    except requests.RequestException as exc:
        return {"ok": False, "message": f"Signed in, but the API call failed: {exc.__class__.__name__}"}

    latency = int((time.monotonic() - t0) * 1000)
    if org.status_code == 404:
        return {"ok": False, "message": f"Signed in, but API version {api_version} is not available on this org"}
    if org.status_code != 200:
        try:
            reason = org.json()[0].get("message")
        except (ValueError, IndexError, KeyError, AttributeError):
            reason = f"HTTP {org.status_code}"
        return {"ok": False, "message": f"Signed in, but the API call failed: {reason}"}

    record = (org.json().get("records") or [{}])[0]
    kind = "Sandbox" if record.get("IsSandbox") else record.get("OrganizationType") or "Org"
    production = not record.get("IsSandbox") and record.get("OrganizationType") != "Developer Edition"
    can_run_apex = _author_apex(instance, api_version, data["access_token"])
    return {
        "ok": True,
        "message": f"Connected to {record.get('Name', 'org')} ({kind}{', production' if production else ''}) in {latency} ms",
        "org_name": record.get("Name"),
        "org_type": kind,
        "is_production": production,
        "can_run_apex": can_run_apex,
        "latency_ms": latency,
    }


def _author_apex(instance, api_version, token):
    """Whether the signed-in user may run Apex tests (Author Apex); None if unknown."""
    try:
        r = requests.get(
            f"{instance}/services/data/{api_version}/query",
            params={"q": "SELECT PermissionsAuthorApex FROM UserPermissionAccess"},
            headers={"Authorization": f"Bearer {token}"},
            timeout=CHECK_TIMEOUT,
        )
        return bool(r.json()["records"][0]["PermissionsAuthorApex"]) if r.status_code == 200 else None
    except (requests.RequestException, ValueError, KeyError, IndexError):
        return None


def check_saved(conn_id):
    creds = resolve(conn_id)
    result = check(creds["login_url"], creds["api_version"], creds["client_id"], creds["client_secret"])
    if creds["db_id"]:
        with db._connect() as conn:
            conn.execute(
                """
                UPDATE sf_connections SET last_check_at = now(), last_check_ok = %s,
                    last_check_message = %s, org_name = COALESCE(%s, org_name),
                    org_type = COALESCE(%s, org_type), is_production = COALESCE(%s, is_production),
                    can_run_apex = COALESCE(%s, can_run_apex)
                WHERE id = %s
                """,
                (result["ok"], result["message"], result.get("org_name"), result.get("org_type"),
                 result.get("is_production"), result.get("can_run_apex"), creds["db_id"]),
            )
    return result


def check_draft(data, conn_id=None):
    """Check unsaved form values; a blank secret reuses the stored one."""
    clean = validate({
        **data,
        "name": data.get("name") or "Draft connection",
        "client_secret": data.get("client_secret") or "placeholder-secret",
    })
    secret = data.get("client_secret")
    if not secret:
        if conn_id is None:
            raise ConnectionError_("Client secret (consumer secret) is required")
        secret = resolve(conn_id)["client_secret"]
    return check(clean["login_url"], clean["api_version"], clean["client_id"], secret.strip())
