import os
import platform
import time
import xml.etree.ElementTree as ET
from typing import List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend import auth, catalog, db
from backend.test_runner import DEFAULT_TIMEOUT, run_tests
from framework.config.settings import settings
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

APP_VERSION = "2.0.0"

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


def _salesforce_configured():
    return bool(os.getenv("SF_CLIENT_ID") and os.getenv("SF_CLIENT_SECRET"))


def _iso(row):
    out = dict(row)
    for key in ("started_at", "finished_at"):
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


@public.get("/auth/session")
def session(request: Request):
    return {
        "auth_enabled": auth.is_enabled(),
        "authenticated": auth.is_authenticated(request),
    }


@public.post("/auth/login")
def login(body: LoginRequest, request: Request, response: Response):
    if not auth.is_enabled():
        return {"authenticated": True, "auth_enabled": False}
    if not auth.check_password(body.password):
        time.sleep(1)  # slow down guessing
        raise HTTPException(status_code=401, detail="Incorrect password")
    response.set_cookie(
        auth.COOKIE_NAME,
        auth.create_token(),
        max_age=auth.SESSION_SECONDS,
        httponly=True,
        secure=request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto") == "https",
        samesite="lax",
        path="/",
    )
    return {"authenticated": True, "auth_enabled": True}


@public.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE_NAME, path="/")
    return {"authenticated": False}


# ------------------------------------------------------------- protected

@protected.get("/config")
def get_config():
    login_host = urlparse(settings.login_url).hostname or ""
    database = db.check_connection()
    return {
        "app_version": APP_VERSION,
        "environment": settings.environment,
        "salesforce": {
            "configured": _salesforce_configured(),
            "login_host": login_host,
            "org_type": (
                "Sandbox" if ".sandbox." in login_host
                else "Production / Developer" if login_host.endswith("my.salesforce.com")
                else "Unknown"
            ),
            "api_version": settings.api_version,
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


def _execute(body: RunRequest, trigger="Portal"):
    try:
        args, label, selection = catalog.build_selection(
            modules=body.modules, marker=body.marker, nodeids=body.nodeids
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    run_id = None
    if db.is_enabled():
        try:
            run_id = db.start_run(label, selection, trigger, settings.environment)
        except db.RunInProgress as exc:
            raise HTTPException(
                status_code=409,
                detail=f"Run #{exc.run_id} is still in progress. Wait for it to finish.",
            )

    try:
        run = run_tests(args)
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
        environment=settings.environment,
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
def list_runs(limit: int = 20, offset: int = 0, status: Optional[str] = None):
    if status and status not in db.RUN_STATUSES:
        raise HTTPException(status_code=400, detail="Unknown status filter")
    try:
        rows, total = db.list_runs(
            limit=max(1, min(limit, 100)), offset=max(0, offset), status=status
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


@protected.get("/runs/{run_id}")
def get_run(run_id: int):
    _require_db()
    try:
        run = db.get_run(run_id)
    except Exception as exc:
        logger.exception("Failed to load test run %s", run_id)
        raise HTTPException(status_code=503, detail=str(exc))
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return _iso(run)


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
def get_stats(window: int = 30):
    try:
        stats = db.dashboard_stats(window=max(1, min(window, 200)))
    except Exception as exc:
        logger.exception("Failed to compute stats")
        raise HTTPException(status_code=503, detail=str(exc))
    if stats is None:
        return {"database_enabled": False}
    stats["trend"] = [_iso(r) for r in stats["trend"]]
    stats["last_run"] = _iso(stats["last_run"]) if stats["last_run"] else None
    stats["database_enabled"] = True
    return stats


app.include_router(public)
app.include_router(protected)
