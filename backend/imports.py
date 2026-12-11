"""Results from tests that run outside the portal (screen tests in CI).

A JUnit XML report (what pytest --junitxml, Playwright and most runners
write) becomes a finished run in the history, with alerts like any other.
"""

import xml.etree.ElementTree as ET
from datetime import timedelta

from backend import db
from framework.services.apex_test_service import utc_now

MAX_BYTES = 5 * 1024 * 1024
MAX_TESTS = 5000
KINDS = ("ui", "sn_ui")


class BadReport(ValueError):
    pass


def parse_junit(text):
    """-> list of test dicts in the portal's result shape."""
    if len(text.encode()) > MAX_BYTES:
        raise BadReport("The report is larger than 5 MB")
    # The standard XML parser expands entities; reports never need them.
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise BadReport("Reports with a DOCTYPE or entities are not accepted")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise BadReport(f"Not valid XML: {exc}") from None
    cases = root.iter("testcase")
    tests = []
    for case in cases:
        if len(tests) >= MAX_TESTS:
            raise BadReport(f"More than {MAX_TESTS} tests in one report")
        classname = (case.get("classname") or "").strip()
        name = (case.get("name") or "").strip() or "unnamed"
        outcome, message, details = "passed", None, None
        for tag, result in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
            node = case.find(tag)
            if node is not None:
                outcome = result
                message = (node.get("message") or "").strip() or None
                details = (node.text or "").strip() or None
                break
        parts = classname.split(".")
        module = parts[-2] if len(parts) >= 2 else (parts[0] or "ui")
        file = "/".join(parts) + ".py" if classname else None
        try:
            duration = round(float(case.get("time") or 0), 3)
        except ValueError:
            duration = None
        tests.append({
            "nodeid": f"{file or classname or 'ui'}::{name}",
            "module": module, "name": name, "outcome": outcome, "duration_s": duration,
            "message": (message or "")[:2000] or None, "details": (details or "")[:20000] or None,
            "file": file, "markers": [],
        })
    if not tests:
        raise BadReport("The report has no test cases")
    return tests


def summarise(tests):
    counts = {"passed": 0, "failed": 0, "skipped": 0, "error": 0}
    for t in tests:
        counts[t["outcome"]] += 1
    if counts["failed"] or counts["error"]:
        status = "failed"
    elif counts["passed"]:
        status = "passed"
    else:
        status = "no_tests"
    return status, counts


def import_run(xml_text, kind="ui", label=None, connection=None, trigger="API", started_by=None, ci_url=None):
    if kind not in KINDS:
        raise BadReport(f"Unknown kind {kind!r}")
    tests = parse_junit(xml_text)
    status, counts = summarise(tests)
    duration_s = sum(t["duration_s"] or 0 for t in tests)
    finished = utc_now()
    run = {
        "started_at": finished - timedelta(seconds=duration_s), "finished_at": finished,
        "duration_ms": int(duration_s * 1000), "status": status, "return_code": 0 if status == "passed" else 1,
        "summary": {"total": len(tests), "passed": counts["passed"], "failed": counts["failed"],
                    "skipped": counts["skipped"], "errors": counts["error"]},
        "output": f"Imported from {ci_url}" if ci_url else "Imported report", "errors": None, "tests": tests,
    }
    selection = {"imported": True, "ci_url": ci_url}
    run_id = db.insert_finished_run(label or "Screen tests", selection, trigger, connection, kind, started_by, run)
    try:
        from backend import alerts
        alerts.run_finished(run_id)
    except Exception:
        pass
    return run_id
