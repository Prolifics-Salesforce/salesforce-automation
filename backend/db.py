"""Postgres storage for test runs, per-test results and statistics.

Uses DATABASE_URL (or POSTGRES_URL), which the Vercel Neon integration
injects. Without it, history is disabled and the API still works.
"""

import json
import os
import threading
import time
from contextlib import contextmanager

from framework.utilities.logger import get_logger


logger = get_logger(__name__)

_schema_ready = False

# A run is "active" while its row says running. API runs are worked on in
# batches by the background worker, which touches synced_at as it goes; one
# nobody has worked on for this long is treated as aborted. Apex runs are
# executed by Salesforce and followed by the worker every minute, so they
# are only given up on after a day.
STALE_RUN_MINUTES = 15
STALE_APEX_RUN_MINUTES = 24 * 60

RUN_LOCK_KEY = 4815162342


def database_url():
    return os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL")


def is_enabled():
    return bool(database_url())


# Small connection pool. Opening a TLS connection to Neon costs several
# round trips, so warm processes (local server, warm Vercel functions) reuse
# idle connections instead of reconnecting on every request.
_POOL_MAX = 4
_PING_AFTER_S = 30
_pool = []  # [(conn, last_used_monotonic)]
_pool_lock = threading.Lock()


def _new_connection():
    import psycopg
    from psycopg.rows import dict_row

    # prepare_threshold=None: safe behind Neon's PgBouncer pooler.
    return psycopg.connect(
        database_url(),
        row_factory=dict_row,
        connect_timeout=10,
        prepare_threshold=None,
    )


def _checkout():
    while True:
        with _pool_lock:
            if not _pool:
                break
            conn, last_used = _pool.pop()
        if conn.closed:
            continue
        if time.monotonic() - last_used > _PING_AFTER_S:
            try:
                conn.execute("SELECT 1")
                conn.rollback()
            except Exception:
                conn.close()
                continue
        return conn
    return _new_connection()


@contextmanager
def _connect():
    conn = _checkout()
    healthy = False
    try:
        yield conn
        conn.commit()
        healthy = True
    except Exception:
        try:
            conn.rollback()
            healthy = True
        except Exception:
            pass
        raise
    finally:
        if healthy and not conn.closed:
            with _pool_lock:
                if len(_pool) < _POOL_MAX:
                    _pool.append((conn, time.monotonic()))
                    conn = None
        if conn is not None:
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

ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS scope_label TEXT;
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS selection   JSONB;
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS trigger     TEXT;
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS environment TEXT;
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS connection_id   INTEGER;
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS connection_name TEXT;
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS progress        JSONB;
-- 'pytest' (API tests run by the portal) or 'apex' (Apex tests run by Salesforce)
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS kind        TEXT NOT NULL DEFAULT 'pytest';
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS external_id TEXT;
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS synced_at   TIMESTAMPTZ;
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS coverage    JSONB;
-- API runs: the batches still to run (the background worker works through them)
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS plan        JSONB;
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS schedule_id INTEGER;
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS started_by  TEXT;
-- Warnings shown on the run page (e.g. coverage caveats)
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS notes       JSONB;
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS alerted_at  TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS sf_connections (
    id                 SERIAL PRIMARY KEY,
    name               TEXT NOT NULL UNIQUE,
    login_url          TEXT NOT NULL,
    api_version        TEXT NOT NULL,
    client_id          TEXT NOT NULL,
    client_secret_enc  TEXT NOT NULL,
    environment        TEXT,
    is_default         BOOLEAN NOT NULL DEFAULT FALSE,
    org_name           TEXT,
    last_check_at      TIMESTAMPTZ,
    last_check_ok      BOOLEAN,
    last_check_message TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE sf_connections ADD COLUMN IF NOT EXISTS org_type      TEXT;
ALTER TABLE sf_connections ADD COLUMN IF NOT EXISTS is_production BOOLEAN;
ALTER TABLE sf_connections ADD COLUMN IF NOT EXISTS allow_writes  BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE sf_connections ADD COLUMN IF NOT EXISTS can_run_apex  BOOLEAN;

-- ServiceNow instances the ServiceNow tests run against (passwords encrypted)
CREATE TABLE IF NOT EXISTS sn_instances (
    id                 SERIAL PRIMARY KEY,
    name               TEXT NOT NULL UNIQUE,
    instance_url       TEXT NOT NULL,
    api_user           TEXT NOT NULL,
    api_password_enc   TEXT NOT NULL,
    ui_user            TEXT,
    ui_password_enc    TEXT,
    atf_suite_id       TEXT,
    environment        TEXT,
    is_default         BOOLEAN NOT NULL DEFAULT FALSE,
    allow_writes       BOOLEAN NOT NULL DEFAULT FALSE,
    is_production      BOOLEAN,
    instance_name      TEXT,
    last_check_at      TIMESTAMPTZ,
    last_check_ok      BOOLEAN,
    last_check_message TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS custom_tests (
    id          SERIAL PRIMARY KEY,
    module      TEXT NOT NULL,
    filename    TEXT NOT NULL,
    description TEXT,
    content     TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (module, filename)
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

ALTER TABLE test_results ADD COLUMN IF NOT EXISTS details TEXT;
ALTER TABLE test_results ADD COLUMN IF NOT EXISTS file    TEXT;
ALTER TABLE test_results ADD COLUMN IF NOT EXISTS markers TEXT[];

CREATE TABLE IF NOT EXISTS apex_coverage (
    id              SERIAL PRIMARY KEY,
    run_id          INTEGER NOT NULL REFERENCES test_runs(id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    type            TEXT NOT NULL,
    covered         INTEGER NOT NULL,
    uncovered       INTEGER NOT NULL,
    percent         DOUBLE PRECISION,
    uncovered_lines INTEGER[]
);

ALTER TABLE apex_coverage ADD COLUMN IF NOT EXISTS covered_by JSONB;

CREATE TABLE IF NOT EXISTS app_settings (
    key        TEXT PRIMARY KEY,
    value      JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS activity_log (
    id     BIGSERIAL PRIMARY KEY,
    at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor  TEXT,
    role   TEXT,
    ip     TEXT,
    action TEXT NOT NULL,
    target TEXT,
    detail JSONB
);
CREATE INDEX IF NOT EXISTS idx_activity_log_at ON activity_log(at DESC);

CREATE TABLE IF NOT EXISTS schedules (
    id            SERIAL PRIMARY KEY,
    name          TEXT NOT NULL,
    kind          TEXT NOT NULL,
    selection     JSONB NOT NULL,
    connection_id TEXT,
    frequency     JSONB NOT NULL,
    timezone      TEXT NOT NULL DEFAULT 'UTC',
    enabled       BOOLEAN NOT NULL DEFAULT TRUE,
    next_run_at   TIMESTAMPTZ,
    last_run_at   TIMESTAMPTZ,
    last_run_id   INTEGER,
    created_by    TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS api_tokens (
    id           SERIAL PRIMARY KEY,
    name         TEXT NOT NULL,
    token_hash   TEXT NOT NULL UNIQUE,
    prefix       TEXT NOT NULL,
    created_by   TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ,
    revoked_at   TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS known_issues (
    nodeid     TEXT PRIMARY KEY,
    note       TEXT NOT NULL,
    link       TEXT,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_apex_coverage_run_id ON apex_coverage(run_id);
CREATE INDEX IF NOT EXISTS idx_test_results_run_id ON test_results(run_id);
CREATE INDEX IF NOT EXISTS idx_test_results_nodeid ON test_results(nodeid);
CREATE INDEX IF NOT EXISTS idx_test_runs_status    ON test_runs(status);

-- Early rows used JUnit-style ids (tests.api.x.test_y::t); align them with
-- pytest node ids (tests/api/x/test_y.py::t) so history joins up.
UPDATE test_results
SET nodeid = replace(split_part(nodeid, '::', 1), '.', '/') || '.py::'
             || split_part(nodeid, '::', 2)
WHERE nodeid NOT LIKE '%.py::%' AND nodeid LIKE '%::%' AND nodeid NOT LIKE 'apex/%';

-- Apex results (apex/Class::method) are not files; undo the rewrite above
-- for rows it changed before Apex ids were excluded from it.
UPDATE test_results SET nodeid = replace(nodeid, '.py::', '::')
WHERE nodeid LIKE 'apex/%.py::%';

UPDATE test_runs SET scope_label = 'Full suite' WHERE scope_label IS NULL;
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
    """True/False for a live DB, None when no DB is configured."""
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


def _expire_stale(conn):
    conn.execute(
        """
        UPDATE test_runs
        SET status = 'aborted',
            finished_at = COALESCE(finished_at, now()),
            errors = COALESCE(errors, 'Run did not finish (timed out or was interrupted).')
        WHERE status = 'running'
          AND CASE WHEN kind IN ('pytest', 'sn')
                   THEN COALESCE(synced_at, started_at) < now() - make_interval(mins => %s)
                   ELSE started_at < now() - make_interval(mins => %s) END
        """,
        (STALE_RUN_MINUTES, STALE_APEX_RUN_MINUTES),
    )


class RunInProgress(Exception):
    def __init__(self, run_id):
        super().__init__(f"Run #{run_id} is still in progress")
        self.run_id = run_id


def start_run(scope_label, selection, trigger, environment, connection=None, kind="pytest",
              plan=None, schedule_id=None, started_by=None):
    """Insert a 'running' row; refuses when any other run (API or Apex) is active."""
    ensure_schema()
    with _connect() as conn:
        # Serialise concurrent starts across serverless instances.
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (RUN_LOCK_KEY,))
        _expire_stale(conn)
        active = conn.execute(
            "SELECT id FROM test_runs WHERE status = 'running' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if active:
            raise RunInProgress(active["id"])
        row = conn.execute(
            """
            INSERT INTO test_runs (status, scope_label, selection, trigger,
                                   environment, connection_id, connection_name, kind,
                                   plan, schedule_id, started_by, progress)
            VALUES ('running', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                scope_label, json.dumps(selection), trigger, environment,
                (connection or {}).get("db_id"), (connection or {}).get("name"), kind,
                json.dumps(plan) if plan is not None else None, schedule_id, started_by,
                json.dumps({"total": plan["total"], "done": 0, "results": [],
                            "counts": {"passed": 0, "failed": 0, "skipped": 0, "error": 0}})
                if plan else None,
            ),
        ).fetchone()
        return row["id"]


def insert_finished_run(scope_label, selection, trigger, connection, kind, started_by, run):
    """Store a run that already happened elsewhere (imported results).
    Not blocked by a run in progress: nothing runs here."""
    ensure_schema()
    with _connect() as conn:
        row = conn.execute(
            """
            INSERT INTO test_runs (status, scope_label, selection, trigger, environment,
                                   connection_id, connection_name, kind, started_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (run["status"], scope_label, json.dumps(selection), trigger,
             (connection or {}).get("environment"), (connection or {}).get("db_id"),
             (connection or {}).get("name"), kind, started_by),
        ).fetchone()
    finish_run(row["id"], run)
    return row["id"]


def finish_run(run_id, run):
    with _connect() as conn:
        conn.execute(
            """
            UPDATE test_runs SET
                started_at = %s, finished_at = %s, duration_ms = %s,
                status = %s, return_code = %s,
                total = %s, passed = %s, failed = %s, skipped = %s,
                errors_count = %s, output = %s, errors = %s,
                progress = NULL
            WHERE id = %s
            """,
            (
                run["started_at"], run["finished_at"], run["duration_ms"],
                run["status"], run["return_code"],
                run["summary"]["total"], run["summary"]["passed"],
                run["summary"]["failed"], run["summary"]["skipped"],
                run["summary"]["errors"], run["output"], run["errors"],
                run_id,
            ),
        )
        # Saving the same run twice replaces its results, never doubles them.
        conn.execute("DELETE FROM test_results WHERE run_id = %s", (run_id,))
        if run["tests"]:
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO test_results (
                        run_id, nodeid, module, name, outcome, duration_s,
                        message, details, file, markers
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            run_id, t["nodeid"], t.get("module"), t["name"],
                            t["outcome"], t.get("duration_s"), t.get("message"),
                            t.get("details"), t.get("file"), t.get("markers") or [],
                        )
                        for t in run["tests"]
                    ],
                )


def set_external_id(run_id, external_id, progress=None):
    """Remember the Salesforce job an Apex run follows."""
    with _connect() as conn:
        conn.execute(
            "UPDATE test_runs SET external_id = %s, progress = COALESCE(%s, progress) WHERE id = %s",
            (external_id, json.dumps(progress) if progress is not None else None, run_id),
        )


SYNC_LEASE_S = 90


def claim_sync(run_id, min_interval_s=2):
    """The running Apex run's row if it is due a sync, else None.

    Many browsers poll at once; only one request at a time gets the row, so
    Salesforce is asked once, not once per viewer, and a run is finished
    once. The claim holds the row (synced_at in the future) until
    release_sync(), or for SYNC_LEASE_S if that request dies.
    """
    with _connect() as conn:
        return conn.execute(
            """
            UPDATE test_runs SET synced_at = now() + make_interval(secs => %s)
            WHERE id = %s AND status = 'running' AND kind IN ('apex', 'deploy')
              AND (synced_at IS NULL OR synced_at <= now() - make_interval(secs => %s))
            RETURNING id, external_id, selection, progress, started_at, connection_id
            """,
            (SYNC_LEASE_S, run_id, min_interval_s),
        ).fetchone()


def release_sync(run_id):
    with _connect() as conn:
        conn.execute("UPDATE test_runs SET synced_at = now() WHERE id = %s", (run_id,))


def save_coverage(run_id, classes, summary):
    with _connect() as conn:
        conn.execute("DELETE FROM apex_coverage WHERE run_id = %s", (run_id,))
        conn.execute("UPDATE test_runs SET coverage = %s WHERE id = %s", (json.dumps(summary), run_id))
        if classes:
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO apex_coverage (run_id, name, type, covered, uncovered, percent,
                                               uncovered_lines, covered_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [(run_id, c["name"], c["type"], c["covered"], c["uncovered"], c["percent"],
                      c.get("uncovered_lines") or [],
                      json.dumps(c["covered_by"]) if c.get("covered_by") else None) for c in classes],
                )


def add_note(run_id, note):
    """Attach a warning to a run (shown on its page)."""
    with _connect() as conn:
        conn.execute(
            "UPDATE test_runs SET notes = COALESCE(notes, '[]'::jsonb) || %s::jsonb WHERE id = %s",
            (json.dumps([note]), run_id),
        )


# ------------------------------------------------ batched API runs (worker)

def claim_run(run_id, lease_s):
    """Take the right to work on a running API run for lease_s seconds.

    Returns the row (with its plan and progress) or None when another
    worker holds it. release_run() hands it back early.
    """
    with _connect() as conn:
        return conn.execute(
            """
            UPDATE test_runs SET synced_at = now() + make_interval(secs => %s)
            WHERE id = %s AND status = 'running' AND kind IN ('pytest', 'sn') AND plan IS NOT NULL
              AND (synced_at IS NULL OR synced_at <= now())
            RETURNING id, plan, progress, selection, connection_id, started_at, trigger
            """,
            (lease_s, run_id),
        ).fetchone()


def release_run(run_id):
    with _connect() as conn:
        conn.execute("UPDATE test_runs SET synced_at = now() WHERE id = %s", (run_id,))


def run_kind_status(run_id):
    """(kind, status) of a run, or (None, None): a cheap lookup."""
    with _connect() as conn:
        row = conn.execute("SELECT kind, status FROM test_runs WHERE id = %s", (run_id,)).fetchone()
    return (row["kind"], row["status"]) if row else (None, None)


def run_status(run_id):
    with _connect() as conn:
        row = conn.execute("SELECT status FROM test_runs WHERE id = %s", (run_id,)).fetchone()
    return row["status"] if row else None


def running_runs():
    """Every running run (normally at most one)."""
    if not is_enabled():
        return []
    ensure_schema()
    with _connect() as conn:
        _expire_stale(conn)
        return conn.execute(
            "SELECT id, kind, synced_at, started_at FROM test_runs WHERE status = 'running' ORDER BY id"
        ).fetchall()


def save_batch(run_id, tests, output, errors, plan, progress):
    """Store one finished batch of an API run: its results, its output, and
    what is left to do. Results of tests saved before are replaced."""
    with _connect() as conn:
        nodeids = [t["nodeid"] for t in tests]
        if nodeids:
            conn.execute("DELETE FROM test_results WHERE run_id = %s AND nodeid = ANY(%s)", (run_id, nodeids))
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO test_results (run_id, nodeid, module, name, outcome, duration_s,
                                              message, details, file, markers)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [(run_id, t["nodeid"], t.get("module"), t["name"], t["outcome"], t.get("duration_s"),
                      t.get("message"), t.get("details"), t.get("file"), t.get("markers") or [])
                     for t in tests],
                )
        conn.execute(
            """
            UPDATE test_runs SET
                output = right(COALESCE(output, '') || %s, 2000000),
                errors = NULLIF(right(COALESCE(errors, '') || %s, 200000), ''),
                plan = %s, progress = CASE WHEN status = 'running' THEN %s ELSE progress END
            WHERE id = %s
            """,
            (output or "", errors or "", json.dumps(plan), json.dumps(progress), run_id),
        )


def finish_batched_run(run_id, status=None, return_code=None):
    """Close an API run from its saved results. Keeps an abort as aborted.

    status None: no_tests / failed / passed, decided from the results."""
    with _connect() as conn:
        counts = conn.execute(
            """
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE outcome = 'passed') AS passed,
                   count(*) FILTER (WHERE outcome = 'failed') AS failed,
                   count(*) FILTER (WHERE outcome = 'skipped') AS skipped,
                   count(*) FILTER (WHERE outcome NOT IN ('passed', 'failed', 'skipped')) AS errors
            FROM test_results WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()
        if status is None:
            status = ("no_tests" if not counts["total"]
                      else "failed" if counts["failed"] or counts["errors"] else "passed")
        conn.execute(
            """
            UPDATE test_runs SET
                status = CASE WHEN status = 'running' THEN %s ELSE status END,
                finished_at = COALESCE(finished_at, now()),
                duration_ms = (extract(epoch FROM COALESCE(finished_at, now()) - started_at) * 1000)::int,
                return_code = %s, total = %s, passed = %s, failed = %s, skipped = %s,
                errors_count = %s, progress = NULL, synced_at = now()
            WHERE id = %s
            """,
            (status, return_code, counts["total"], counts["passed"], counts["failed"],
             counts["skipped"], counts["errors"], run_id),
        )
        return counts


def test_durations(nodeids):
    """Average duration (s) of each test over its recent runs."""
    if not nodeids or not is_enabled():
        return {}
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT nodeid, avg(duration_s) AS d FROM (
                SELECT nodeid, duration_s,
                       row_number() OVER (PARTITION BY nodeid ORDER BY run_id DESC) AS n
                FROM test_results WHERE nodeid = ANY(%s) AND duration_s IS NOT NULL
            ) r WHERE n <= 5 GROUP BY nodeid
            """,
            (list(nodeids),),
        ).fetchall()
    return {r["nodeid"]: float(r["d"]) for r in rows}


def abort_run(run_id, message):
    """Mark a running run aborted (by a user); keeps what it recorded."""
    with _connect() as conn:
        row = conn.execute(
            """
            UPDATE test_runs
            SET status = 'aborted', finished_at = now(), errors = %s,
                duration_ms = (extract(epoch FROM now() - started_at) * 1000)::int
            WHERE id = %s AND status = 'running'
            RETURNING id
            """,
            (message[:4000], run_id),
        ).fetchone()
    return bool(row)


def update_progress(run_id, progress):
    """Store the live progress of a running run (read by every viewer)."""
    with _connect() as conn:
        conn.execute(
            "UPDATE test_runs SET progress = %s WHERE id = %s AND status = 'running'",
            (json.dumps(progress), run_id),
        )


def active_run():
    """The run in progress right now, with its live progress, or None."""
    if not is_enabled():
        return None
    ensure_schema()
    with _connect() as conn:
        _expire_stale(conn)
        return conn.execute(
            """
            SELECT id, started_at, scope_label, trigger, connection_name, progress, kind
            FROM test_runs WHERE status = 'running' ORDER BY id DESC LIMIT 1
            """
        ).fetchone()


_FAILING = ("failed", "error")


def _changes(conn, run_id, tests):
    """Compare a finished run with the latest earlier run that shared tests."""
    outcomes = {t["nodeid"]: t["outcome"] for t in tests}
    if not outcomes:
        return None
    earlier = [r["id"] for r in conn.execute(
        "SELECT id FROM test_runs WHERE id < %s AND status NOT IN ('running', 'aborted') "
        "AND kind = (SELECT kind FROM test_runs WHERE id = %s) ORDER BY id DESC LIMIT 15",
        (run_id, run_id),
    ).fetchall()]
    if not earlier:
        return None
    rows = conn.execute(
        "SELECT run_id, nodeid, outcome FROM test_results "
        "WHERE run_id = ANY(%s) AND nodeid = ANY(%s)",
        (earlier, list(outcomes)),
    ).fetchall()
    by_run = {}
    for row in rows:
        by_run.setdefault(row["run_id"], {})[row["nodeid"]] = row["outcome"]
    if not by_run:
        return None
    # The latest earlier run covering at least half of these tests;
    # otherwise the one that shares the most.
    half = len(outcomes) / 2
    base_id = next((rid for rid in earlier if len(by_run.get(rid, ())) >= half), None)
    if base_id is None:
        base_id = max(by_run, key=lambda rid: (len(by_run[rid]), rid))
    before = by_run[base_id]
    if len(before) < len(outcomes) / 4:
        return None  # too little in common to be a meaningful comparison
    changes = {"base_id": base_id, "shared": len(before), "new_failures": [],
               "fixed": [], "still_failing": [], "new_tests": []}
    for nodeid, now in outcomes.items():
        was = before.get(nodeid)
        if was is None:
            changes["new_tests"].append(nodeid)
        elif now in _FAILING and was not in _FAILING:
            changes["new_failures"].append(nodeid)
        elif now == "passed" and was in _FAILING:
            changes["fixed"].append(nodeid)
        elif now in _FAILING and was in _FAILING:
            changes["still_failing"].append(nodeid)
    return changes


def fail_run(run_id, message):
    """Mark a run as errored when the runner itself crashed."""
    with _connect() as conn:
        conn.execute(
            """
            UPDATE test_runs
            SET status = 'error', finished_at = now(), errors = %s
            WHERE id = %s
            """,
            (message[:4000], run_id),
        )


RUN_COLUMNS = """
    id, started_at, finished_at, duration_ms, status, return_code,
    total, passed, failed, skipped, errors_count, scope_label, trigger,
    environment, connection_id, connection_name, kind, coverage,
    schedule_id, started_by, notes
"""

RUN_STATUSES = {"running", "passed", "failed", "error", "timeout",
                "no_tests", "aborted"}


SERVICENOW_KINDS = ("sn", "sn_ui")


def list_runs(limit=20, offset=0, status=None, kind=None, platform=None):
    """platform 'salesforce' or 'servicenow' limits the list to that platform's runs."""
    if not is_enabled():
        return [], 0
    ensure_schema()
    clauses, params = [], []
    if status:
        clauses.append("status = %s")
        params.append(status)
    if kind:
        clauses.append("kind = %s")
        params.append(kind)
    if platform == "servicenow":
        clauses.append("kind IN ('sn', 'sn_ui')")
    elif platform == "salesforce":
        clauses.append("kind NOT IN ('sn', 'sn_ui')")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _connect() as conn:
        _expire_stale(conn)
        total = conn.execute(
            f"SELECT count(*) AS n FROM test_runs {where}", params
        ).fetchone()["n"]
        rows = conn.execute(
            f"SELECT {RUN_COLUMNS} FROM test_runs {where} "
            "ORDER BY id DESC LIMIT %s OFFSET %s",
            params + [limit, offset],
        ).fetchall()
    return rows, total


def get_run(run_id):
    if not is_enabled():
        return None
    ensure_schema()
    with _connect() as conn:
        _expire_stale(conn)
        run = conn.execute(
            f"SELECT {RUN_COLUMNS}, selection, output, errors, progress, external_id "
            "FROM test_runs WHERE id = %s",
            (run_id,),
        ).fetchone()
        if not run:
            return None
        run["tests"] = conn.execute(
            """
            SELECT nodeid, module, file, name, outcome, duration_s,
                   message, details, markers
            FROM test_results WHERE run_id = %s ORDER BY id
            """,
            (run_id,),
        ).fetchall()
        prev = conn.execute(
            "SELECT max(id) AS id FROM test_runs WHERE id < %s",
            (run_id,),
        ).fetchone()["id"]
        nxt = conn.execute(
            "SELECT min(id) AS id FROM test_runs WHERE id > %s",
            (run_id,),
        ).fetchone()["id"]
        run["previous_id"], run["next_id"] = prev, nxt
        run["coverage_classes"] = conn.execute(
            """
            SELECT name, type, covered, uncovered, percent, uncovered_lines, covered_by
            FROM apex_coverage WHERE run_id = %s ORDER BY percent NULLS LAST, name
            """,
            (run_id,),
        ).fetchall() if run["kind"] in ("apex", "deploy") else []
        run["known_issues"] = {
            r["nodeid"]: {"note": r["note"], "link": r["link"]}
            for r in conn.execute(
                "SELECT nodeid, note, link FROM known_issues WHERE nodeid = ANY(%s)",
                ([t["nodeid"] for t in run["tests"]],),
            ).fetchall()
        }
        run["changes"] = None
        if run["status"] not in ("running", "aborted"):
            try:
                run["changes"] = _changes(conn, run_id, run["tests"])
            except Exception:
                run["changes"] = None
        return run


_COMPLETED = "status NOT IN ('running', 'aborted')"
_KINDS = ("pytest", "apex", "deploy", "ui", "sn", "sn_ui")


def dashboard_stats(window=30, kind="pytest"):
    """Aggregates over the last `window` completed runs of one kind."""
    assert kind in _KINDS
    if not is_enabled():
        return None
    ensure_schema()
    with _connect() as conn:
        _expire_stale(conn)
        totals = conn.execute(
            f"""
            SELECT count(*) AS total_runs,
                   count(*) FILTER (WHERE started_at > now() - interval '7 days') AS runs_7d,
                   count(*) FILTER (WHERE status = 'running') AS running
            FROM test_runs WHERE kind = %s
            """,
            (kind,),
        ).fetchone()

        agg = conn.execute(
            f"""
            WITH recent AS (
                SELECT * FROM test_runs WHERE {_COMPLETED} AND kind = %s
                ORDER BY id DESC LIMIT %s
            )
            SELECT count(*) AS runs,
                   COALESCE(sum(passed), 0) AS passed,
                   COALESCE(sum(failed + errors_count), 0) AS failed,
                   COALESCE(sum(skipped), 0) AS skipped,
                   count(*) FILTER (WHERE status = 'passed') AS passed_runs,
                   avg(duration_ms)::int AS avg_duration_ms
            FROM recent
            """,
            (kind, window),
        ).fetchone()

        trend = conn.execute(
            f"""
            SELECT * FROM (
                SELECT id, started_at, status, passed, failed, skipped,
                       errors_count, total, duration_ms, scope_label, coverage
                FROM test_runs WHERE {_COMPLETED} AND kind = %s
                ORDER BY id DESC LIMIT %s
            ) t ORDER BY id ASC
            """,
            (kind, window),
        ).fetchall()

        last_run = conn.execute(
            f"SELECT {RUN_COLUMNS} FROM test_runs WHERE kind = %s ORDER BY id DESC LIMIT 1",
            (kind,),
        ).fetchone()

    executed = agg["passed"] + agg["failed"]
    return {
        "window": window,
        "total_runs": totals["total_runs"],
        "runs_7d": totals["runs_7d"],
        "running": totals["running"],
        "runs_in_window": agg["runs"],
        "pass_rate": round(100 * agg["passed"] / executed, 1) if executed else None,
        "run_success_rate": (
            round(100 * agg["passed_runs"] / agg["runs"], 1) if agg["runs"] else None
        ),
        "avg_duration_ms": agg["avg_duration_ms"],
        "trend": trend,
        "last_run": last_run,
    }


def test_stats(window=30, kind="pytest"):
    """Per-test history over the last `window` completed runs of one kind, keyed by nodeid."""
    assert kind in _KINDS
    if not is_enabled():
        return {}
    ensure_schema()
    with _connect() as conn:
        rows = conn.execute(
            f"""
            WITH recent AS (
                SELECT id FROM test_runs WHERE {_COMPLETED} AND kind = %s
                ORDER BY id DESC LIMIT %s
            )
            SELECT r.nodeid,
                   max(r.module) AS module,
                   max(r.name) AS name,
                   count(*) AS runs,
                   count(*) FILTER (WHERE r.outcome = 'passed') AS passed,
                   count(*) FILTER (WHERE r.outcome IN ('failed', 'error')) AS failed,
                   count(*) FILTER (WHERE r.outcome = 'skipped') AS skipped,
                   avg(r.duration_s) AS avg_duration_s,
                   max(r.run_id) AS last_run_id,
                   (array_agg(r.outcome ORDER BY r.run_id DESC))[1] AS last_outcome,
                   (array_agg(r.message ORDER BY r.run_id DESC))[1] AS last_message,
                   array_agg(r.outcome ORDER BY r.run_id ASC) AS outcomes
            FROM test_results r
            JOIN recent ON recent.id = r.run_id
            GROUP BY r.nodeid
            """,
            (kind, window),
        ).fetchall()

    stats = {}
    for row in rows:
        all_outcomes = row.pop("outcomes")
        # Setup/collection errors are environment problems (e.g. missing
        # credentials), not test flakiness, so only pass/fail counts here.
        executed_outcomes = [o for o in all_outcomes if o in ("passed", "failed")]
        # Flaky = result flips between pass and fail at least twice in the
        # window (a single fix or a single regression is not flakiness).
        flips = sum(
            1 for a, b in zip(executed_outcomes, executed_outcomes[1:])
            if (a == "passed") != (b == "passed")
        )
        executed = row["passed"] + row["failed"]
        row["pass_rate"] = round(100 * row["passed"] / executed, 1) if executed else None
        row["flaky"] = flips >= 2
        row["flips"] = flips
        row["history"] = all_outcomes[-10:]
        stats[row["nodeid"]] = row
    return stats
