"""Named ServiceNow instances (Dev, QA, ...) the ServiceNow tests run against.

Stored in the database with both passwords encrypted; they never leave the
server except to the test process of a run. An instance defined by SN_*
environment variables, if present, is listed too (read-only, id "env").

Production safety works like it does for Salesforce orgs: on a production
instance, tests marked `writes` (they create or change records) are skipped
unless an admin turns on "Allow tests that create records" for it. Whether
an instance is production comes from its glide.installation.production
property; a personal developer instance (devNNNN.service-now.com) is not,
and an instance we cannot tell about is treated as production.
"""

import os
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import requests

from backend import db, secretbox
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

ENV_ID = "env"
NAME_RE = re.compile(r"^[\w .()\-]{2,60}$")
ENVIRONMENT_RE = re.compile(r"^[A-Za-z0-9_\-]{1,20}$")
USER_RE = re.compile(r"^[^\s:]{1,100}$")
SYS_ID_RE = re.compile(r"^[0-9a-f]{32}$")
# Hosts ServiceNow serves instances from (keeps the check from calling anything else).
HOST_RE = re.compile(r"^[a-z0-9][a-z0-9\-]{0,62}\.(service-now\.com|servicenowservices\.com)$")
PDI_RE = re.compile(r"^dev\d+\.service-now\.com$")
CHECK_TIMEOUT = 15

# Records the tests create start with this (servicenow/snow/settings.py).
TEST_PREFIX = "ATF-PY:"
# Tables the sweeper cleans. (Catalog orders carry no test name; the
# service portal test deletes its request and items itself.)
SWEEP_TABLES = ["incident", "problem", "change_request"]
MIN_AGE_HOURS = 1


class InstanceError(ValueError):
    """User-facing validation error."""


# ----------------------------------------------------------- validation

def normalise_url(url):
    url = (url or "").strip().rstrip("/")
    if url and "://" not in url:
        url = f"https://{url}"
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if (parsed.scheme != "https" or not HOST_RE.match(host) or parsed.port
            or parsed.username or parsed.password):
        raise InstanceError(
            "Instance URL looks like https://yourcompany.service-now.com "
            "(or a developer instance such as https://dev12345.service-now.com)"
        )
    return f"https://{host}"


def is_developer_host(url):
    return bool(PDI_RE.match(urlparse(url or "").hostname or ""))


def _password(value, label):
    value = (value or "").strip()
    if not 1 <= len(value) <= 255:
        raise InstanceError(f"{label} is required")
    return value


def validate(data, partial=False):
    out = {}
    if not partial or "name" in data:
        name = (data.get("name") or "").strip()
        if not NAME_RE.match(name):
            raise InstanceError("Name must be 2–60 characters (letters, numbers, spaces, . - ( ))")
        out["name"] = name
    if not partial or "instance_url" in data:
        out["instance_url"] = normalise_url(data.get("instance_url"))
    if not partial or "api_user" in data:
        user = (data.get("api_user") or "").strip()
        if not USER_RE.match(user):
            raise InstanceError("API user name is required (no spaces)")
        out["api_user"] = user
    if data.get("api_password"):
        out["api_password"] = _password(data["api_password"], "API password")
    elif not partial:
        raise InstanceError("API password is required")
    if "ui_user" in data:
        user = (data.get("ui_user") or "").strip()
        if user and not USER_RE.match(user):
            raise InstanceError("Browser test user name cannot contain spaces")
        out["ui_user"] = user or None
    if data.get("ui_password"):
        out["ui_password"] = _password(data["ui_password"], "Browser test password")
    if "atf_suite_id" in data:
        suite = (data.get("atf_suite_id") or "").strip().lower()
        if suite and not SYS_ID_RE.match(suite):
            raise InstanceError("ATF suite sys_id is 32 letters and digits (copy it from the suite record)")
        out["atf_suite_id"] = suite or None
    if "environment" in data:
        env = (data.get("environment") or "").strip()
        if env and not ENVIRONMENT_RE.match(env):
            raise InstanceError("Environment label: up to 20 letters, numbers, - or _")
        out["environment"] = env.lower() or None
    if "is_default" in data:
        out["is_default"] = bool(data["is_default"])
    if "allow_writes" in data:
        out["allow_writes"] = bool(data["allow_writes"])
    return out


# --------------------------------------------------------------- reading

def _effective_production(row):
    """True / False. A developer instance (devNNNN.service-now.com) is never
    production, even though ServiceNow sets glide.installation.production on
    them; for any other instance, unknown counts as production."""
    if is_developer_host(row.get("instance_url")):
        return False
    if row.get("is_production") is not None:
        return bool(row["is_production"])
    return not is_developer_host(row.get("instance_url"))


def _public(row):
    return {
        "id": row["id"],
        "platform": "servicenow",
        "source": "database",
        "name": row["name"],
        "instance_url": row["instance_url"],
        "host": urlparse(row["instance_url"]).hostname,
        "api_user": row["api_user"],
        "ui_user": row["ui_user"],
        "has_ui_password": bool(row["ui_password_enc"]),
        "atf_suite_id": row["atf_suite_id"],
        "environment": row["environment"],
        "is_default": row["is_default"],
        "allow_writes": bool(row["allow_writes"]),
        "is_production": row["is_production"],
        "treated_as_production": _effective_production(row),
        "developer_instance": is_developer_host(row["instance_url"]),
        "instance_name": row["instance_name"],
        "last_check_at": row["last_check_at"].isoformat() if row["last_check_at"] else None,
        "last_check_ok": row["last_check_ok"],
        "last_check_message": row["last_check_message"],
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
        "editable": True,
    }


def env_instance():
    url = (os.getenv("SN_INSTANCE") or "").strip().rstrip("/")
    if not (url and os.getenv("SN_USER") and os.getenv("SN_PASSWORD")):
        return None
    row = {
        "instance_url": url, "is_production": None,
        "allow_writes": os.getenv("SN_ALLOW_PRODUCTION_WRITES") == "1",
    }
    return {
        "id": ENV_ID,
        "platform": "servicenow",
        "source": "env",
        "name": "Server environment",
        "instance_url": url,
        "host": urlparse(url).hostname,
        "api_user": os.getenv("SN_USER"),
        "ui_user": os.getenv("SN_UI_USER") or None,
        "has_ui_password": bool(os.getenv("SN_UI_PASSWORD")),
        "atf_suite_id": os.getenv("SN_ATF_SUITE_SYS_ID") or None,
        "environment": os.getenv("SN_ENV"),
        "is_default": False,
        "allow_writes": row["allow_writes"],
        "is_production": None,
        "treated_as_production": _effective_production(row),
        "developer_instance": is_developer_host(url),
        "instance_name": None,
        "last_check_at": None,
        "last_check_ok": None,
        "last_check_message": None,
        "updated_at": None,
        "editable": False,
    }


def list_instances():
    items = []
    if db.is_enabled():
        db.ensure_schema()
        with db._connect() as conn:
            rows = conn.execute("SELECT * FROM sn_instances ORDER BY is_default DESC, name").fetchall()
        items = [_public(r) for r in rows]
    env = env_instance()
    if env:
        env["is_default"] = not any(i["is_default"] for i in items)
        items.append(env)
    return items


def _row(instance_id):
    db.ensure_schema()
    with db._connect() as conn:
        return conn.execute("SELECT * FROM sn_instances WHERE id = %s", (instance_id,)).fetchone()


def get_public(instance_id):
    if str(instance_id) == ENV_ID:
        return env_instance()
    try:
        row = _row(int(instance_id)) if db.is_enabled() else None
    except ValueError:
        row = None
    return _public(row) if row else None


def resolve(instance_id=None):
    """Credentials for a run: the given instance, else the default one.

    Raises InstanceError when there is none, or for an unknown id.
    """
    if instance_id in (None, ""):
        if db.is_enabled():
            db.ensure_schema()
            with db._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM sn_instances ORDER BY is_default DESC, id LIMIT 1"
                ).fetchone()
            if row:
                return _credentials(row)
        creds = _env_credentials()
        if not creds:
            raise InstanceError("No ServiceNow instance is set up yet. An admin adds one in Settings.")
        return creds
    if str(instance_id) == ENV_ID:
        creds = _env_credentials()
        if not creds:
            raise InstanceError("The server environment instance is not configured")
        return creds
    try:
        row = _row(int(instance_id)) if db.is_enabled() else None
    except ValueError:
        row = None
    if not row:
        raise InstanceError("Unknown ServiceNow instance")
    return _credentials(row)


def _decrypt(row, column):
    if not row.get(column):
        return None
    try:
        return secretbox.decrypt(row[column])
    except secretbox.SecretError as exc:
        raise InstanceError(f"{row['name']}: {exc}") from exc


def _credentials(row):
    return {
        "db_id": row["id"],
        "name": row["name"],
        "instance_url": row["instance_url"],
        "api_user": row["api_user"],
        "api_password": _decrypt(row, "api_password_enc"),
        "ui_user": row["ui_user"],
        "ui_password": _decrypt(row, "ui_password_enc"),
        "atf_suite_id": row["atf_suite_id"],
        "environment": row["environment"],
        "allow_writes": bool(row["allow_writes"]),
        "production": _effective_production(row),
    }


def _env_credentials():
    env = env_instance()
    if not env:
        return None
    return {
        "db_id": None,
        "name": env["name"],
        "instance_url": env["instance_url"],
        "api_user": os.environ["SN_USER"],
        "api_password": os.environ["SN_PASSWORD"],
        "ui_user": os.getenv("SN_UI_USER") or None,
        "ui_password": os.getenv("SN_UI_PASSWORD") or None,
        "atf_suite_id": env["atf_suite_id"],
        "environment": env["environment"],
        "allow_writes": env["allow_writes"],
        "production": env["treated_as_production"],
    }


def ref(creds):
    """The instance itself (its id, or 'env'), so a run keeps using it."""
    return creds.get("db_id") or ENV_ID


def run_env(creds):
    """Environment variables handed to the pytest process of a ServiceNow run."""
    env = {
        "SN_INSTANCE": creds["instance_url"],
        "SN_USER": creds["api_user"],
        "SN_PASSWORD": creds["api_password"],
        "SN_BLOCK_WRITES": "1" if creds.get("production") and not creds.get("allow_writes") else "0",
    }
    if creds.get("ui_user"):
        env["SN_UI_USER"] = creds["ui_user"]
    if creds.get("ui_password"):
        env["SN_UI_PASSWORD"] = creds["ui_password"]
    if creds.get("atf_suite_id"):
        env["SN_ATF_SUITE_SYS_ID"] = creds["atf_suite_id"]
    if creds.get("environment"):
        env["SN_ENV"] = creds["environment"]
    return env


# --------------------------------------------------------------- writing

def _require_db():
    if not db.is_enabled():
        raise InstanceError("A database is required to save instances")
    db.ensure_schema()


def create(data):
    _require_db()
    clean = validate(data)
    with db._connect() as conn:
        if conn.execute("SELECT 1 FROM sn_instances WHERE lower(name) = lower(%s)", (clean["name"],)).fetchone():
            raise InstanceError(f"An instance named '{clean['name']}' already exists")
        first = conn.execute("SELECT count(*) AS n FROM sn_instances").fetchone()["n"] == 0
        is_default = clean.get("is_default", False) or first
        if is_default:
            conn.execute("UPDATE sn_instances SET is_default = FALSE")
        row = conn.execute(
            """
            INSERT INTO sn_instances
                (name, instance_url, api_user, api_password_enc, ui_user, ui_password_enc,
                 atf_suite_id, environment, is_default)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (
                clean["name"], clean["instance_url"], clean["api_user"],
                secretbox.encrypt(clean["api_password"]), clean.get("ui_user"),
                secretbox.encrypt(clean["ui_password"]) if clean.get("ui_password") else None,
                clean.get("atf_suite_id"), clean.get("environment"), is_default,
            ),
        ).fetchone()
    return _public(row)


def update(instance_id, data):
    _require_db()
    clean = validate(data, partial=True)
    if not _row(instance_id):
        raise InstanceError("Unknown ServiceNow instance")
    sets, params = [], []
    for field in ("name", "instance_url", "api_user", "ui_user", "atf_suite_id", "environment", "allow_writes"):
        if field in clean:
            sets.append(f"{field} = %s")
            params.append(clean[field])
    if "api_password" in clean:
        sets.append("api_password_enc = %s")
        params.append(secretbox.encrypt(clean["api_password"]))
    if "ui_password" in clean:
        sets.append("ui_password_enc = %s")
        params.append(secretbox.encrypt(clean["ui_password"]))
    if "ui_user" in clean and not clean["ui_user"] and "ui_password" not in clean:
        sets.append("ui_password_enc = NULL")  # no browser user: no browser password either
    if any(k in clean for k in ("instance_url", "api_user", "api_password")):
        sets.append("last_check_ok = NULL, last_check_message = NULL, last_check_at = NULL")
    if "instance_url" in clean:
        sets.append("is_production = NULL, instance_name = NULL")
    with db._connect() as conn:
        if "name" in clean and conn.execute(
            "SELECT 1 FROM sn_instances WHERE lower(name) = lower(%s) AND id <> %s",
            (clean["name"], instance_id),
        ).fetchone():
            raise InstanceError(f"An instance named '{clean['name']}' already exists")
        if clean.get("is_default"):
            conn.execute("UPDATE sn_instances SET is_default = FALSE")
            sets.append("is_default = TRUE")
        sets.append("updated_at = now()")
        row = conn.execute(
            f"UPDATE sn_instances SET {', '.join(sets)} WHERE id = %s RETURNING *",
            params + [instance_id],
        ).fetchone()
    return _public(row)


def delete(instance_id):
    _require_db()
    with db._connect() as conn:
        row = conn.execute(
            "DELETE FROM sn_instances WHERE id = %s RETURNING is_default", (instance_id,)
        ).fetchone()
        if not row:
            raise InstanceError("Unknown ServiceNow instance")
        if row["is_default"]:
            conn.execute(
                "UPDATE sn_instances SET is_default = TRUE "
                "WHERE id = (SELECT id FROM sn_instances ORDER BY id LIMIT 1)"
            )


def set_default(instance_id):
    _require_db()
    with db._connect() as conn:
        if not conn.execute("SELECT 1 FROM sn_instances WHERE id = %s", (instance_id,)).fetchone():
            raise InstanceError("Unknown ServiceNow instance")
        conn.execute("UPDATE sn_instances SET is_default = (id = %s)", (instance_id,))


# --------------------------------------------------------------- checking

def _looks_asleep(response):
    if "json" in response.headers.get("Content-Type", ""):
        return False
    body = response.text[:4000].lower()
    return "hibernat" in body or "instance is waking" in body or "developer.servicenow.com" in body


ASLEEP = ("The instance is asleep (developer instances hibernate when unused). Wake it at "
          "developer.servicenow.com, then check again.")


def check(instance_url, user, password):
    """Sign in with the API user, read a table, and tell whether it is production."""
    t0 = time.monotonic()
    session = requests.Session()
    session.auth = (user, password)
    session.headers.update({"Accept": "application/json"})
    host = urlparse(instance_url).hostname
    try:
        r = session.get(f"{instance_url}/api/now/table/incident",
                        params={"sysparm_limit": 1, "sysparm_fields": "sys_id"},
                        timeout=CHECK_TIMEOUT, allow_redirects=False)
    except requests.RequestException as exc:
        return {"ok": False, "message": f"Could not reach {host}: {exc.__class__.__name__}"}
    if r.status_code in (301, 302, 303, 307, 308) or _looks_asleep(r):
        return {"ok": False, "asleep": True, "message": ASLEEP}
    if r.status_code == 401:
        return {"ok": False, "message": "Sign-in failed: wrong API user name or password"}
    if r.status_code == 403:
        return {"ok": False, "message": "Signed in, but this user may not read incidents (needs the itil role)"}
    if r.status_code != 200:
        return {"ok": False, "message": f"The instance answered HTTP {r.status_code}"}

    production, instance_name = None, None
    try:
        props = session.get(
            f"{instance_url}/api/now/table/sys_properties",
            params={"sysparm_query": "nameINglide.installation.production,instance_name",
                    "sysparm_fields": "name,value", "sysparm_limit": 5},
            timeout=CHECK_TIMEOUT,
        )
        if props.status_code == 200:
            values = {p["name"]: p["value"] for p in props.json().get("result", [])}
            if "glide.installation.production" in values:
                production = values["glide.installation.production"].strip().lower() == "true"
            instance_name = values.get("instance_name") or None
    except (requests.RequestException, ValueError, KeyError):
        pass
    if is_developer_host(instance_url):
        production = False  # personal developer instances report "production" too

    latency = int((time.monotonic() - t0) * 1000)
    kind = ("production" if production else "not production") if production is not None \
        else "production status unknown, treated as production"
    return {
        "ok": True,
        "message": f"Connected to {instance_name or host} ({kind}) in {latency} ms",
        "instance_name": instance_name,
        "is_production": production,
        "latency_ms": latency,
    }


def check_saved(instance_id):
    creds = resolve(instance_id)
    result = check(creds["instance_url"], creds["api_user"], creds["api_password"])
    if creds["db_id"]:
        with db._connect() as conn:
            conn.execute(
                """
                UPDATE sn_instances SET last_check_at = now(), last_check_ok = %s,
                    last_check_message = %s, instance_name = COALESCE(%s, instance_name),
                    is_production = COALESCE(%s, is_production)
                WHERE id = %s
                """,
                (result["ok"], result["message"], result.get("instance_name"),
                 result.get("is_production"), creds["db_id"]),
            )
    return result


def check_draft(data, instance_id=None):
    """Check unsaved form values; a blank password reuses the stored one."""
    clean = validate({**data, "name": data.get("name") or "Draft instance",
                      "api_password": data.get("api_password") or "placeholder"})
    password = (data.get("api_password") or "").strip()
    if not password:
        if instance_id is None:
            raise InstanceError("API password is required")
        password = resolve(instance_id)["api_password"]
    return check(clean["instance_url"], clean["api_user"], password)


# --------------------------------------------------------------- cleanup

def sweep(instance_id, min_age_hours=MIN_AGE_HOURS):
    """Delete records the tests left behind: named 'ATF-PY: …', created by the
    test users, more than an hour ago. Returns {table: count}."""
    creds = resolve(instance_id)
    if creds["production"] and not creds["allow_writes"]:
        return {}
    users = sorted({u for u in (creds["api_user"], creds.get("ui_user")) if u})
    before = (datetime.now(timezone.utc) - timedelta(hours=min_age_hours)).strftime("%Y-%m-%d %H:%M:%S")
    session = requests.Session()
    session.auth = (creds["api_user"], creds["api_password"])
    session.headers.update({"Accept": "application/json"})
    base = creds["instance_url"]
    deleted = {}
    for table in SWEEP_TABLES:
        query = (f"short_descriptionSTARTSWITH{TEST_PREFIX}^sys_created_byIN{','.join(users)}"
                 f"^sys_created_on<{before}")
        try:
            r = session.get(f"{base}/api/now/table/{table}",
                            params={"sysparm_query": query, "sysparm_fields": "sys_id", "sysparm_limit": 200},
                            timeout=CHECK_TIMEOUT)
            if r.status_code != 200 or _looks_asleep(r):
                continue
            ids = [row["sys_id"] for row in r.json().get("result", [])]
        except (requests.RequestException, ValueError, KeyError) as exc:
            logger.warning("ServiceNow sweeper could not query %s: %s", table, exc)
            continue
        removed = 0
        for sys_id in ids:
            try:
                d = session.delete(f"{base}/api/now/table/{table}/{sys_id}", timeout=CHECK_TIMEOUT)
                removed += d.status_code in (200, 204)
            except requests.RequestException:
                continue
        if removed:
            deleted[table] = removed
    return deleted


def sweep_all():
    report = {}
    for inst in list_instances():
        if inst["treated_as_production"] and not inst["allow_writes"]:
            continue  # tests never write there
        try:
            report[f"ServiceNow: {inst['name']}"] = sweep(inst["id"])
        except Exception as exc:
            logger.warning("ServiceNow sweeper skipped %s: %s", inst["name"], exc)
            report[f"ServiceNow: {inst['name']}"] = f"error: {exc}"
    return report
