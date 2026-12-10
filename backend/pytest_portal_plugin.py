"""Pytest plugin used by the portal (loaded with -p backend.pytest_portal_plugin).

- PORTAL_COLLECT_OUT=<path>  write the collected test catalog as JSON
- PORTAL_RESULTS_OUT=<path>  write per-test results as JSON at session end
- PORTAL_PROGRESS_OUT=<path> append one JSON line per event while running
                             (collected / start / done), for live progress
"""

import json
import os
import re


_COLLECT_OUT = os.getenv("PORTAL_COLLECT_OUT")
_RESULTS_OUT = os.getenv("PORTAL_RESULTS_OUT")
_PROGRESS_OUT = os.getenv("PORTAL_PROGRESS_OUT")

_IGNORED_MARKS = {
    "parametrize", "usefixtures", "filterwarnings",
    "skip", "skipif", "xfail",
}

_MAX_DETAILS = 8000

_items = {}
_results = {}


def module_of(nodeid):
    """tests/api/lead/test_x.py::t -> 'lead'; tests/integration/... -> 'integration'."""
    path = nodeid.split("::", 1)[0]
    dirs = path.split("/")[:-1]
    if dirs and dirs[0] == "tests":
        dirs = dirs[1:]
    if dirs and dirs[0] == "api":
        dirs = dirs[1:]
    return dirs[0] if dirs else "general"


def _item_info(item):
    fn = getattr(item, "function", None)
    doc = ""
    if fn is not None and fn.__doc__:
        lines = [line.strip() for line in fn.__doc__.strip().splitlines()]
        doc = lines[0] if lines else ""

    markers = sorted(
        {m.name for m in item.iter_markers()} - _IGNORED_MARKS
    )

    cls = getattr(item, "cls", None)
    line = item.location[1]

    return {
        "nodeid": item.nodeid,
        "module": module_of(item.nodeid),
        "file": item.nodeid.split("::", 1)[0],
        "name": item.name,
        "class_name": cls.__name__ if cls else None,
        "markers": markers,
        "doc": doc,
        "line": line + 1 if line is not None else None,
    }


_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _plain(text):
    """Remove terminal colour codes (pytest colours assertion diffs)."""
    return _ANSI.sub("", text) if text else text


def _message(report):
    return _plain(_raw_message(report))


def _raw_message(report):
    longrepr = report.longrepr
    if longrepr is None:
        return None
    if isinstance(longrepr, tuple):
        return str(longrepr[2])
    crash = getattr(longrepr, "reprcrash", None)
    if crash is not None and crash.message:
        return crash.message
    text = str(longrepr).strip()
    return text.splitlines()[-1] if text else None


def _details(report):
    return _plain(_raw_details(report))


def _raw_details(report):
    parts = []
    text = getattr(report, "longreprtext", "") or ""
    if text.strip():
        parts.append(text.strip())
    for name, content in getattr(report, "sections", []):
        if content.strip():
            parts.append(f"----- {name} -----\n{content.strip()}")
    out = "\n\n".join(parts)
    return out[:_MAX_DETAILS] if out else None


def _progress(event):
    if not _PROGRESS_OUT:
        return
    try:
        with open(_PROGRESS_OUT, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(event) + "\n")
    except OSError:
        pass


def pytest_collection_finish(session):
    for item in session.items:
        _items[item.nodeid] = _item_info(item)
    _progress({"e": "collected", "total": len(session.items)})

    if _COLLECT_OUT:
        with open(_COLLECT_OUT, "w", encoding="utf-8") as fh:
            json.dump(list(_items.values()), fh)


def pytest_collectreport(report):
    if report.failed:
        _results[report.nodeid or "collection"] = {
            "outcome": "error",
            "duration_s": 0.0,
            "message": f"Collection error: {_message(report) or 'see details'}",
            "details": _details(report),
        }


def pytest_runtest_logreport(report):
    r = _results.setdefault(report.nodeid, {
        "outcome": None,
        "duration_s": 0.0,
        "message": None,
        "details": None,
    })
    r["duration_s"] += report.duration or 0.0

    if report.when == "setup":
        if report.failed:
            r["outcome"] = "error"
            r["message"] = f"Setup failed: {_message(report)}"
            r["details"] = _details(report)
        elif report.skipped:
            r["outcome"] = "skipped"
            r["message"] = _message(report)

    elif report.when == "call":
        if hasattr(report, "wasxfail"):
            r["outcome"] = "skipped" if report.skipped else "passed"
            r["message"] = f"xfail: {report.wasxfail}" if report.wasxfail else "xfail"
        elif report.passed:
            r["outcome"] = "passed"
            # What the test printed (e.g. an end-to-end flow's step log).
            printed = (getattr(report, "capstdout", "") or "").strip()
            if printed:
                r["details"] = ("----- Test output -----\n" + printed)[:_MAX_DETAILS]
        elif report.failed:
            r["outcome"] = "failed"
            r["message"] = _message(report)
            r["details"] = _details(report)
        elif report.skipped:
            r["outcome"] = "skipped"
            r["message"] = _message(report)

    elif report.when == "teardown" and report.failed:
        if r["outcome"] in (None, "passed"):
            r["outcome"] = "error"
            r["message"] = f"Teardown failed: {_message(report)}"
            r["details"] = _details(report)


def pytest_runtest_logstart(nodeid, location):
    _progress({"e": "start", "id": nodeid})


def pytest_runtest_logfinish(nodeid, location):
    r = _results.get(nodeid) or {}
    _progress({
        "e": "done", "id": nodeid,
        "o": r.get("outcome") or "error",
        "d": round(r.get("duration_s") or 0.0, 3),
    })


def pytest_sessionfinish(session, exitstatus):
    if not _RESULTS_OUT:
        return

    out = []
    for nodeid, r in _results.items():
        info = _items.get(nodeid) or {
            "nodeid": nodeid,
            "module": module_of(nodeid),
            "file": nodeid.split("::", 1)[0],
            "name": nodeid.split("::")[-1],
            "class_name": None,
            "markers": [],
            "doc": "",
            "line": None,
        }
        out.append({
            **info,
            "outcome": r["outcome"] or "error",
            "duration_s": round(r["duration_s"], 4),
            "message": (r["message"] or None) and str(r["message"])[:2000],
            "details": r["details"],
        })

    with open(_RESULTS_OUT, "w", encoding="utf-8") as fh:
        json.dump(out, fh)
