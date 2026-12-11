import os
import platform
import time
import xml.etree.ElementTree as ET
from typing import List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

from backend import (
    activity, alerts, apex, appsettings, auth, catalog, clerk, connections, custom_tests, db, runs,
    schedules, secretbox, sn_instances, sweeper, tokens, worker,
)
from backend.test_runner import DEFAULT_TIMEOUT, run_tests
from framework.config.settings import settings
from framework.services.apex_test_service import ApexError
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

APP_VERSION = "6.0.0"

app = FastAPI(
    title="SF TestHub API",
    description="Run and track the Salesforce and ServiceNow test suites.",
    version=APP_VERSION,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        o.strip() for o in os.getenv(
            "CORS_ORIGINS", "http://localhost:5173"
        ).split(",") if o.strip()
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def no_store_api_responses(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/") and "cache-control" not in response.headers:
        response.headers["Cache-Control"] = "no-store"
    return response


@app.on_event("startup")
def _start_background_ticker():
    # Vercel runs the tick from a cron job; a local server ticks itself.
    worker.start_local_ticker()


public = APIRouter(prefix="/api")
protected = APIRouter(prefix="/api", dependencies=[Depends(auth.require_auth)])
admin = APIRouter(prefix="/api", dependencies=[Depends(auth.require_auth), Depends(auth.require_admin)])


def _salesforce_configured():
    return connections.any_configured()


def _iso(row):
    out = dict(row)
    for key in ("started_at", "finished_at", "synced_at"):
        if out.get(key) is not None:
            out[key] = out[key].isoformat()
    return out


def _require_db():
    if not db.is_enabled():
        raise HTTPException(status_code=503, detail="Database is not configured")


# ---------------------------------------------------------------- public

@public.get("")
def home():
    return {"message": "SF TestHub API is running", "version": APP_VERSION}


@public.get("/health")
def health_check():
    database = db.check_connection()
    return {
        "status": "healthy",
        "service": "SF TestHub API",
        "version": APP_VERSION,
        "database": (
            "not_configured" if database is None
            else "connected" if database
            else "error"
        ),
        "salesforce_configured": _salesforce_configured(),
        "servicenow_configured": _servicenow_configured(),
    }


def _servicenow_configured():
    try:
        return bool(sn_instances.list_instances())
    except Exception:
        logger.exception("Could not list ServiceNow instances")
        return bool(sn_instances.env_instance())


class LoginRequest(BaseModel):
    password: str = Field(..., max_length=256)
    name: Optional[str] = Field(default=None, max_length=60)


def _session(request, role=None):
    role = role or auth.request_role(request)
    authenticated = not auth.is_enabled() or role is not None
    return {
        "auth_enabled": auth.is_enabled(),
        "authenticated": authenticated,
        "admin_enabled": auth.admin_enabled(),
        "is_admin": auth.admin_enabled() and role == "admin",
        # Only signed-in admins manage the portal, and only once
        # ADMIN_PASSWORD is set; until then setup is locked for everyone.
        "can_manage": auth.admin_enabled() and role == "admin",
        "admin_locked": not auth.admin_enabled(),
        "locked_message": auth.LOCKED_MESSAGE if not auth.admin_enabled() else None,
        "browser_tests": custom_tests.enabled(),
        "role": role,
        "name": auth.request_name(request) if role else None,
        "email": auth.request_email(request) if role else None,
        # Sign-in methods the login page offers.
        "password_login": auth.password_login_enabled(),
        "clerk_publishable_key": clerk.publishable_key() if clerk.enabled() else None,
    }


@public.get("/auth/session")
def session(request: Request):
    return _session(request)


@public.post("/auth/login")
def login(body: LoginRequest, request: Request, response: Response):
    ip = activity.client_ip(request)
    if activity.too_many_failed_logins(ip):
        raise HTTPException(status_code=429, detail="Too many failed sign-ins. Try again in 15 minutes.")
    if clerk.enabled():
        raise HTTPException(status_code=403, detail="Password sign-in is turned off. Sign in with your account.")
    role = auth.role_for_password(body.password)
    name = (body.name or "").strip() or None
    if not role:
        time.sleep(1)  # slow down guessing
        activity.record(request, "auth.login_failed", detail={"name": name})
        raise HTTPException(status_code=401, detail="Incorrect password")
    token = auth.create_token(role, name)
    request.cookies[auth.COOKIE_NAME] = token
    activity.record(request, "auth.login", detail={"role": role})
    response.set_cookie(
        auth.COOKIE_NAME,
        token,
        max_age=auth.SESSION_SECONDS,
        httponly=True,
        secure=request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto") == "https",
        samesite="lax",
        path="/",
    )
    return _session(request, role)


_seen_sessions = {}


@public.post("/auth/signed-in")
def clerk_signed_in(request: Request):
    """Called by the browser after a Clerk sign-in: records it in the
    activity log (once per Clerk session) and returns the portal session."""
    role = auth.request_role(request)
    sid = auth.request_session_id(request)
    if role and sid and sid not in _seen_sessions:
        if len(_seen_sessions) > 5000:
            _seen_sessions.clear()
        _seen_sessions[sid] = time.time()
        activity.record(request, "auth.login", detail={"role": role, "method": "clerk"})
    return _session(request, role)


@public.post("/auth/logout")
def logout(request: Request, response: Response):
    if auth.request_role(request):
        activity.record(request, "auth.logout")
    response.delete_cookie(auth.COOKIE_NAME, path="/")
    return {"authenticated": False}


# ------------------------------------------------------------- protected

@protected.get("/config")
def get_config():
    orgs = connections.list_connections()
    default = next((c for c in orgs if c["is_default"]), None)
    login_host = (default or {}).get("login_host") or ""
    database = db.check_connection()
    return {
        "app_version": APP_VERSION,
        "environment": (default or {}).get("environment") or settings.environment,
        "salesforce": {
            "configured": bool(orgs),
            "default_org": (default or {}).get("name"),
            "login_host": login_host,
            "org_type": (
                "Sandbox" if ".sandbox." in login_host
                else "Production / Developer" if login_host.endswith("my.salesforce.com")
                else "Unknown"
            ),
            "api_version": (default or {}).get("api_version"),
            "timeout_s": settings.timeout,
        },
        "servicenow": _servicenow_config(),
        "database": {
            "status": (
                "not_configured" if database is None
                else "connected" if database
                else "error"
            ),
            "provider": "Neon Postgres" if db.is_enabled() else None,
        },
        "runtime": {
            "platform": "Vercel" if os.getenv("VERCEL") else "Local",
            "region": os.getenv("VERCEL_REGION"),
            "python": platform.python_version(),
            "run_timeout_s": DEFAULT_TIMEOUT,
            "batch_budget_s": worker.BUDGET_S,
            "background": "Vercel cron, every minute" if os.getenv("VERCEL") else "local ticker, every 30 s",
        },
        "auth_enabled": auth.is_enabled(),
        "admin_enabled": auth.admin_enabled(),
        "admin_locked": not auth.admin_enabled(),
        "sign_in": "Clerk" if clerk.enabled() else ("Password" if auth.password_login_enabled() else "Open"),
        "browser_tests": custom_tests.enabled(),
        "settings_key": secretbox.has_dedicated_key(),
        "alerts": alerts.public_config() if db.is_enabled() else None,
        "connections": len(orgs),
    }


def _servicenow_config():
    try:
        instances = sn_instances.list_instances()
    except Exception:
        logger.exception("Could not list ServiceNow instances")
        instances = []
    default = next((i for i in instances if i["is_default"]), None)
    return {
        "configured": bool(instances),
        "instances": len(instances),
        "default_instance": (default or {}).get("name"),
        "host": (default or {}).get("host"),
    }


@protected.get("/tests/source")
def repository_test_source(file: str):
    """A repository test file's code, for "Copy & edit" in the browser editor."""
    try:
        return catalog.repository_source(file)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


def _platform(value):
    try:
        return catalog.platform_of(value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _test_stats(platform, window):
    """Per-test history; for ServiceNow, browser tests run in CI count too."""
    if platform == catalog.SALESFORCE:
        return db.test_stats(window=window)
    stats = db.test_stats(window=window, kind="sn")
    for nodeid, s in db.test_stats(window=window, kind="sn_ui").items():
        if nodeid not in stats or (s.get("last_run_id") or 0) > (stats[nodeid].get("last_run_id") or 0):
            stats[nodeid] = s
    return stats


@protected.get("/tests")
def list_tests(refresh: bool = False, window: int = 30, platform: str = "salesforce"):
    platform = _platform(platform)
    data = catalog.collect(force=refresh, platform=platform)
    try:
        stats = _test_stats(platform, max(1, min(window, 200)))
    except Exception:
        logger.exception("Failed to load per-test stats")
        stats = {}

    tests = []
    for t in data["tests"]:
        s = stats.get(t["nodeid"], {})
        tests.append({
            **t,
            "last_outcome": s.get("last_outcome"),
            "last_run_id": s.get("last_run_id"),
            "last_message": s.get("last_message"),
            "runs": s.get("runs", 0),
            "pass_rate": s.get("pass_rate"),
            "avg_duration_s": s.get("avg_duration_s"),
            "flaky": s.get("flaky", False),
            "history": s.get("history", []),
        })

    return {
        "tests": tests,
        "modules": data["modules"],
        "markers": data["markers"],
        "collection_error": data["collection_error"],
        "window": window,
        "platform": platform,
    }


class RunRequest(BaseModel):
    modules: List[str] = Field(default_factory=list, max_length=50)
    marker: Optional[str] = Field(default=None, max_length=64)
    nodeids: List[str] = Field(default_factory=list, max_length=500)
    connection_id: Optional[str] = Field(default=None, max_length=20)
    # "servicenow" runs the ServiceNow tests; connection_id is then an instance id.
    platform: str = Field(default="salesforce", max_length=20)


def _trigger(request):
    token = getattr(request.state, "api_token", None)
    return f"API token: {token['name']}" if token else "Portal"


def _start(body: RunRequest, request: Request):
    """Start an API test run in the background; follow it at /runs/{id}."""
    if not db.is_enabled():
        return _execute(body)
    platform = _platform(body.platform)
    actor, _ = activity.actor_of(request)
    try:
        run_id = runs.start_api_run(body.modules, body.nodeids, body.marker, body.connection_id,
                                    trigger=_trigger(request), started_by=actor, platform=platform)
    except db.RunInProgress as exc:
        raise HTTPException(status_code=409, detail=f"Run #{exc.run_id} is still in progress. Wait for it to finish.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    activity.record(request, "run.started", f"run #{run_id}",
                    {"kind": "sn" if platform == catalog.SERVICENOW else "pytest"})
    appsettings_note_url(request)
    worker.kick(run_id, worker.public_base_url(request), request.headers.get("cookie"))
    return _iso(db.get_run(run_id))


def appsettings_note_url(request):
    """Remember the portal's address for links in alerts."""
    try:
        base = worker.public_base_url(request)
        if base and not base.startswith("http://127.") and "localhost" not in base:
            if appsettings.get("portal_url") != base:
                appsettings.put("portal_url", base)
    except Exception:
        logger.exception("Could not remember the portal address")


def _execute(body: RunRequest, trigger="Portal"):
    """Without a database: run in this request (no history, no batching)."""
    platform = _platform(body.platform)
    try:
        args, label, selection = catalog.build_selection(
            modules=body.modules, marker=body.marker, nodeids=body.nodeids, platform=platform
        )
        if platform == catalog.SERVICENOW:
            creds = sn_instances.resolve(body.connection_id)
            run_env = sn_instances.run_env(creds)
        else:
            creds = connections.resolve(body.connection_id)
            run_env = connections.run_env(creds)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    environment = (creds or {}).get("environment") or settings.environment
    selection["connection_id"] = body.connection_id
    run_id = None
    if db.is_enabled():
        try:
            run_id = db.start_run(label, selection, trigger, environment, creds)
        except db.RunInProgress as exc:
            raise HTTPException(
                status_code=409,
                detail=f"Run #{exc.run_id} is still in progress. Wait for it to finish.",
            )

    try:
        report = (lambda p: db.update_progress(run_id, p)) if run_id else None
        run = run_tests(args, extra_env=run_env, on_progress=report, platform=platform)
    except Exception as exc:
        logger.exception("Test runner crashed")
        if run_id:
            db.fail_run(run_id, f"Runner error: {exc}")
        raise HTTPException(status_code=500, detail=f"Runner error: {exc}")

    db_error = None
    if run_id:
        try:
            db.finish_run(run_id, run)
        except Exception as exc:
            logger.exception("Failed to save test run %s", run_id)
            db_error = str(exc)

    result = _iso({k: v for k, v in run.items()})
    result.update(
        id=run_id,
        scope_label=label,
        selection=selection,
        trigger=trigger,
        environment=environment,
        connection_id=(creds or {}).get("db_id"),
        connection_name=(creds or {}).get("name"),
        db_error=db_error,
        total=run["summary"]["total"],
        passed=run["summary"]["passed"],
        failed=run["summary"]["failed"],
        skipped=run["summary"]["skipped"],
        errors_count=run["summary"]["errors"],
    )
    return result


@protected.post("/runs")
def create_run(body: RunRequest, request: Request):
    return _start(body, request)


@protected.post("/tests/run-all")
def execute_all_tests(request: Request):
    """Backward-compatible: run the whole suite."""
    return _start(RunRequest(), request)


@protected.get("/runs")
def list_runs(limit: int = 20, offset: int = 0, status: Optional[str] = None, kind: Optional[str] = None,
              platform: Optional[str] = None):
    if status and status not in db.RUN_STATUSES:
        raise HTTPException(status_code=400, detail="Unknown status filter")
    if kind and kind not in ("pytest", "apex", "deploy", "ui", "sn", "sn_ui"):
        raise HTTPException(status_code=400, detail="Unknown run kind")
    platform = _platform(platform) if platform else None
    try:
        rows, total = db.list_runs(
            limit=max(1, min(limit, 100)), offset=max(0, offset), status=status, kind=kind,
            platform=platform,
        )
    except Exception as exc:
        logger.exception("Failed to load test runs")
        raise HTTPException(status_code=503, detail=str(exc))
    return {
        "database_enabled": db.is_enabled(),
        "total": total,
        "limit": limit,
        "offset": offset,
        "runs": [_iso(r) for r in rows],
    }


@protected.get("/runs/active")
def get_active_run():
    """The run in progress (from any browser), with live per-test progress."""
    if not db.is_enabled():
        return {"run": None}
    try:
        run = db.active_run()
        if run and run["kind"] in ("apex", "deploy") and apex.sync_any(run["id"]):
            run = db.active_run()  # Salesforce was just checked
    except Exception as exc:
        logger.exception("Failed to load the active run")
        raise HTTPException(status_code=503, detail=str(exc))
    return {"run": _iso(run) if run else None}


@protected.get("/runs/{run_id}")
def get_run(run_id: int):
    _require_db()
    try:
        run = db.get_run(run_id)
        if run and run["status"] == "running" and run["kind"] in ("apex", "deploy") and apex.sync_any(run_id):
            run = db.get_run(run_id)
    except Exception as exc:
        logger.exception("Failed to load test run %s", run_id)
        raise HTTPException(status_code=503, detail=str(exc))
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return _iso(run)


@protected.post("/runs/{run_id}/abort")
def abort_run(run_id: int, request: Request):
    _require_db()
    kind, status = db.run_kind_status(run_id)
    if not kind:
        raise HTTPException(status_code=404, detail="Run not found")
    try:
        if kind in ("apex", "deploy"):
            result = apex.abort_any(run_id)
        else:
            # The worker sees the new status within a few seconds, stops
            # pytest and keeps the results that finished.
            stopped = db.abort_run(run_id, "Stopped from the portal")
            result = {"ok": True, "status": "aborted" if stopped else status, "stopped": stopped}
    except ApexError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    activity.record(request, "run.aborted", f"run #{run_id}")
    return result


# ------------------------------------------------------------ background

@public.post("/internal/work/{run_id}")
def internal_work(run_id: int, request: Request):
    """A worker request the server sent itself (see backend/worker.py)."""
    if not db.is_enabled() or not worker.valid_work_token(run_id, request.headers.get("x-worker-token")):
        raise HTTPException(status_code=403, detail="Not allowed")
    outcome = worker.drive(run_id)
    if outcome == "continue":
        worker.kick(run_id, worker.public_base_url(request), request.headers.get("cookie"))
    return {"run_id": run_id, "outcome": outcome}


@public.get("/cron/tick")
def cron_tick(request: Request):
    """Vercel cron (every minute): background work. Safe to call at any time:
    it only does work that is due, and each job is claimed first."""
    secret = os.getenv("CRON_SECRET")
    if secret and request.headers.get("authorization") != f"Bearer {secret}":
        raise HTTPException(status_code=401, detail="Not allowed")
    report = worker.tick()
    return {"ok": True, "report": {k: (v if isinstance(v, (str, int, list, dict)) else str(v))
                                   for k, v in report.items()}}


class ImportRequest(BaseModel):
    junit_xml: str = Field(min_length=1, max_length=6_000_000)
    kind: str = Field(default="ui", max_length=20)
    label: Optional[str] = Field(default=None, max_length=200)
    connection_id: Optional[str] = Field(default=None, max_length=20)
    ci_url: Optional[str] = Field(default=None, max_length=500)


@protected.post("/runs/import")
def import_results(body: ImportRequest, request: Request):
    """Results of tests run elsewhere (screen tests in CI) as a JUnit XML report."""
    _require_db()
    from backend import imports
    connection = None
    if body.kind not in ("ui", "sn_ui"):
        raise HTTPException(status_code=400, detail="kind must be 'ui' (Salesforce) or 'sn_ui' (ServiceNow)")
    if body.connection_id:
        try:
            org = (sn_instances.get_public(body.connection_id) if body.kind == "sn_ui"
                   else connections.get_public(body.connection_id))
        except ValueError:
            org = None
        if not org:
            raise HTTPException(status_code=400, detail="Unknown org" if body.kind == "ui" else "Unknown instance")
        connection = {"db_id": org["id"] if org.get("source") == "database" else None,
                      "name": org.get("name"), "environment": org.get("environment")}
    if body.ci_url and not body.ci_url.startswith("https://"):
        raise HTTPException(status_code=400, detail="ci_url must be an https address")
    actor, _ = activity.actor_of(request)
    try:
        run_id = imports.import_run(body.junit_xml, kind=body.kind, label=body.label, connection=connection,
                                    trigger=_trigger(request), started_by=actor, ci_url=body.ci_url)
    except imports.BadReport as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    activity.record(request, "run.imported", f"run #{run_id}", {"kind": body.kind})
    return _iso(db.get_run(run_id))


@protected.get("/runs/{run_id}/junit.xml")
def export_junit(run_id: int):
    _require_db()
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    suite = ET.Element(
        "testsuite",
        name=f"SF TestHub run {run_id}",
        tests=str(run["total"]),
        failures=str(run["failed"]),
        errors=str(run["errors_count"]),
        skipped=str(run["skipped"]),
        time=f"{(run['duration_ms'] or 0) / 1000:.3f}",
        timestamp=run["started_at"].isoformat() if run["started_at"] else "",
    )
    for t in run["tests"]:
        if run["kind"] == "apex":
            classname = t.get("file") or "apex"
        else:
            classname = t["file"].removesuffix(".py").replace("/", ".") if t.get("file") else t["module"]
        case = ET.SubElement(
            suite, "testcase",
            classname=classname or "",
            name=t["name"],
            time=f"{t['duration_s'] or 0:.3f}",
        )
        tag = {"failed": "failure", "error": "error", "skipped": "skipped"}.get(t["outcome"])
        if tag:
            node = ET.SubElement(case, tag, message=t["message"] or "")
            if t.get("details"):
                node.text = t["details"]

    xml = ET.tostring(ET.ElementTree(suite).getroot(), encoding="unicode")
    return Response(
        content='<?xml version="1.0" encoding="utf-8"?>\n' + xml,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="run-{run_id}-junit.xml"'},
    )


@protected.get("/stats")
def get_stats(window: int = 30, kind: str = "pytest"):
    if kind not in ("pytest", "apex", "sn", "sn_ui"):
        raise HTTPException(status_code=400, detail="Unknown run kind")
    try:
        stats = db.dashboard_stats(window=max(1, min(window, 200)), kind=kind)
    except Exception as exc:
        logger.exception("Failed to compute stats")
        raise HTTPException(status_code=503, detail=str(exc))
    if stats is None:
        return {"database_enabled": False}
    stats["trend"] = [_iso(r) for r in stats["trend"]]
    stats["last_run"] = _iso(stats["last_run"]) if stats["last_run"] else None
    stats["database_enabled"] = True
    return stats


# ---------------------------------------------------- Salesforce connections

class ConnectionBody(BaseModel):
    name: Optional[str] = Field(default=None, max_length=60)
    login_url: Optional[str] = Field(default=None, max_length=255)
    api_version: Optional[str] = Field(default=None, max_length=10)
    client_id: Optional[str] = Field(default=None, max_length=255)
    client_secret: Optional[str] = Field(default=None, max_length=255)
    environment: Optional[str] = Field(default=None, max_length=20)
    is_default: Optional[bool] = None
    allow_writes: Optional[bool] = None


def _bad_request(exc):
    return HTTPException(status_code=400, detail=str(exc))


@protected.get("/connections")
def list_connections():
    return {"connections": connections.list_connections(), "database_enabled": db.is_enabled()}


@protected.post("/connections/{conn_id}/check")
def check_connection(conn_id: str):
    try:
        return connections.check_saved(conn_id)
    except ValueError as exc:
        raise _bad_request(exc)


@admin.post("/connections")
def create_connection(body: ConnectionBody, request: Request):
    try:
        created = connections.create(body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "org.created", created.get("name"))
    return created


@admin.post("/connections/check")
def check_draft_connection(body: ConnectionBody, id: Optional[int] = None):
    try:
        return connections.check_draft(body.model_dump(exclude_none=True), conn_id=id)
    except ValueError as exc:
        raise _bad_request(exc)


@admin.put("/connections/{conn_id}")
def update_connection(conn_id: int, body: ConnectionBody, request: Request):
    changes = body.model_dump(exclude_unset=True)
    try:
        updated = connections.update(conn_id, changes)
    except ValueError as exc:
        raise _bad_request(exc)
    detail = {k: ("(changed)" if k == "client_secret" else v) for k, v in changes.items()}
    activity.record(request, "org.updated", updated.get("name"), detail)
    return updated


@admin.post("/connections/{conn_id}/default")
def default_connection(conn_id: int, request: Request):
    try:
        connections.set_default(conn_id)
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "org.default", f"org #{conn_id}")
    return {"ok": True}


@admin.delete("/connections/{conn_id}")
def delete_connection(conn_id: int, request: Request):
    try:
        connections.delete(conn_id)
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "org.deleted", f"org #{conn_id}")
    return {"ok": True}


@admin.post("/connections/{conn_id}/sweep")
def sweep_connection(conn_id: str, request: Request, older_than_hours: int = 1):
    """Delete test records left behind in this org (see backend/sweeper.py)."""
    if db.running_runs():
        raise HTTPException(status_code=409, detail="Wait for the current run to finish first")
    try:
        deleted = sweeper.sweep_org(conn_id, max(0, min(older_than_hours, 72)))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Clean-up failed: {exc}")
    activity.record(request, "org.swept", f"org {conn_id}", deleted)
    return {"ok": True, "deleted": deleted, "total": sum(deleted.values())}


# ---------------------------------------------------- ServiceNow instances

class InstanceBody(BaseModel):
    name: Optional[str] = Field(default=None, max_length=60)
    instance_url: Optional[str] = Field(default=None, max_length=255)
    api_user: Optional[str] = Field(default=None, max_length=100)
    api_password: Optional[str] = Field(default=None, max_length=255)
    ui_user: Optional[str] = Field(default=None, max_length=100)
    ui_password: Optional[str] = Field(default=None, max_length=255)
    atf_suite_id: Optional[str] = Field(default=None, max_length=40)
    environment: Optional[str] = Field(default=None, max_length=20)
    is_default: Optional[bool] = None
    allow_writes: Optional[bool] = None


_INSTANCE_SECRETS = ("api_password", "ui_password")


@protected.get("/sn-instances")
def list_sn_instances():
    return {"instances": sn_instances.list_instances(), "database_enabled": db.is_enabled()}


@protected.post("/sn-instances/{instance_id}/check")
def check_sn_instance(instance_id: str):
    try:
        return sn_instances.check_saved(instance_id)
    except ValueError as exc:
        raise _bad_request(exc)


@admin.post("/sn-instances")
def create_sn_instance(body: InstanceBody, request: Request):
    try:
        created = sn_instances.create(body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "instance.created", created.get("name"))
    return created


@admin.post("/sn-instances/check")
def check_draft_sn_instance(body: InstanceBody, id: Optional[int] = None):
    try:
        return sn_instances.check_draft(body.model_dump(exclude_none=True), instance_id=id)
    except ValueError as exc:
        raise _bad_request(exc)


@admin.put("/sn-instances/{instance_id}")
def update_sn_instance(instance_id: int, body: InstanceBody, request: Request):
    changes = body.model_dump(exclude_unset=True)
    try:
        updated = sn_instances.update(instance_id, changes)
    except ValueError as exc:
        raise _bad_request(exc)
    detail = {k: ("(changed)" if k in _INSTANCE_SECRETS else v) for k, v in changes.items()}
    activity.record(request, "instance.updated", updated.get("name"), detail)
    return updated


@admin.post("/sn-instances/{instance_id}/default")
def default_sn_instance(instance_id: int, request: Request):
    try:
        sn_instances.set_default(instance_id)
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "instance.default", f"instance #{instance_id}")
    return {"ok": True}


@admin.delete("/sn-instances/{instance_id}")
def delete_sn_instance(instance_id: int, request: Request):
    try:
        sn_instances.delete(instance_id)
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "instance.deleted", f"instance #{instance_id}")
    return {"ok": True}


@admin.post("/sn-instances/{instance_id}/sweep")
def sweep_sn_instance(instance_id: str, request: Request, older_than_hours: int = 1):
    """Delete test records ('ATF-PY: …') the tests left behind on this instance."""
    if db.running_runs():
        raise HTTPException(status_code=409, detail="Wait for the current run to finish first")
    try:
        deleted = sn_instances.sweep(instance_id, max(0, min(older_than_hours, 72)))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Clean-up failed: {exc}")
    activity.record(request, "instance.swept", f"instance {instance_id}", deleted)
    return {"ok": True, "deleted": deleted, "total": sum(deleted.values())}


# ------------------------------------------------------------- Apex tests

class ApexTestChoice(BaseModel):
    class_id: str = Field(..., max_length=18)
    methods: List[str] = Field(default_factory=list, max_length=200)


class ApexRunRequest(BaseModel):
    connection_id: Optional[str] = Field(default=None, max_length=20)
    tests: List[ApexTestChoice] = Field(default_factory=list, max_length=2000)
    run_local_tests: bool = False
    run_all: bool = False
    suite_ids: List[str] = Field(default_factory=list, max_length=50)


class DeployCheckRequest(BaseModel):
    connection_id: Optional[str] = Field(default=None, max_length=20)
    test_level: str = Field(default="RunLocalTests", max_length=30)


@protected.get("/apex")
def apex_catalog(connection_id: Optional[str] = None, refresh: bool = False):
    """The org's Apex test classes and methods, and its code coverage."""
    try:
        return apex.catalog(connection_id, refresh=refresh)
    except ApexError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("Failed to read the org's Apex classes")
        raise HTTPException(status_code=502, detail=f"Could not read Apex classes from Salesforce: {exc}")


@protected.post("/apex/runs")
def start_apex_run(body: ApexRunRequest, request: Request):
    """Queue Apex tests in Salesforce; follow the run at /runs/{id}."""
    _require_db()
    actor, _ = activity.actor_of(request)
    try:
        run_id = runs.start_apex_run(
            body.connection_id,
            tests=[t.model_dump() for t in body.tests],
            run_local_tests=body.run_local_tests,
            run_all=body.run_all,
            suite_ids=body.suite_ids,
            trigger=_trigger(request),
            started_by=actor,
        )
    except db.RunInProgress as exc:
        raise HTTPException(status_code=409, detail=f"Run #{exc.run_id} is still in progress. Wait for it to finish.")
    except ApexError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    activity.record(request, "run.started", f"run #{run_id}", {"kind": "apex"})
    appsettings_note_url(request)
    return _iso(db.get_run(run_id))


@protected.post("/apex/deploy-check")
def start_deploy_check(body: DeployCheckRequest, request: Request):
    """Check-only deployment of the org's own Apex with its tests: would it
    deploy? Salesforce rolls it back; nothing in the org changes."""
    _require_db()
    actor, _ = activity.actor_of(request)
    try:
        run_id = runs.start_deploy_check(body.connection_id, trigger=_trigger(request), started_by=actor,
                                         test_level=body.test_level)
    except db.RunInProgress as exc:
        raise HTTPException(status_code=409, detail=f"Run #{exc.run_id} is still in progress. Wait for it to finish.")
    except ApexError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    activity.record(request, "run.started", f"run #{run_id}", {"kind": "deploy"})
    appsettings_note_url(request)
    return _iso(db.get_run(run_id))


# ------------------------------------------------- browser-written tests

class CustomTestBody(BaseModel):
    module: str = Field(..., max_length=41)
    filename: str = Field(..., max_length=70)
    content: str = Field(..., max_length=100_000)
    description: Optional[str] = Field(default=None, max_length=200)


class AnalyseBody(BaseModel):
    content: str = Field(..., max_length=100_000)


@protected.get("/custom-tests")
def list_custom_tests():
    return {"tests": custom_tests.list_all(), "database_enabled": db.is_enabled()}


@protected.get("/custom-tests/{test_id}")
def get_custom_test(test_id: int):
    try:
        return custom_tests.get(test_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


def _browser_tests_on():
    try:
        custom_tests.require_enabled()
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@admin.post("/custom-tests/analyse")
def analyse_custom_test(body: AnalyseBody):
    _browser_tests_on()
    try:
        return {"ok": True, **custom_tests.analyse(body.content)}
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "tests": []}


@admin.post("/custom-tests")
def create_custom_test(body: CustomTestBody, request: Request):
    _browser_tests_on()
    try:
        created = custom_tests.create(body.module, body.filename, body.content, body.description)
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "test.created", f"{body.module}/{body.filename}")
    return created


@admin.put("/custom-tests/{test_id}")
def update_custom_test(test_id: int, body: CustomTestBody, request: Request):
    _browser_tests_on()
    try:
        updated = custom_tests.update(test_id, body.module, body.filename, body.content, body.description)
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "test.updated", f"{body.module}/{body.filename}")
    return updated


@admin.delete("/custom-tests/{test_id}")
def delete_custom_test(test_id: int, request: Request):
    try:
        custom_tests.delete(test_id)
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "test.deleted", f"custom test #{test_id}")
    return {"ok": True}


# ------------------------------------------------------------- schedules

class ScheduleBody(BaseModel):
    name: Optional[str] = Field(default=None, max_length=80)
    kind: Optional[str] = Field(default=None, max_length=10)
    selection: Optional[dict] = None
    connection_id: Optional[str] = Field(default=None, max_length=20)
    frequency: Optional[dict] = None
    timezone: Optional[str] = Field(default=None, max_length=60)
    enabled: Optional[bool] = None


@protected.get("/schedules")
def list_schedules():
    return {"schedules": schedules.list_all(), "database_enabled": db.is_enabled()}


@admin.post("/schedules")
def create_schedule(body: ScheduleBody, request: Request):
    _require_db()
    actor, _ = activity.actor_of(request)
    try:
        created = schedules.create(body.model_dump(exclude_none=True), created_by=actor)
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "schedule.created", created["name"], {"when": created["description"]})
    return created


@admin.put("/schedules/{schedule_id}")
def update_schedule(schedule_id: int, body: ScheduleBody, request: Request):
    try:
        updated = schedules.update(schedule_id, body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "schedule.updated", updated["name"], body.model_dump(exclude_none=True))
    return updated


@admin.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: int, request: Request):
    try:
        name = schedules.delete(schedule_id)
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "schedule.deleted", name)
    return {"ok": True}


@protected.post("/schedules/{schedule_id}/run")
def run_schedule_now(schedule_id: int, request: Request):
    """Start a schedule's run now (its regular times are unchanged)."""
    try:
        s = schedules.get(schedule_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    actor, _ = activity.actor_of(request)
    try:
        run_id = runs.start_from_selection(s["kind"], s["selection"], s["connection_id"],
                                           f"Schedule: {s['name']} (run now)", started_by=actor,
                                           schedule_id=s["id"])
    except db.RunInProgress as exc:
        raise HTTPException(status_code=409, detail=f"Run #{exc.run_id} is still in progress. Wait for it to finish.")
    except (ValueError, ApexError) as exc:
        raise _bad_request(exc)
    schedules.record_manual_run(s["id"], run_id)
    activity.record(request, "run.started", f"run #{run_id}", {"schedule": s["name"]})
    if s["kind"] in ("pytest", "sn"):
        worker.kick(run_id, worker.public_base_url(request), request.headers.get("cookie"))
    return _iso(db.get_run(run_id))


# ------------------------------------------------------------- API tokens

class TokenBody(BaseModel):
    name: str = Field(..., max_length=60)


@admin.get("/tokens")
def list_tokens():
    return {"tokens": [_iso(t) for t in tokens.list_all()]}


@admin.post("/tokens")
def create_token(body: TokenBody, request: Request):
    _require_db()
    actor, _ = activity.actor_of(request)
    try:
        created = tokens.create(body.name, created_by=actor)
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "token.created", created["name"])
    return _iso(created)


@admin.delete("/tokens/{token_id}")
def revoke_token(token_id: int, request: Request):
    try:
        name = tokens.revoke(token_id)
    except ValueError as exc:
        raise _bad_request(exc)
    activity.record(request, "token.revoked", name)
    return {"ok": True}


# ----------------------------------------------------------------- alerts

class AlertsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")   # a misspelt field must not "save" silently

    webhook: Optional[str] = Field(default=None, max_length=1000)
    clear_webhook: bool = False
    scope: Optional[str] = Field(default=None, max_length=12)
    on_failure: Optional[bool] = None
    on_recovery: Optional[bool] = None
    on_success: Optional[bool] = None


@protected.get("/alerts")
def get_alerts():
    _require_db()
    return alerts.public_config()


@admin.put("/alerts")
def save_alerts(body: AlertsBody, request: Request):
    _require_db()
    try:
        saved = alerts.save_config(body.model_dump(exclude={"webhook", "clear_webhook"}),
                                   webhook=body.webhook, clear_webhook=body.clear_webhook)
    except ValueError as exc:
        raise _bad_request(exc)
    detail = body.model_dump(exclude={"webhook"}, exclude_none=True)
    if body.webhook:
        detail["webhook"] = saved.get("address_hint")
    activity.record(request, "alerts.updated", None, detail)
    return saved


@admin.post("/alerts/test")
def test_alert(request: Request):
    _require_db()
    try:
        alerts.send_test()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    activity.record(request, "alerts.test")
    return {"ok": True}


# ----------------------------------------------------------- activity log

@protected.get("/activity")
def list_activity(request: Request, limit: int = 50, offset: int = 0, action: Optional[str] = None):
    rows, total = activity.recent(max(1, min(limit, 200)), max(0, offset), action)
    admin_view = auth.can_manage(request)
    # IP addresses are for admins only.
    return {"total": total, "items": [_iso({**r, "ip": r["ip"] if admin_view else None}) for r in rows]}


# ----------------------------------------------------------- known issues

class KnownIssueBody(BaseModel):
    nodeid: str = Field(..., max_length=500)
    note: str = Field(..., min_length=3, max_length=500)
    link: Optional[str] = Field(default=None, max_length=500)


@protected.get("/known-issues")
def list_known_issues():
    if not db.is_enabled():
        return {"items": []}
    db.ensure_schema()
    with db._connect() as conn:
        rows = conn.execute("SELECT * FROM known_issues ORDER BY created_at DESC").fetchall()
    return {"items": [_iso(r) for r in rows]}


@admin.post("/known-issues")
def add_known_issue(body: KnownIssueBody, request: Request):
    _require_db()
    if body.link and not body.link.startswith(("https://", "http://")):
        raise HTTPException(status_code=400, detail="The link must start with https://")
    actor, _ = activity.actor_of(request)
    with db._connect() as conn:
        conn.execute(
            """
            INSERT INTO known_issues (nodeid, note, link, created_by) VALUES (%s, %s, %s, %s)
            ON CONFLICT (nodeid) DO UPDATE SET note = EXCLUDED.note, link = EXCLUDED.link,
                created_by = EXCLUDED.created_by, created_at = now()
            """,
            (body.nodeid, body.note.strip(), body.link, actor),
        )
    activity.record(request, "known_issue.marked", body.nodeid, {"note": body.note})
    return {"ok": True}


@admin.delete("/known-issues")
def remove_known_issue(nodeid: str, request: Request):
    _require_db()
    with db._connect() as conn:
        row = conn.execute("DELETE FROM known_issues WHERE nodeid = %s RETURNING nodeid", (nodeid,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Not marked as a known issue")
    activity.record(request, "known_issue.cleared", nodeid)
    return {"ok": True}


app.include_router(public)
app.include_router(protected)
app.include_router(admin)
