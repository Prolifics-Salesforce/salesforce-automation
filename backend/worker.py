"""Background work: API test runs of any length, and everything that must
happen while nobody has the portal open.

API test runs are split into batches of test files that each fit in one
serverless invocation. A run is worked on by whichever request holds its
lease: the request that started it hands off to /api/internal/work/<id>
(a request the server sends to itself), each worker request runs batches
until its time is nearly up and hands off again, and the once-a-minute
tick (/api/cron/tick, a Vercel cron job) picks up any run whose worker
died. Results are saved batch by batch, so nothing finished is lost.

The tick also follows Apex and deploy-check runs in Salesforce, starts
scheduled runs, sends alerts and cleans up test records left behind.
"""

import hashlib
import hmac
import os
import threading
import time

import requests

from backend import appsettings, db
from backend.pytest_portal_plugin import module_of
from backend.test_runner import run_tests, summarise
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

# Time one invocation spends on batches (Vercel maxDuration is 300s).
BUDGET_S = int(os.getenv("WORKER_BUDGET_S", "250"))
# Room kept for saving results and handing off.
MARGIN_S = 15
# A batch aims to take about this long, so runs make visible progress and
# a batch cut short loses little.
BATCH_TARGET_S = int(os.getenv("WORKER_BATCH_S", "120"))
DEFAULT_TEST_S = 8.0
# A test killed this many times for running out of time is given up on.
MAX_KILLS = 2
LEASE_S = BUDGET_S + 30
STOP_CHECK_S = 3


# ------------------------------------------------------------- planning

def plan_nodeids(tests, modules=None, nodeids=None, marker=None):
    """The test ids a run will execute, in suite order."""
    if nodeids:
        wanted = set(nodeids)
        chosen = [t for t in tests if t["nodeid"] in wanted]
    elif modules:
        wanted = set(modules)
        chosen = [t for t in tests if t["module"] in wanted]
    else:
        chosen = list(tests)
    if marker:
        chosen = [t for t in chosen if marker in (t.get("markers") or [])]
    return [t["nodeid"] for t in chosen]


def make_batches(nodeids, durations=None, target_s=BATCH_TARGET_S):
    """Group tests into batches of whole files of about target_s seconds.

    A file longer than that on its own is split by test.
    """
    durations = durations or {}

    def cost(n):
        return durations.get(n) or DEFAULT_TEST_S

    files = {}
    for n in nodeids:
        files.setdefault(n.split("::", 1)[0], []).append(n)

    batches, current, current_s = [], [], 0.0
    for ids in files.values():
        file_s = sum(cost(n) for n in ids)
        if file_s > target_s:
            if current:
                batches.append(current)
                current, current_s = [], 0.0
            chunk, chunk_s = [], 0.0
            for n in ids:
                if chunk and chunk_s + cost(n) > target_s:
                    batches.append(chunk)
                    chunk, chunk_s = [], 0.0
                chunk.append(n)
                chunk_s += cost(n)
            if chunk:
                batches.append(chunk)
            continue
        if current and current_s + file_s > target_s:
            batches.append(current)
            current, current_s = [], 0.0
        current.extend(ids)
        current_s += file_s
    if current:
        batches.append(current)
    return batches


def new_plan(nodeids, durations=None):
    batches = make_batches(nodeids, durations)
    return {
        "total": len(nodeids),
        "batches": batches,
        "next": 0,
        "kills": {},
        "estimates": {n: round(durations[n], 2) for n in nodeids if durations and n in durations},
    }


def _estimate(plan, batch):
    est = plan.get("estimates") or {}
    return sum(est.get(n) or DEFAULT_TEST_S for n in batch)


# ------------------------------------------------------------- working

def _merge_progress(base, snapshot, plan):
    results = list(base.get("results") or []) + list(snapshot.get("results") or [])
    counts = {"passed": 0, "failed": 0, "skipped": 0, "error": 0}
    for _, outcome, _ in results:
        counts[outcome if outcome in counts else "error"] += 1
    return {
        "total": plan["total"],
        "done": len(results),
        "counts": counts,
        "current": snapshot.get("current"),
        "results": results,
        "batch": plan["next"] + 1,
        "batches": len(plan["batches"]),
    }


def _stop_checker(run_id):
    state = {"at": 0.0, "stop": False}

    def should_stop():
        now = time.monotonic()
        if now - state["at"] >= STOP_CHECK_S:
            state["at"] = now
            state["stop"] = db.run_status(run_id) != "running"
        return state["stop"]

    return should_stop


def _platform(row):
    return (row.get("selection") or {}).get("platform") or "salesforce"


def _run_env(row):
    from backend import connections, sn_instances

    conn_ref = (row.get("selection") or {}).get("connection_id")
    if _platform(row) == "servicenow":
        return sn_instances.run_env(sn_instances.resolve(conn_ref))
    creds = connections.resolve(conn_ref)
    return connections.run_env(creds)


def drive(run_id, budget_s=BUDGET_S):
    """Work on an API run for up to budget_s seconds.

    Returns "finished", "continue" (more batches left), or "busy" (another
    worker holds the run, or it is not a running API run).
    """
    t0 = time.monotonic()
    row = db.claim_run(run_id, LEASE_S)
    if not row:
        return "busy"
    try:
        plan = row["plan"]
        progress = row["progress"] or {"results": []}
        try:
            env = _run_env(row)
        except Exception as exc:
            logger.exception("Run %s: cannot resolve its org or instance", run_id)
            what = "ServiceNow instance" if _platform(row) == "servicenow" else "Salesforce org"
            db.save_batch(run_id, [], "", f"Cannot use the chosen {what}: {exc}\n", plan, progress)
            _finish(run_id, "error")
            return "finished"
        ran_one = False
        should_stop = _stop_checker(run_id)
        while plan["next"] < len(plan["batches"]):
            if db.run_status(run_id) != "running":
                break
            batch = plan["batches"][plan["next"]]
            remaining = budget_s - (time.monotonic() - t0) - MARGIN_S
            if remaining < 30 or (ran_one and remaining < _estimate(plan, batch) * 1.5):
                return "continue"
            ran_one = True
            base = dict(progress)
            try:
                result = run_tests(
                    batch,
                    timeout=remaining,
                    extra_env=env,
                    on_progress=lambda snap: db.update_progress(run_id, _merge_progress(base, snap, plan)),
                    should_stop=should_stop,
                    platform=_platform(row),
                )
            except Exception as exc:
                # Never lose the run: record the batch as errored and close it.
                logger.exception("Run %s: batch could not run", run_id)
                db.save_batch(run_id, [], "", f"The test batch could not run: {exc}\n", plan, progress)
                _finish(run_id, "error")
                return "finished"
            _after_batch(run_id, plan, base, batch, result)
            if result["status"] == "error":
                plan["errored"] = True
            progress = _merge_progress(base, {"results": [
                [t["nodeid"], t["outcome"], t.get("duration_s")] for t in result["tests"]]}, plan)
            progress["batch"] = min(plan["next"] + 1, len(plan["batches"]))
            db.save_batch(run_id, result["tests"], _batch_header(plan, batch) + (result["output"] or ""),
                          _batch_errors(result), plan, progress)
            if result["status"] == "aborted":
                break
        status = db.run_status(run_id)
        if status == "running" and plan["next"] < len(plan["batches"]):
            return "continue"
        _finish(run_id, "error" if plan.get("errored") else None)
        return "finished"
    finally:
        db.release_run(run_id)


def _batch_header(plan, batch):
    n, total = plan["next"], len(plan["batches"])
    return f"\n===== batch {min(n, total)} of {total} ({len(batch)} tests) =====\n"


def _batch_errors(result):
    if result["status"] in ("error",) and result.get("errors"):
        return result["errors"] + "\n"
    if result["status"] == "timeout":
        return (result.get("errors") or "") + "\n"
    return ""


def _after_batch(run_id, plan, base, batch, result):
    """Advance the plan past a batch; re-queue what a time-out cut off."""
    done = {t["nodeid"] for t in result["tests"]}
    plan["next"] += 1
    if result["status"] != "timeout":
        return
    unfinished = [n for n in batch if n not in done]
    killed = result.get("current")
    if killed:
        kills = plan.setdefault("kills", {})
        kills[killed] = kills.get(killed, 0) + 1
        if kills[killed] >= MAX_KILLS:
            unfinished = [n for n in unfinished if n != killed]
            result["tests"].append({
                "nodeid": killed, "module": module_of(killed),
                "file": killed.split("::", 1)[0], "name": killed.split("::")[-1],
                "markers": [], "outcome": "error", "duration_s": None,
                "message": "This test did not finish within the time one test may take "
                           f"(about {BUDGET_S - MARGIN_S} seconds), twice. It was stopped.",
                "details": None,
            })
    if unfinished:
        plan["batches"].insert(plan["next"], unfinished)


def _finish(run_id, status):
    """Close the run; status None means: decide from the results."""
    db.finish_batched_run(run_id, status)
    _after_finish(run_id)


def _after_finish(run_id):
    try:
        from backend import alerts
        alerts.run_finished(run_id)
    except Exception:
        logger.exception("Could not send the alert for run %s", run_id)


# ------------------------------------------------------- handing off

def work_token(run_id):
    secret = appsettings.server_secret()
    return hmac.new(secret.encode(), f"work:{run_id}".encode(), hashlib.sha256).hexdigest()


def valid_work_token(run_id, token):
    return bool(token) and hmac.compare_digest(work_token(run_id), token)


def public_base_url(request):
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    return f"{proto}://{host}"


def kick(run_id, base_url, cookie=None):
    """Ask this server to work on the run in a new request (fire and forget).

    If the request is lost, the next tick picks the run up within a minute.
    """
    if not base_url:
        return False
    headers = {"X-Worker-Token": work_token(run_id)}
    if cookie:
        # Lets the request through Vercel's preview-deployment protection.
        headers["Cookie"] = cookie
    try:
        requests.post(f"{base_url}/api/internal/work/{run_id}", headers=headers, timeout=(5, 1.5))
    except requests.exceptions.ReadTimeout:
        return True  # delivered; the worker keeps going on its own
    except requests.RequestException:
        logger.exception("Could not hand run %s to a worker; the tick will pick it up", run_id)
        return False
    return True


# ------------------------------------------------------------- the tick

def tick(budget_s=BUDGET_S):
    """Everything that must happen with nobody watching. Safe to call any
    number of times at once: each job is claimed before it is done."""
    from backend import alerts, apex, schedules, sweeper

    t0 = time.monotonic()
    report = {}
    if not db.is_enabled():
        return {"skipped": "no database"}

    def safe(name, fn):
        try:
            report[name] = fn()
        except Exception as exc:
            logger.exception("Tick step %s failed", name)
            report[name] = f"error: {exc}"

    for run in db.running_runs():
        if run["kind"] in ("apex", "deploy"):
            safe(f"sync_{run['id']}", lambda r=run: apex.sync_any(r["id"], force=True))

    safe("schedules", schedules.start_due)
    safe("alerts", alerts.flush)
    safe("sweeper", sweeper.maybe_sweep)

    for run in db.running_runs():
        if run["kind"] in ("pytest", "sn"):
            left = budget_s - (time.monotonic() - t0)
            if left > 60:
                safe(f"drive_{run['id']}", lambda r=run, s=left: drive(r["id"], s))
    return report


# A long-running local server has no cron: tick from a thread instead.
_local_ticker = {"started": False}


def start_local_ticker(interval_s=30):
    if os.getenv("VERCEL") or os.getenv("PORTAL_LOCAL_TICK", "1") == "0" or _local_ticker["started"]:
        return
    _local_ticker["started"] = True

    def loop():
        while True:
            time.sleep(interval_s)
            try:
                tick()
            except Exception:
                logger.exception("Local tick failed")

    threading.Thread(target=loop, name="portal-ticker", daemon=True).start()
    logger.info("Local background ticker started (every %ss)", interval_s)


def summary_of(tests):
    return summarise(tests)
