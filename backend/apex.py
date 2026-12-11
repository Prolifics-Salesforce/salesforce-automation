"""Apex test runs in the portal: the org's test classes, starting a run,
following it while Salesforce executes it, aborting it, and saving results
and code coverage.

Salesforce runs Apex tests asynchronously, often for longer than one
serverless request may last. So a run is started in one request and then
advanced by sync(), which the background tick calls every minute (so a run
finishes and is saved with nobody watching) and the live views call while
they poll (/runs/active, /runs/{id}); db.claim_sync() lets only one request
per interval ask Salesforce, however many people are watching.
"""

import threading
import time
from collections import Counter
from datetime import datetime, timezone

import requests

from backend import connections, db
from framework.clients.salesforce_client import SalesforceApiError, SalesforceClient
from framework.services.apex_test_service import (
    DEPLOY_THRESHOLD, ApexError, ApexTestService, coverage_summary,
)
from framework.services.apex_test_service import utc_now
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

_CLIENT_TTL_S = 600     # reuse a signed-in client (Salesforce tokens last longer)
_CATALOG_TTL_S = 60     # the class list changes rarely; refresh=true skips the cache
_QUEUE_GRACE_S = 120    # a job with no queued classes after this has failed
_ABORT_WAIT_S = 10

_lock = threading.Lock()
_clients = {}           # creds key -> (client, created_monotonic)
_catalogs = {}          # creds key -> (created_monotonic, catalog)


def _key(creds):
    return (creds.get("db_id"), creds["login_url"], creds["client_id"])


def _creds(connection_id):
    try:
        creds = connections.resolve(connection_id)
    except ValueError as exc:
        raise ApexError(str(exc)) from exc
    if not creds:
        raise ApexError("No Salesforce org is configured. Add one under Settings.")
    return creds


def service_for(creds):
    """An ApexTestService signed in to the org (signed-in clients are reused)."""
    key = _key(creds)
    with _lock:
        hit = _clients.get(key)
        if hit and time.monotonic() - hit[1] < _CLIENT_TTL_S:
            return ApexTestService(hit[0])
    client = SalesforceClient(credentials=creds)
    try:
        client.connect()
    except requests.RequestException as exc:
        detail = ""
        if getattr(exc, "response", None) is not None:
            try:
                detail = exc.response.json().get("error_description") or ""
            except ValueError:
                detail = exc.response.text[:200]
        raise ApexError(f"Could not sign in to {creds['name']}: {detail or exc.__class__.__name__}") from exc
    with _lock:
        _clients[key] = (client, time.monotonic())
    return ApexTestService(client)


def _forget_catalog(creds):
    with _lock:
        _catalogs.pop(_key(creds), None)


# ------------------------------------------------------------- catalog

def catalog(connection_id=None, refresh=False):
    """The org's Apex test classes (with each method's history in the portal)
    and its code classes / triggers with their current coverage."""
    creds = _creds(connection_id)
    key = _key(creds)
    with _lock:
        hit = _catalogs.get(key)
    if hit and not refresh and time.monotonic() - hit[0] < _CATALOG_TTL_S:
        data = hit[1]
    else:
        svc = service_for(creds)
        classes = svc.classes()
        coverage = svc.coverage_by_class()
        data = {
            "connection": {"id": creds.get("db_id") or connections.ENV_ID, "name": creds["name"]},
            "org": svc.org(),
            "can_run": svc.can_run_tests(),
            "org_wide_coverage": svc.org_wide_coverage(),
            "threshold": DEPLOY_THRESHOLD,
            "settings": svc.settings(),
            "suites": svc.suites(),
            "flows": svc.flows(),
            "test_classes": classes["test_classes"],
            "code": sorted(
                [{"name": c["name"], "type": "class", "valid": c["valid"], "needs_compile": c["needs_compile"],
                  **_cov(coverage, c["name"])}
                 for c in classes["code_classes"]]
                + [{"name": t, "type": "trigger", "valid": True, "needs_compile": False, **_cov(coverage, t)}
                   for t in svc.triggers()],
                key=lambda c: (c["percent"] if c["percent"] is not None else -1, c["name"]),
            ),
        }
        with _lock:
            _catalogs[key] = (time.monotonic(), data)

    stats = {}
    try:
        stats = db.test_stats(kind="apex")
    except Exception:
        logger.exception("Could not load Apex test history")
    test_classes = []
    for cls in data["test_classes"]:
        methods = []
        for name in cls["methods"]:
            node = f"apex/{cls['name']}::{name}"
            s = stats.get(node, {})
            methods.append({
                "name": name, "nodeid": node,
                "last_outcome": s.get("last_outcome"), "last_run_id": s.get("last_run_id"),
                "last_message": s.get("last_message"), "pass_rate": s.get("pass_rate"),
                "avg_duration_s": s.get("avg_duration_s"), "flaky": s.get("flaky", False),
                "history": s.get("history", []),
            })
        test_classes.append({**cls, "methods": methods})

    code = data["code"]
    return {
        **data,
        "test_classes": test_classes,
        "summary": {
            "test_classes": len(test_classes),
            "test_methods": sum(len(c["methods"]) for c in test_classes),
            "code_units": len(code),
            "below_threshold": sum(1 for c in code if c["percent"] is not None and c["percent"] < DEPLOY_THRESHOLD),
            "without_coverage": sum(1 for c in code if c["percent"] is None),
            "needs_compile": sum(1 for c in data["test_classes"] if c.get("needs_compile"))
            + sum(1 for c in code if c.get("needs_compile")),
        },
    }


def _cov(coverage, name):
    c = coverage.get(name)
    if not c:
        return {"covered": None, "uncovered": None, "percent": None}
    return {"covered": c["covered"], "uncovered": c["uncovered"], "percent": c["percent"]}


# --------------------------------------------------------------- start

def _test_classes(creds):
    """The org's current test classes (fresh, to validate a run) and whether
    the user may run them."""
    svc = service_for(creds)
    return svc.classes()["test_classes"], svc.can_run_tests()


def start(connection_id=None, tests=None, run_local_tests=False, trigger="Portal",
          run_all=False, suite_ids=None, started_by=None, schedule_id=None):
    """Queue Apex tests in the org; returns the portal run id."""
    creds = _creds(connection_id)
    test_classes, can_run = _test_classes(creds)
    if can_run is False:
        raise ApexError(
            f"The integration user of {creds['name']} cannot run Apex tests: it needs the "
            "'Author Apex' permission (give it through a permission set)."
        )
    by_id = {c["id"]: c for c in test_classes}
    suites = []

    if run_all:
        chosen = [{"class_id": c["id"], "class_name": c["name"], "methods": None} for c in test_classes]
        label = "Apex · all tests (including packages)"
    elif run_local_tests:
        if not by_id:
            raise ApexError(f"{creds['name']} has no Apex test classes of its own")
        chosen = [{"class_id": c["id"], "class_name": c["name"], "methods": None} for c in test_classes]
        label = "Apex · all local tests"
    elif suite_ids:
        known = {s["id"]: s for s in service_for(creds).suites()}
        suites = [known.get(s) for s in suite_ids]
        if not all(suites):
            raise ApexError("Unknown Apex test suite")
        class_ids = list(dict.fromkeys(c for s in suites for c in s["class_ids"]))
        chosen = [{"class_id": c, "class_name": by_id[c]["name"], "methods": None} for c in class_ids if c in by_id]
        if not chosen:
            raise ApexError("The chosen suite has no test classes")
        label = "Apex · suite " + ", ".join(s["name"] for s in suites)
    else:
        chosen = []
        for t in tests or []:
            cls = by_id.get(t.get("class_id"))
            if not cls:
                raise ApexError(f"{t.get('class_id')!r} is not an Apex test class in {creds['name']}")
            known = set(cls["methods"])
            methods = [m for m in (t.get("methods") or []) if m]
            unknown = [m for m in methods if m not in known]
            if unknown:
                raise ApexError(f"{cls['name']} has no test method {', '.join(unknown)}")
            chosen.append({"class_id": cls["id"], "class_name": cls["name"],
                           "methods": methods if methods and len(methods) < len(known) else None})
        if not chosen:
            raise ApexError("Choose at least one Apex test class")
        if len(chosen) == 1:
            c = chosen[0]
            label = f"Apex · {c['class_name']}" + (f" ({len(c['methods'])} of {len(by_id[c['class_id']]['methods'])} methods)" if c["methods"] else "")
        else:
            label = f"Apex · {len(chosen)} classes"

    total = sum(len(c["methods"]) if c["methods"] else len(by_id[c["class_id"]]["methods"]) for c in chosen)
    # The org itself, not "the default", so changing the default mid-run
    # does not make the run follow the wrong org.
    org_ref = creds.get("db_id") or connections.ENV_ID
    selection = {"kind": "apex", "connection_id": org_ref, "run_local_tests": bool(run_local_tests),
                 "run_all": bool(run_all), "suite_ids": [s["id"] for s in suites] or None, "tests": chosen}
    run_id = db.start_run(label, selection, trigger, creds.get("environment"), creds, kind="apex",
                          schedule_id=schedule_id, started_by=started_by)
    try:
        svc = service_for(creds)
        job = svc.start(
            tests=[{"class_id": c["class_id"], "methods": c["methods"]} for c in chosen],
            run_local_tests=run_local_tests, run_all=run_all,
            suite_ids=[s["id"] for s in suites] or None,
        )
    except Exception as exc:
        db.fail_run(run_id, f"Could not start the Apex tests: {exc}")
        raise ApexError(str(exc)) from exc
    db.set_external_id(run_id, job, {
        "total": total, "done": 0, "counts": {"passed": 0, "failed": 0, "error": 0, "skipped": 0},
        "current": None, "results": [],
        "job": job, "classes": {c["class_name"]: "Queued" for c in chosen},
    })
    logger.info("Apex run %s follows job %s", run_id, job)
    return run_id


# ---------------------------------------------------------------- sync

def sync_any(run_id, force=False):
    """Advance a running Apex or deploy-check run; True if it was checked."""
    from backend import deploycheck

    with db._connect() as conn:
        row = conn.execute("SELECT kind FROM test_runs WHERE id = %s", (run_id,)).fetchone()
    if row and row["kind"] == "deploy":
        return deploycheck.sync(run_id, force)
    return sync(run_id, force)


def abort_any(run_id):
    from backend import deploycheck

    with db._connect() as conn:
        row = conn.execute("SELECT kind FROM test_runs WHERE id = %s", (run_id,)).fetchone()
    if row and row["kind"] == "deploy":
        return deploycheck.abort(run_id)
    return abort(run_id)


def sync(run_id, force=False):
    """Advance a running Apex run from Salesforce; True if it was checked."""
    row = db.claim_sync(run_id, 0 if force else 2)
    if not row:
        return False
    try:
        _sync(run_id, row)
    finally:
        db.release_sync(run_id)
    return True


def _sync(run_id, row):
    selection = row["selection"] or {}
    previous = row["progress"] or {}
    try:
        creds = _creds(selection.get("connection_id"))
        svc = service_for(creds)
        state = svc.status(row["external_id"])
    except Exception as exc:
        # Usually transient (network, token); the next poll tries again and
        # the stale-run limit ends a run that can no longer be followed.
        logger.exception("Could not check Apex run %s", run_id)
        db.update_progress(run_id, {**previous, "last_error": str(exc)[:300]})
        return

    results = state["results"]
    counts = {k: 0 for k in ("passed", "failed", "error", "skipped")}
    counts.update(Counter(r["outcome"] for r in results))
    progress = {
        **previous,
        "total": max(previous.get("total") or 0, len(results)),
        "done": len(results),
        "counts": counts,
        "current": ", ".join(c for c in state["running"] if c) or None,
        "results": [[r["nodeid"], r["outcome"], r["duration_s"]] for r in results],
        "classes": {q["class_name"]: q["status"] for q in state["queue"]},
        "last_error": None,
    }

    elapsed = (datetime.now(timezone.utc) - row["started_at"]).total_seconds()
    if not state["queue"] and elapsed > _QUEUE_GRACE_S:
        db.fail_run(run_id, "Salesforce did not queue any of the chosen Apex tests")
        return
    if not state["done"]:
        db.update_progress(run_id, progress)
        return

    _finish(run_id, row, svc, state, creds)


def _run_coverage(run_id, row, svc, state):
    """This run's own coverage, and warnings about how far it can be trusted."""
    notes = []
    class_ids = [q["class_id"] for q in state["queue"]]
    chosen = {c["class_id"]: c["methods"] for c in (row["selection"] or {}).get("tests") or [] if c.get("methods")}
    since = row["started_at"]
    settings = svc.settings()
    coverage = svc.coverage(class_ids, since=since, methods=chosen or None)
    if settings.get("aggregate_only") or (not coverage and state["results"]):
        notes.append({
            "level": "warning",
            "text": "This org keeps only combined code coverage (Setup > Apex Test Execution > "
                    "Options > Store Only Aggregated Code Coverage), so the coverage of this run on its "
                    "own is not available. Shown instead: the org's current coverage of every class.",
        })
        org = svc.coverage_by_class()
        coverage = sorted(
            [{"name": n, "type": c["type"], "covered": c["covered"], "uncovered": c["uncovered"],
              "percent": c["percent"], "uncovered_lines": [], "covered_by": []} for n, c in org.items()],
            key=lambda c: (c["percent"] if c["percent"] is not None else 101, c["name"]),
        )
    else:
        try:
            others = svc.other_jobs(row["external_id"], class_ids, since)
        except Exception:
            logger.exception("Could not check for other Apex runs during run %s", run_id)
            others = []
        if others:
            notes.append({
                "level": "warning",
                "text": f"{len(others)} other Apex test run(s) in Salesforce ran the same test classes "
                        "while this one did (for example from the Developer Console). Salesforce keeps one "
                        "coverage record per test method, so some coverage shown may come from those runs.",
            })
    if settings.get("parallel_disabled"):
        notes.append({"level": "info", "text": "This org runs Apex test classes one at a time "
                      "(Disable Parallel Apex Testing is on), so runs take longer."})
    return coverage, notes


def _finish(run_id, row, svc, state, creds):
    results = state["results"]
    coverage, summary, notes = [], None, []
    try:
        coverage, notes = _run_coverage(run_id, row, svc, state)
        summary = coverage_summary(coverage)
        summary["org_wide"] = svc.org_wide_coverage()
        summary["threshold"] = DEPLOY_THRESHOLD
    except Exception:
        logger.exception("Could not read coverage for Apex run %s", run_id)
        notes.append({"level": "warning", "text": "The coverage of this run could not be read from Salesforce."})
    if state["aborted"]:
        notes.append({"level": "info", "text": "Stopped from the portal. Salesforce cannot stop a test class "
                      "that has already started, so classes that were running finished first; classes "
                      "still waiting were not run."})

    counts = Counter(r["outcome"] for r in results)
    failing = counts["failed"] + counts["error"]
    if state["aborted"]:
        status = "aborted"
    elif not results:
        status = "no_tests"
    else:
        status = "failed" if failing else "passed"
    finished = datetime.now(timezone.utc)
    lines = [f"{q['class_name']}: {q['status']}" + (f" {q['detail']}" if q["detail"] else "") for q in state["queue"]]
    run = {
        "started_at": row["started_at"], "finished_at": finished,
        "duration_ms": int((finished - row["started_at"]).total_seconds() * 1000),
        "status": status, "return_code": 0 if status == "passed" else 1,
        "summary": {"total": len(results), "passed": counts["passed"], "failed": counts["failed"],
                    "skipped": counts["skipped"], "errors": counts["error"]},
        "output": f"Salesforce Apex job {row['external_id']}\n" + "\n".join(lines),
        "errors": "Stopped before every class finished" if status == "aborted" else None,
        "tests": results,
    }
    db.finish_run(run_id, run)
    db.save_coverage(run_id, coverage, summary)
    for note in notes:
        db.add_note(run_id, note)
    _forget_catalog(creds)
    logger.info("Apex run %s finished: %s", run_id, status)
    try:
        from backend import alerts
        alerts.run_finished(run_id)
    except Exception:
        logger.exception("Could not send the alert for run %s", run_id)


# --------------------------------------------------------------- abort

def abort(run_id):
    """Stop a running Apex run in Salesforce and keep what finished."""
    run = db.get_run(run_id)
    if not run:
        raise ApexError("Run not found")
    if run["kind"] != "apex":
        raise ApexError("Not an Apex run")
    if run["status"] != "running":
        return {"ok": True, "status": run["status"]}
    if run.get("external_id"):
        try:
            creds = _creds((run.get("selection") or {}).get("connection_id"))
            service_for(creds).abort(run["external_id"])
        except (ApexError, SalesforceApiError, requests.RequestException) as exc:
            logger.exception("Could not abort Apex job for run %s", run_id)
            raise ApexError(f"Salesforce did not stop the tests: {exc}") from exc
        deadline = time.monotonic() + _ABORT_WAIT_S
        while time.monotonic() < deadline:
            sync(run_id, force=True)
            if db.get_run(run_id)["status"] != "running":
                break
            time.sleep(1.5)
        if db.get_run(run_id)["status"] == "running":
            _save_as_aborted(run_id, creds)
    db.abort_run(run_id, "Stopped from the portal")
    return {"ok": True, "status": db.get_run(run_id)["status"]}


def _save_as_aborted(run_id, creds):
    """Salesforce has not reported the stop yet: keep what finished so far."""
    row = db.claim_sync(run_id, 0)
    if not row:
        return  # another request is saving it right now
    try:
        svc = service_for(creds)
        state = {**svc.status(row["external_id"]), "aborted": True}
        _finish(run_id, row, svc, state, creds)
    except Exception:
        logger.exception("Could not save the results of aborted run %s", run_id)
    finally:
        db.release_sync(run_id)
