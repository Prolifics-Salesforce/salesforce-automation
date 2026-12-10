import os

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from backend import db
from backend.test_runner import run_all_tests
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

app = FastAPI(
    title="Salesforce Automation API",
    description="Backend API for Salesforce Test Automation",
    version="1.1.0",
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

router = APIRouter(prefix="/api")


@router.get("")
def home():
    return {"message": "Salesforce Automation API is running"}


@router.get("/health")
def health_check():
    database = db.check_connection()
    salesforce_configured = bool(
        os.getenv("SF_CLIENT_ID") and os.getenv("SF_CLIENT_SECRET")
    )
    return {
        "status": "healthy",
        "service": "Salesforce Automation API",
        "database": (
            "not_configured" if database is None
            else "connected" if database
            else "error"
        ),
        "salesforce_configured": salesforce_configured,
    }


def _serialise(run):
    out = dict(run)
    for key in ("started_at", "finished_at"):
        if out.get(key) is not None:
            out[key] = out[key].isoformat()
    return out


@router.post("/tests/run-all")
def execute_all_tests():

    run = run_all_tests()

    run_id = None
    db_error = None
    try:
        run_id = db.save_run(run)
    except Exception as exc:
        logger.exception("Failed to save test run to database")
        db_error = str(exc)

    result = _serialise(run)
    result["id"] = run_id
    result["db_error"] = db_error
    return result


@router.get("/runs")
def list_runs(limit: int = 20):
    try:
        runs = db.list_runs(limit=max(1, min(limit, 100)))
    except Exception as exc:
        logger.exception("Failed to load test runs")
        raise HTTPException(status_code=503, detail=str(exc))
    return {
        "database_enabled": db.is_enabled(),
        "runs": [_serialise(r) for r in runs],
    }


@router.get("/runs/{run_id}")
def get_run(run_id: int):
    try:
        run = db.get_run(run_id)
    except Exception as exc:
        logger.exception("Failed to load test run %s", run_id)
        raise HTTPException(status_code=503, detail=str(exc))
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return _serialise(run)


app.include_router(router)
