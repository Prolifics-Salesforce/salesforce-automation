"""Postgres storage for test-run history.

Uses the DATABASE_URL (or POSTGRES_URL) env var that the Vercel Neon
integration injects. When neither is set, history is disabled and the
API keeps working without a database.
"""

import os
from contextlib import contextmanager

from framework.utilities.logger import get_logger


logger = get_logger(__name__)

_schema_ready = False


def database_url():
    return os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL")


def is_enabled():
    return bool(database_url())


@contextmanager
def _connect():
    import psycopg
    from psycopg.rows import dict_row

    conn = psycopg.connect(
        database_url(),
        row_factory=dict_row,
        connect_timeout=10,
    )
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS test_runs (
    id            SERIAL PRIMARY KEY,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at   TIMESTAMPTZ,
    duration_ms   INTEGER,
    status        TEXT NOT NULL,
    return_code   INTEGER,
    total         INTEGER NOT NULL DEFAULT 0,
    passed        INTEGER NOT NULL DEFAULT 0,
    failed        INTEGER NOT NULL DEFAULT 0,
    skipped       INTEGER NOT NULL DEFAULT 0,
    errors_count  INTEGER NOT NULL DEFAULT 0,
    output        TEXT,
    errors        TEXT
);

CREATE TABLE IF NOT EXISTS test_results (
    id          SERIAL PRIMARY KEY,
    run_id      INTEGER NOT NULL REFERENCES test_runs(id) ON DELETE CASCADE,
    nodeid      TEXT NOT NULL,
    module      TEXT,
    name        TEXT NOT NULL,
    outcome     TEXT NOT NULL,
    duration_s  DOUBLE PRECISION,
    message     TEXT
);

CREATE INDEX IF NOT EXISTS idx_test_results_run_id
    ON test_results(run_id);
"""


def ensure_schema():
    global _schema_ready
    if _schema_ready or not is_enabled():
        return
    with _connect() as conn:
        conn.execute(SCHEMA)
    _schema_ready = True
    logger.info("Database schema is ready")


def check_connection():
    """Return True/False for a live DB, None when no DB is configured."""
    if not is_enabled():
        return None
    try:
        ensure_schema()
        with _connect() as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:
        logger.exception("Database connection check failed")
        return False


def save_run(run):
    """Persist a run and its per-test results. Returns the new run id."""
    if not is_enabled():
        return None

    ensure_schema()

    with _connect() as conn:
        row = conn.execute(
            """
            INSERT INTO test_runs (
                started_at, finished_at, duration_ms, status, return_code,
                total, passed, failed, skipped, errors_count, output, errors
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                run["started_at"],
                run["finished_at"],
                run["duration_ms"],
                run["status"],
                run["return_code"],
                run["summary"]["total"],
                run["summary"]["passed"],
                run["summary"]["failed"],
                run["summary"]["skipped"],
                run["summary"]["errors"],
                run["output"],
                run["errors"],
            ),
        ).fetchone()

        run_id = row["id"]

        if run["tests"]:
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO test_results (
                        run_id, nodeid, module, name, outcome,
                        duration_s, message
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            run_id,
                            t["nodeid"],
                            t["module"],
                            t["name"],
                            t["outcome"],
                            t["duration_s"],
                            t["message"],
                        )
                        for t in run["tests"]
                    ],
                )

    return run_id


def list_runs(limit=20):
    if not is_enabled():
        return []

    ensure_schema()

    with _connect() as conn:
        return conn.execute(
            """
            SELECT id, started_at, finished_at, duration_ms, status,
                   return_code, total, passed, failed, skipped, errors_count
            FROM test_runs
            ORDER BY id DESC
            LIMIT %s
            """,
            (limit,),
        ).fetchall()


def get_run(run_id):
    if not is_enabled():
        return None

    ensure_schema()

    with _connect() as conn:
        run = conn.execute(
            "SELECT * FROM test_runs WHERE id = %s",
            (run_id,),
        ).fetchone()

        if not run:
            return None

        run["tests"] = conn.execute(
            """
            SELECT nodeid, module, name, outcome, duration_s, message
            FROM test_results
            WHERE run_id = %s
            ORDER BY id
            """,
            (run_id,),
        ).fetchall()

        return run
