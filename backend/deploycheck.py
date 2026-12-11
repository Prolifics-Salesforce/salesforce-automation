"""Deploy check: would this org's Apex deploy to production right now?

The org's own Apex classes and triggers (their current source) are sent
back to it as a check-only deployment with its tests (RunLocalTests by
default). Salesforce compiles everything, runs the tests and applies the
production rules (every test passes, 75% coverage overall and some
coverage for each trigger), then rolls the deployment back: a check-only
deployment never changes the org. It does appear in Setup > Deployment
Status, like any validation.

This is what a release pipeline checks before deploying, run on demand or
on a schedule from the portal. It follows the same lifecycle as Apex runs:
started in one request, followed by the background tick and live views.
"""


import io
import json
import time
import zipfile
from datetime import datetime, timezone
from xml.sax.saxutils import escape

import requests

from backend import connections, db
from backend.apex import _creds, service_for
from framework.services.apex_test_service import DEPLOY_THRESHOLD, ApexError, coverage_summary, nodeid
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

TEST_LEVELS = ("RunLocalTests", "RunAllTestsInOrg", "NoTestRun")
FINAL = ("Succeeded", "SucceededPartial", "Failed", "Canceled")


# ------------------------------------------------------------- package

def build_package(classes, triggers, api_version, extra_classes=None):
    """A deployable zip of Apex classes and triggers.

    classes / triggers: [{"Name", "Body", "ApiVersion"}]; extra_classes are
    added the same way (used by the live tests for a temporary class).
    """
    version = api_version.lstrip("v")
    buf = io.BytesIO()
    all_classes = list(classes) + list(extra_classes or [])
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for c in all_classes:
            z.writestr(f"src/classes/{c['Name']}.cls", c["Body"])
            z.writestr(f"src/classes/{c['Name']}.cls-meta.xml", _meta("ApexClass", c.get("ApiVersion") or version))
        for t in triggers:
            z.writestr(f"src/triggers/{t['Name']}.trigger", t["Body"])
            z.writestr(f"src/triggers/{t['Name']}.trigger-meta.xml", _meta("ApexTrigger", t.get("ApiVersion") or version))
        members = "".join(f"<members>{escape(c['Name'])}</members>" for c in all_classes)
        tmembers = "".join(f"<members>{escape(t['Name'])}</members>" for t in triggers)
        types = ""
        if all_classes:
            types += f"<types>{members}<name>ApexClass</name></types>"
        if triggers:
            types += f"<types>{tmembers}<name>ApexTrigger</name></types>"
        z.writestr("src/package.xml",
                   '<?xml version="1.0" encoding="UTF-8"?>'
                   f'<Package xmlns="http://soap.sforce.com/2006/04/metadata">{types}<version>{version}</version></Package>')
    return buf.getvalue()


def _meta(kind, version):
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            f'<{kind} xmlns="http://soap.sforce.com/2006/04/metadata">'
            f"<apiVersion>{float(version):.1f}</apiVersion><status>Active</status></{kind}>")


def org_source(sf):
    classes = sf.query("SELECT Name, Body, ApiVersion FROM ApexClass WHERE NamespacePrefix = null")
    triggers = sf.query("SELECT Name, Body, ApiVersion FROM ApexTrigger WHERE NamespacePrefix = null")
    return classes, triggers


def submit(sf, package, test_level="RunLocalTests", run_tests=None):
    """Start a check-only deployment; returns its id ("0Af...")."""
    options = {"checkOnly": True, "singlePackage": False, "rollbackOnError": True,
               "testLevel": "RunSpecifiedTests" if run_tests else test_level}
    if run_tests:
        options["runTests"] = list(run_tests)
    boundary = "----sftesthub" + str(int(time.time() * 1000))
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"json\"\r\nContent-Type: application/json\r\n\r\n"
        + json.dumps({"deployOptions": options})
        + f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"deploy.zip\"\r\n"
        "Content-Type: application/zip\r\n\r\n"
    ).encode() + package + f"\r\n--{boundary}--\r\n".encode()
    response = sf.session.post(
        f"{sf.base_url}{sf.api}/metadata/deployRequest",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        timeout=120,
    )
    if response.status_code not in (200, 201):
        raise ApexError(f"Salesforce refused the deploy check: {_error_text(response)}")
    return response.json()["id"]


def status(sf, deploy_id):
    response = sf.session.get(f"{sf.base_url}{sf.api}/metadata/deployRequest/{deploy_id}",
                              params={"includeDetails": "true"}, timeout=60)
    if response.status_code != 200:
        raise ApexError(f"Could not read the deploy check: {_error_text(response)}")
    return response.json()["deployResult"]


def cancel(sf, deploy_id):
    response = sf.session.patch(f"{sf.base_url}{sf.api}/metadata/deployRequest/{deploy_id}",
                                data=json.dumps({"deployResult": {"status": "Canceling"}}), timeout=60)
    if response.status_code not in (200, 202):
        raise ApexError(f"Salesforce did not cancel the deploy check: {_error_text(response)}")


def _error_text(response):
    try:
        data = response.json()
        if isinstance(data, list):
            return "; ".join(e.get("message", "") for e in data)
        return data.get("message") or str(data)[:300]
    except ValueError:
        return response.text[:300]


def _as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def interpret(result):
    """deployResult -> (tests, coverage, problems, progress)."""
    details = result.get("details") or {}
    run = details.get("runTestResult") or {}
    tests = []
    for s in _as_list(run.get("successes")):
        tests.append({"nodeid": nodeid(s.get("name"), s.get("methodName")), "module": "apex", "file": s.get("name"),
                      "name": s.get("methodName"), "outcome": "passed",
                      "duration_s": round(float(s.get("time") or 0) / 1000, 3), "message": None, "details": None,
                      "markers": ["apex", "deploy"]})
    for f in _as_list(run.get("failures")):
        message = (f.get("message") or "").strip() or None
        trace = (f.get("stackTrace") or "").strip()
        tests.append({"nodeid": nodeid(f.get("name"), f.get("methodName") or "(class)"), "module": "apex",
                      "file": f.get("name"), "name": f.get("methodName") or "(class)", "outcome": "failed",
                      "duration_s": round(float(f.get("time") or 0) / 1000, 3), "message": message,
                      "details": "\n".join(p for p in (message, trace and f"Stack trace:\n{trace}") if p) or None,
                      "markers": ["apex", "deploy"]})
    problems = []
    for c in _as_list(details.get("componentFailures")):
        text = f"{c.get('componentType')} {c.get('fullName')}: {c.get('problem')}"
        if c.get("lineNumber"):
            text += f" (line {c.get('lineNumber')})"
        problems.append(text)
        tests.append({"nodeid": f"deploy/compile::{c.get('fullName')}", "module": "apex", "file": "compile",
                      "name": f"{c.get('fullName')} compiles", "outcome": "error", "duration_s": None,
                      "message": c.get("problem"), "details": text, "markers": ["deploy"]})
    for w in _as_list(run.get("codeCoverageWarnings")):
        text = (w.get("name") + ": " if w.get("name") else "") + (w.get("message") or "")
        problems.append(text)
        tests.append({"nodeid": f"deploy/coverage::{w.get('name') or 'org'}", "module": "apex", "file": "coverage",
                      "name": f"Coverage: {w.get('name') or 'whole org'}", "outcome": "failed", "duration_s": None,
                      "message": w.get("message"), "details": text, "markers": ["deploy"]})
    coverage = []
    for c in _as_list(run.get("codeCoverage")):
        total = int(c.get("numLocations") or 0)
        missed = int(c.get("numLocationsNotCovered") or 0)
        coverage.append({
            "name": c.get("name"), "type": "trigger" if (c.get("type") or "").lower() == "trigger" else "class",
            "covered": total - missed, "uncovered": missed,
            "percent": round(100 * (total - missed) / total, 1) if total else None,
            "uncovered_lines": sorted(int(x.get("line")) for x in _as_list(c.get("locationsNotCovered")) if x.get("line")),
            "covered_by": [],
        })
    coverage.sort(key=lambda c: (c["percent"] if c["percent"] is not None else 101, c["name"]))
    progress = {
        "total": int(result.get("numberTestsTotal") or 0),
        "done": int(result.get("numberTestsCompleted") or 0) + int(result.get("numberTestErrors") or 0),
        "counts": {"passed": int(result.get("numberTestsCompleted") or 0),
                   "failed": int(result.get("numberTestErrors") or 0), "error": 0, "skipped": 0},
        "current": result.get("stateDetail"),
        "results": [],
        "components": [int(result.get("numberComponentsDeployed") or 0), int(result.get("numberComponentsTotal") or 0)],
        "deploy_status": result.get("status"),
    }
    return tests, coverage, problems, progress


# --------------------------------------------------------- run lifecycle

def start(connection_id=None, trigger="Portal", started_by=None, schedule_id=None, test_level="RunLocalTests"):
    if test_level not in TEST_LEVELS:
        raise ApexError(f"Test level must be one of {', '.join(TEST_LEVELS)}")
    creds = _creds(connection_id)
    svc = service_for(creds)
    sf = svc.sf
    classes, triggers = org_source(sf)
    if not classes and not triggers:
        raise ApexError(f"{creds['name']} has no Apex of its own to check")
    package = build_package(classes, triggers, sf.api_version)
    label = f"Deploy check · {len(classes)} classes, {len(triggers)} triggers"
    org_ref = creds.get("db_id") or connections.ENV_ID
    selection = {"kind": "deploy", "connection_id": org_ref, "test_level": test_level}
    run_id = db.start_run(label, selection, trigger, creds.get("environment"), creds, kind="deploy",
                          schedule_id=schedule_id, started_by=started_by)
    try:
        deploy_id = submit(sf, package, test_level)
    except Exception as exc:
        db.fail_run(run_id, f"Could not start the deploy check: {exc}")
        raise ApexError(str(exc)) from exc
    db.set_external_id(run_id, deploy_id, {"total": None, "done": 0, "results": [],
                                           "counts": {"passed": 0, "failed": 0, "error": 0, "skipped": 0},
                                           "current": "Queued in Salesforce", "deploy_status": "Pending"})
    db.add_note(run_id, {"level": "info", "text": (
        "Check-only deployment: Salesforce compiles the org's Apex and runs its tests as it would for a "
        "production deployment, then rolls everything back. Nothing in the org changes. It is listed in "
        "Setup > Deployment Status.")})
    return run_id


def sync(run_id, force=False):
    row = db.claim_sync(run_id, 0 if force else 2)
    if not row:
        return False
    try:
        _sync(run_id, row)
    finally:
        db.release_sync(run_id)
    return True


def _sync(run_id, row):
    previous = row["progress"] or {}
    try:
        creds = _creds((row["selection"] or {}).get("connection_id"))
        sf = service_for(creds).sf
        result = status(sf, row["external_id"])
    except Exception as exc:
        logger.exception("Could not check deploy run %s", run_id)
        db.update_progress(run_id, {**previous, "last_error": str(exc)[:300]})
        return
    tests, coverage, problems, progress = interpret(result)
    if result.get("status") not in FINAL:
        db.update_progress(run_id, {**previous, **progress, "last_error": None})
        return
    _finish(run_id, row, result, tests, coverage, problems)


def _finish(run_id, row, result, tests, coverage, problems):
    state = result.get("status")
    status = {"Succeeded": "passed", "Canceled": "aborted"}.get(state, "failed")
    if state == "Failed" and not tests and result.get("errorMessage"):
        status = "error"
    finished = datetime.now(timezone.utc)
    summary = {"total": len(tests), "passed": sum(t["outcome"] == "passed" for t in tests),
               "failed": sum(t["outcome"] == "failed" for t in tests),
               "skipped": 0, "errors": sum(t["outcome"] == "error" for t in tests)}
    verdict = ("Would deploy: every test passed and coverage meets the production rules."
               if status == "passed" else "Would NOT deploy." if status == "failed" else state)
    lines = [f"Salesforce deploy check {row['external_id']}: {state}", verdict] + problems
    if result.get("errorMessage"):
        lines.append(result["errorMessage"])
    db.finish_run(run_id, {
        "started_at": row["started_at"], "finished_at": finished,
        "duration_ms": int((finished - row["started_at"]).total_seconds() * 1000),
        "status": status, "return_code": 0 if status == "passed" else 1, "summary": summary,
        "output": "\n".join(lines), "errors": "\n".join(problems) or result.get("errorMessage"), "tests": tests,
    })
    cov_summary = coverage_summary(coverage) if coverage else None
    if cov_summary:
        cov_summary["threshold"] = DEPLOY_THRESHOLD
    db.save_coverage(run_id, coverage, cov_summary)
    try:
        from backend import alerts
        alerts.run_finished(run_id)
    except Exception:
        logger.exception("Could not send the alert for run %s", run_id)


def abort(run_id):
    run = db.get_run(run_id)
    if not run:
        raise ApexError("Run not found")
    if run["status"] != "running":
        return {"ok": True, "status": run["status"]}
    if run.get("external_id"):
        creds = _creds((run.get("selection") or {}).get("connection_id"))
        try:
            cancel(service_for(creds).sf, run["external_id"])
        except ApexError:
            raise
        except Exception as exc:
            raise ApexError(f"Salesforce did not cancel the deploy check: {exc}") from exc
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            sync(run_id, force=True)
            if db.get_run(run_id)["status"] != "running":
                break
            time.sleep(2)
    db.abort_run(run_id, "Cancelled from the portal")
    return {"ok": True, "status": db.get_run(run_id)["status"]}


