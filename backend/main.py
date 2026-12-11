import os
import platform
import time
import xml.etree.ElementTree as ET
from typing import List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend import apex, auth, catalog, connections, custom_tests, db, secretbox
from backend.test_runner import DEFAULT_TIMEOUT, run_tests
from framework.config.settings import settings
from framework.services.apex_test_service import ApexError
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

APP_VERSION = "4.0.0"

app = FastAPI(
    title="SF TestHub API",
    description="Run and track the Salesforce API test suite.",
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
    }


class LoginRequest(BaseModel):
    password: str = Field(..., max_length=256)


def _session(request, role=None):
    role = role or auth.request_role(request)
    authenticated = not auth.is_enabled() or role is not None
    return {
        "auth_enabled": auth.is_enabled(),
        "authenticated": authenticated,
        "admin_enabled": auth.admin_enabled(),
        "is_admin": auth.admin_enabled() and role == "admin",
        # Without ADMIN_PASSWORD anyone with access may manage orgs.
        "can_manage": role == "admin" or (authenticated and not auth.admin_enabled()),
        "browser_tests": custom_tests.enabled(),
        "role": role,
    }


@public.get("/auth/session")
def session(request: Request):
    return _session(request)


@public.post("/auth/login")
def login(body: LoginRequest, request: Request, response: Response):
    role = auth.role_for_password(body.password)
    if not role:
        time.sleep(1)  # slow down guessing
        raise HTTPException(status_code=401, detail="Incorrect password")
    response.set_cookie(
        auth.COOKIE_NAME,
        auth.create_token(role),
        max_age=auth.SESSION_SECONDS,
        httponly=True,
        secure=request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto") == "https",
        samesite="lax",
        path="/",
    )
    return _session(request, role)


@public.post("/auth/logout")
def logout(response: Response):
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
        },
        "auth_enabled": auth.is_enabled(),
        "admin_enabled": auth.admin_enabled(),
        "browser_tests": custom_tests.enabled(),
        "settings_key": secretbox.has_dedicated_key(),
        "connections": len(orgs),
    }


@protected.get("/tests")
def list_tests(refresh: bool = False, window: int = 30):
    data = catalog.collect(force=refresh)
    try:
        stats = db.test_stats(window=max(1, min(window, 200)))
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
    }


class RunRequest(BaseModel):
    modules: List[str] = Field(default_factory=list, max_length=50)
    marker: Optional[str] = Field(default=None, max_length=64)
    nodeids: List[str] = Field(default_factory=list, max_length=500)
    connection_id: Optional[str] = Field(default=None, max_length=20)


def _execute(body: RunRequest, trigger="Portal"):
    try:
        args, label, selection = catalog.build_selection(
            modules=body.modules, marker=body.marker, nodeids=body.nodeids
        )
        creds = connections.resolve(body.connection_id)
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
        run = run_tests(args, extra_env=connections.run_env(creds), on_progress=report)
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
def create_run(body: RunRequest):
    return _execute(body)


@protected.post("/tests/run-all")
def execute_all_tests():
    """Backward-compatible: run the whole suite."""
    return _execute(RunRequest())


@protected.get("/runs")
def list_runs(limit: int = 20, offset: int = 0, status: Optional[str] = None, kind: Optional[str] = None):
    if status and status not in db.RUN_STATUSES:
        raise HTTPException(status_code=400, detail="Unknown status filter")
    if kind and kind not in ("pytest", "apex"):
        raise HTTPException(status_code=400, detail="Unknown run kind")
    try:
        rows, total = db.list_runs(
            limit=max(1, min(limit, 100)), offset=max(0, offset), status=status, kind=kind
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
        if run and run["kind"] == "apex" and apex.sync(run["id"]):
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
        if run and run["status"] == "running" and run["kind"] == "apex" and apex.sync(run_id):
            run = db.get_run(run_id)
    except Exception as exc:
        logger.exception("Failed to load test run %s", run_id)
        raise HTTPException(status_code=503, detail=str(exc))
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return _iso(run)


@protected.post("/runs/{run_id}/abort")
def abort_run(run_id: int):
    _require_db()
    try:
        return apex.abort(run_id)
    except ApexError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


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
    if kind not in ("pytest", "apex"):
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
def create_connection(body: ConnectionBody):
    try:
        return connections.create(body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise _bad_request(exc)


@admin.post("/connections/check")
def check_draft_connection(body: ConnectionBody, id: Optional[int] = None):
    try:
        return connections.check_draft(body.model_dump(exclude_none=True), conn_id=id)
    except ValueError as exc:
        raise _bad_request(exc)


@admin.put("/connections/{conn_id}")
def update_connection(conn_id: int, body: ConnectionBody):
    try:
        return connections.update(conn_id, body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise _bad_request(exc)


@admin.post("/connections/{conn_id}/default")
def default_connection(conn_id: int):
    try:
        connections.set_default(conn_id)
    except ValueError as exc:
        raise _bad_request(exc)
    return {"ok": True}


@admin.delete("/connections/{conn_id}")
def delete_connection(conn_id: int):
    try:
        connections.delete(conn_id)
    except ValueError as exc:
        raise _bad_request(exc)
    return {"ok": True}


# ------------------------------------------------------------- Apex tests

class ApexTestChoice(BaseModel):
    class_id: str = Field(..., max_length=18)
    methods: List[str] = Field(default_factory=list, max_length=200)


class ApexRunRequest(BaseModel):
    connection_id: Optional[str] = Field(default=None, max_length=20)
    tests: List[ApexTestChoice] = Field(default_factory=list, max_length=500)
    run_local_tests: bool = False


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
def start_apex_run(body: ApexRunRequest):
    """Queue Apex tests in Salesforce; follow the run at /runs/{id}."""
    _require_db()
    try:
        run_id = apex.start(
            body.connection_id,
            tests=[t.model_dump() for t in body.tests],
            run_local_tests=body.run_local_tests,
        )
    except db.RunInProgress as exc:
        raise HTTPException(status_code=409, detail=f"Run #{exc.run_id} is still in progress. Wait for it to finish.")
    except ApexError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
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
def create_custom_test(body: CustomTestBody):
    _browser_tests_on()
    try:
        return custom_tests.create(body.module, body.filename, body.content, body.description)
    except ValueError as exc:
        raise _bad_request(exc)


@admin.put("/custom-tests/{test_id}")
def update_custom_test(test_id: int, body: CustomTestBody):
    _browser_tests_on()
    try:
        return custom_tests.update(test_id, body.module, body.filename, body.content, body.description)
    except ValueError as exc:
        raise _bad_request(exc)


@admin.delete("/custom-tests/{test_id}")
def delete_custom_test(test_id: int):
    try:
        custom_tests.delete(test_id)
    except ValueError as exc:
        raise _bad_request(exc)
    return {"ok": True}


app.include_router(public)
app.include_router(protected)
app.include_router(admin)
