#!/usr/bin/env python3
"""Start a TestHub run from CI, wait for it, and fail the build when tests fail.

Needs only the Python standard library.

    export TESTHUB_URL=https://salesforce-automation-omega.vercel.app
    export TESTHUB_TOKEN=sfth_...            # Automation > CI & API tokens
    python scripts/ci_run.py                  # every API test
    python scripts/ci_run.py --modules lead case --marker smoke
    python scripts/ci_run.py --apex           # the org's local Apex tests
    python scripts/ci_run.py --deploy-check   # would the org's Apex deploy?
    python scripts/ci_run.py --org 3          # a saved org (id from Settings)
    python scripts/ci_run.py --import-junit ui.xml --label "Screen tests"
                                              # send results of tests run here
    python scripts/ci_run.py --platform servicenow --modules incident
                                              # ServiceNow tests (default instance)
    python scripts/ci_run.py --platform servicenow --instance 2 --import-junit sn-ui.xml
                                              # ServiceNow screen test results

Exit codes: 0 passed, 1 tests failed, 2 the run could not run or timed out,
3 bad usage or the portal refused the request.
Writes a JUnit XML file (--junit, default testhub-results.xml) for CI test
reports.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

FINAL_OK = {"passed"}
FINAL_FAILED = {"failed"}


def call(base, token, method, path, body=None, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        f"{base}/api{path}", data=data, method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "testhub-ci/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            payload = response.read()
            return payload if raw else json.loads(payload)
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read()).get("detail")
        except ValueError:
            detail = exc.reason
        raise SystemExit(_fail(3, f"{method} {path}: {exc.code} {detail}"))


def _fail(code, message):
    print(f"::error::{message}" if os.getenv("GITHUB_ACTIONS") else f"ERROR: {message}", file=sys.stderr)
    return code


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = p.add_mutually_exclusive_group()
    what.add_argument("--apex", action="store_true", help="run the org's local Apex tests")
    what.add_argument("--deploy-check", action="store_true", help="check-only deployment of the org's Apex")
    what.add_argument("--import-junit", metavar="FILE", help="store a JUnit report of tests run here (screen tests)")
    p.add_argument("--label", help="name for an imported run")
    p.add_argument("--modules", nargs="*", default=[], help="API test modules (default: all)")
    p.add_argument("--marker", help="only API tests with this pytest marker")
    p.add_argument("--org", "--instance", dest="org",
                   help="saved org id, or ServiceNow instance id (default: the portal's default)")
    p.add_argument("--platform", choices=("salesforce", "servicenow"), default="salesforce",
                   help="which suite to run or import (default salesforce)")
    p.add_argument("--timeout", type=int, default=3600, help="seconds to wait (default 3600)")
    p.add_argument("--junit", default="testhub-results.xml", help="where to write JUnit XML ('' to skip)")
    p.add_argument("--url", default=os.getenv("TESTHUB_URL"), help="portal address (or TESTHUB_URL)")
    args = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    token = os.getenv("TESTHUB_TOKEN")
    if not args.url or not token:
        return _fail(3, "Set TESTHUB_URL and TESTHUB_TOKEN")
    base = args.url.rstrip("/")

    if args.import_junit:
        with open(args.import_junit, encoding="utf-8") as f:
            report = f.read()
        ci_url = None
        if os.getenv("GITHUB_RUN_ID"):
            ci_url = f"{os.getenv('GITHUB_SERVER_URL')}/{os.getenv('GITHUB_REPOSITORY')}/actions/runs/{os.getenv('GITHUB_RUN_ID')}"
        kind = "sn_ui" if args.platform == "servicenow" else "ui"
        run = call(base, token, "POST", "/runs/import", {"junit_xml": report, "kind": kind, "label": args.label,
                                                         "connection_id": args.org or None, "ci_url": ci_url})
        print(f"Stored as run #{run['id']} ({run['status']}): {base}/runs/{run['id']}")
        return 0  # the CI job already reported pass/fail from the tests themselves

    if args.platform == "servicenow" and (args.apex or args.deploy_check):
        return _fail(3, "--apex and --deploy-check are for Salesforce only")
    if args.apex:
        run = call(base, token, "POST", "/apex/runs", {"run_local_tests": True, "connection_id": args.org})
    elif args.deploy_check:
        run = call(base, token, "POST", "/apex/deploy-check", {"connection_id": args.org})
    else:
        body = {"modules": args.modules, "connection_id": args.org or None, "platform": args.platform}
        if args.marker:
            body["marker"] = args.marker
        run = call(base, token, "POST", "/runs", body)

    run_id = run.get("id")
    print(f"Run #{run_id} started: {run.get('scope_label')}  {base}/runs/{run_id}")
    deadline = time.monotonic() + args.timeout
    last = None
    while run.get("status") == "running":
        if time.monotonic() > deadline:
            return _fail(2, f"Run #{run_id} did not finish within {args.timeout} s (it keeps running in the portal)")
        time.sleep(10)
        run = call(base, token, "GET", f"/runs/{run_id}")
        p_ = run.get("progress") or {}
        if run.get("status") != "running" or not p_.get("total"):
            continue
        line = f"  {p_.get('done', 0)}/{p_['total']} done"
        if line != last:
            print(line, flush=True)
            last = line

    status = run.get("status")
    failed = (run.get("failed") or 0) + (run.get("errors_count") or 0)
    print(f"Run #{run_id} {status}: {run.get('passed', 0)} passed, {failed} failed, {run.get('skipped', 0)} skipped")
    for t in run.get("tests") or []:
        if t.get("outcome") in ("failed", "error"):
            print(f"  FAILED {t.get('nodeid')}: {(t.get('message') or '').splitlines()[0][:200] if t.get('message') else ''}")
    if args.junit and run_id:
        with open(args.junit, "wb") as f:
            f.write(call(base, token, "GET", f"/runs/{run_id}/junit.xml", raw=True))
        print(f"JUnit report: {args.junit}")
    if status in FINAL_OK or (status == "no_tests"):
        return 0
    if status in FINAL_FAILED:
        return 1
    return _fail(2, f"Run #{run_id} ended with status {status}: {(run.get('errors') or '').strip()[:300]}")


if __name__ == "__main__":
    sys.exit(main())
