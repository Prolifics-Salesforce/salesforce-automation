"""Run an org's Apex tests and read their results and code coverage.

Salesforce runs Apex tests itself, asynchronously, through the Tooling API:

  start()     queues test classes (or methods, or all local tests) and
              returns the job id (AsyncApexJob, "707...")
  status()    the job's per-class queue items and the per-method results so
              far; `done` once every class has finished, failed or been aborted
  coverage()  lines covered by the run's test classes, per class / trigger
  abort()     stops classes that have not finished

The portal calls these across many short requests (a run can outlast any
single serverless call); the live tests in tests/api/apex call the same
methods, so they check exactly what the portal uses.
"""

import re
import time

from framework.clients.salesforce_client import SalesforceApiError
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

# ApexTestQueueItem.Status
OPEN_STATUSES = ("Holding", "Queued", "Preparing", "Processing")
FINAL_STATUSES = ("Completed", "Failed", "Aborted")

# ApexTestResult.Outcome -> the portal's outcomes
OUTCOMES = {"Pass": "passed", "Fail": "failed", "CompileFail": "error", "Skip": "skipped"}

NODE_PREFIX = "apex/"

# Salesforce requires 75% coverage to deploy Apex to production.
DEPLOY_THRESHOLD = 75


class ApexError(AssertionError):
    """A Salesforce refusal worth showing as is (bad class, no permission...)."""


_ID_RE = re.compile(r"^[a-zA-Z0-9]{15}(?:[a-zA-Z0-9]{3})?$")


def sf_id(value, prefix):
    """A Salesforce Id of the given key prefix ("01p" class, "707" job), or ApexError.
    Ids are put into SOQL, so anything else is refused."""
    value = str(value or "")
    if not _ID_RE.match(value) or not value.startswith(prefix):
        raise ApexError(f"Not a valid Salesforce id: {value[:40]!r}")
    return value


def nodeid(class_name, method):
    return f"{NODE_PREFIX}{class_name}::{method}"


def is_apex_nodeid(node):
    return str(node).startswith(NODE_PREFIX)


def merge_coverage(rows):
    """Per-test-method coverage rows (ApexCodeCoverage) -> one entry per class
    or trigger: covered / uncovered counts and the uncovered line numbers.

    A line counts as covered if any test method covered it.
    """
    merged = {}
    for row in rows:
        target = row.get("ApexClassOrTrigger") or {}
        name = target.get("Name") or row.get("ApexClassOrTriggerId")
        entry = merged.setdefault(name, {
            "name": name,
            "type": "trigger" if str(row.get("ApexClassOrTriggerId", "")).startswith("01q") else "class",
            "covered": set(), "lines": set(), "counted": [0, 0],
        })
        lines = row.get("Coverage") or {}
        covered = set(lines.get("coveredLines") or [])
        uncovered = set(lines.get("uncoveredLines") or [])
        entry["covered"] |= covered
        entry["lines"] |= covered | uncovered
        entry["counted"][0] = max(entry["counted"][0], row.get("NumLinesCovered") or 0)
        entry["counted"][1] = max(entry["counted"][1], (row.get("NumLinesCovered") or 0) + (row.get("NumLinesUncovered") or 0))

    out = []
    for entry in merged.values():
        if entry["lines"]:
            covered, total = len(entry["covered"]), len(entry["lines"])
            uncovered_lines = sorted(entry["lines"] - entry["covered"])
        else:  # line detail not stored by the org: use the counts
            covered, total = entry["counted"]
            uncovered_lines = []
        out.append({
            "name": entry["name"], "type": entry["type"],
            "covered": covered, "uncovered": total - covered,
            "percent": round(100 * covered / total, 1) if total else None,
            "uncovered_lines": uncovered_lines,
        })
    return sorted(out, key=lambda c: (c["percent"] if c["percent"] is not None else 101, c["name"]))


def coverage_summary(classes):
    covered = sum(c["covered"] for c in classes)
    total = covered + sum(c["uncovered"] for c in classes)
    return {
        "covered": covered, "total": total,
        "percent": round(100 * covered / total, 1) if total else None,
        "below_threshold": sum(1 for c in classes if c["percent"] is not None and c["percent"] < DEPLOY_THRESHOLD),
    }


def result_row(record):
    """ApexTestResult -> the portal's per-test result."""
    cls = (record.get("ApexClass") or {}).get("Name") or "Unknown"
    method = record.get("MethodName") or "(class)"
    message = (record.get("Message") or "").strip() or None
    trace = (record.get("StackTrace") or "").strip()
    details = "\n".join(part for part in (message, trace and f"Stack trace:\n{trace}") if part) or None
    return {
        "nodeid": nodeid(cls, method),
        "module": "apex",
        "file": cls,
        "name": method,
        "outcome": OUTCOMES.get(record.get("Outcome"), "error"),
        "duration_s": round((record.get("RunTime") or 0) / 1000, 3),
        "message": message,
        "details": details,
        "markers": ["apex"],
    }


class ApexTestService:

    def __init__(self, sf_client):
        self.sf = sf_client

    @property
    def tooling(self):
        return f"{self.sf.api}/tooling"

    # ------------------------------------------------------------- reading

    def tooling_query(self, soql):
        response = self.sf.get(f"{self.tooling}/query", {"q": soql})
        if response.status_code != 200:
            raise SalesforceApiError(response, "Tooling query")
        data = response.json()
        records = data["records"]
        while not data.get("done", True) and data.get("nextRecordsUrl"):
            response = self.sf.get(data["nextRecordsUrl"])
            if response.status_code != 200:
                raise SalesforceApiError(response, "Tooling query (next page)")
            data = response.json()
            records.extend(data["records"])
        return records

    def org(self):
        """Name, edition and whether this is a production org."""
        row = self.sf.query("SELECT Name, OrganizationType, IsSandbox FROM Organization")[0]
        return {
            "name": row["Name"], "type": row["OrganizationType"], "is_sandbox": row["IsSandbox"],
            "is_production": not row["IsSandbox"] and row["OrganizationType"] != "Developer Edition",
        }

    def can_run_tests(self):
        """Whether the signed-in user has Author Apex (needed to run Apex tests)."""
        try:
            row = self.sf.query("SELECT PermissionsAuthorApex FROM UserPermissionAccess")[0]
            return bool(row.get("PermissionsAuthorApex"))
        except Exception:
            logger.exception("Could not read the user's Apex permission")
            return None

    def classes(self):
        """The org's own Apex classes (not managed packages), split into
        test classes with their test methods, and code classes."""
        rows = self.tooling_query(
            "SELECT Id, Name, Status, SymbolTable FROM ApexClass WHERE NamespacePrefix = null ORDER BY Name"
        )
        tests, code = [], []
        for row in rows:
            table = row.get("SymbolTable") or {}
            class_annotations = {a["name"].lower() for a in (table.get("tableDeclaration") or {}).get("annotations", [])}
            methods, setup = [], []
            for m in table.get("methods", []):
                annotations = {a["name"].lower() for a in m.get("annotations", [])}
                modifiers = {x.lower() for x in m.get("modifiers", [])}
                if "testsetup" in annotations:
                    setup.append(m["name"])
                elif "istest" in annotations or "testmethod" in modifiers:
                    methods.append(m["name"])
            entry = {"id": row["Id"], "name": row["Name"], "valid": bool(table)}
            if "istest" in class_annotations or methods:
                tests.append({**entry, "methods": methods, "setup_methods": setup})
            else:
                code.append(entry)
        return {"test_classes": tests, "code_classes": code}

    def triggers(self):
        return [r["Name"] for r in self.tooling_query(
            "SELECT Name FROM ApexTrigger WHERE NamespacePrefix = null ORDER BY Name")]

    def org_wide_coverage(self):
        rows = self.tooling_query("SELECT PercentCovered FROM ApexOrgWideCoverage")
        return rows[0]["PercentCovered"] if rows else None

    def coverage_by_class(self):
        """The org's current coverage per class / trigger (from its latest test runs)."""
        rows = self.tooling_query(
            "SELECT ApexClassOrTriggerId, ApexClassOrTrigger.Name, NumLinesCovered, NumLinesUncovered "
            "FROM ApexCodeCoverageAggregate"
        )
        out = {}
        for r in rows:
            name = (r.get("ApexClassOrTrigger") or {}).get("Name")
            covered, uncovered = r.get("NumLinesCovered") or 0, r.get("NumLinesUncovered") or 0
            out[name] = {
                "covered": covered, "uncovered": uncovered,
                "percent": round(100 * covered / (covered + uncovered), 1) if covered + uncovered else None,
                "type": "trigger" if str(r.get("ApexClassOrTriggerId", "")).startswith("01q") else "class",
            }
        return out

    # ------------------------------------------------------------- running

    def start(self, tests=None, run_local_tests=False):
        """Queue Apex tests; returns the job id.

        tests: [{"class_id": "01p...", "methods": ["m1", ...] or None}, ...]
        run_local_tests: all test classes in the org except managed packages.
        """
        if run_local_tests:
            payload = {"testLevel": "RunLocalTests"}
        else:
            if not tests:
                raise ApexError("Choose at least one Apex test class")
            payload = {"tests": [
                {"classId": sf_id(t["class_id"], "01p"), **({"testMethods": list(t["methods"])} if t.get("methods") else {})}
                for t in tests
            ]}
        payload["skipCodeCoverage"] = False
        response = self.sf.post(f"{self.tooling}/runTestsAsynchronous", payload)
        if response.status_code != 200:
            try:
                errors = response.json()
                detail = "; ".join(e.get("message", "") for e in errors) if isinstance(errors, list) else str(errors)
            except ValueError:
                detail = response.text[:300]
            raise ApexError(f"Salesforce refused to start the Apex tests: {detail}")
        job_id = response.json()
        logger.info("Apex test job %s started", job_id)
        return job_id

    def status(self, job_id):
        """Queue items per class and the per-method results so far."""
        job_id = sf_id(job_id, "707")
        items = self.sf.query(
            "SELECT Id, ApexClassId, ApexClass.Name, Status, ExtendedStatus FROM ApexTestQueueItem "
            f"WHERE ParentJobId = '{job_id}' ORDER BY Id"
        )
        records = self.sf.query(
            "SELECT Id, QueueItemId, ApexClassId, ApexClass.Name, MethodName, Outcome, Message, StackTrace, "
            f"RunTime, IsTestSetup FROM ApexTestResult WHERE AsyncApexJobId = '{job_id}' ORDER BY Id"
        )
        # A passing @TestSetup method is not a test; a failing one is shown,
        # since it is why the class's tests failed.
        results = []
        for record in records:
            if record.get("IsTestSetup"):
                if record.get("Outcome") == "Pass":
                    continue
                record = {**record, "MethodName": f"{record.get('MethodName')} (test setup)"}
            results.append(result_row(record))
        queue = [{
            "id": i["Id"], "class_id": i["ApexClassId"], "class_name": (i.get("ApexClass") or {}).get("Name"),
            "status": i["Status"], "detail": i.get("ExtendedStatus"),
        } for i in items]
        # A class that failed as a whole (e.g. does not compile) has no method
        # results: report it as one error so it is not silently missing.
        with_results = {r.get("QueueItemId") for r in records}
        for item in queue:
            if item["status"] == "Failed" and item["id"] not in with_results:
                results.append({
                    "nodeid": nodeid(item["class_name"], "(class)"), "module": "apex", "file": item["class_name"],
                    "name": "(class)", "outcome": "error", "duration_s": 0.0,
                    "message": item["detail"] or "The class failed before its tests could run",
                    "details": item["detail"], "markers": ["apex"],
                })
        done = bool(queue) and all(i["status"] in FINAL_STATUSES for i in queue)
        return {
            "queue": queue,
            "results": results,
            "done": done,
            "aborted": any(i["status"] == "Aborted" for i in queue),
            "running": [i["class_name"] for i in queue if i["status"] == "Processing"],
        }

    def coverage(self, test_class_ids):
        """Coverage achieved by these test classes in their latest run."""
        if not test_class_ids:
            return []
        ids = ", ".join(f"'{sf_id(i, '01p')}'" for i in sorted(set(test_class_ids)))
        rows = self.tooling_query(
            "SELECT ApexClassOrTriggerId, ApexClassOrTrigger.Name, NumLinesCovered, NumLinesUncovered, Coverage "
            f"FROM ApexCodeCoverage WHERE ApexTestClassId IN ({ids})"
        )
        return merge_coverage(rows)

    def abort(self, job_id):
        """Stop every class of the job that has not finished; returns how many."""
        job_id = sf_id(job_id, "707")
        open_statuses = ", ".join(f"'{s}'" for s in OPEN_STATUSES)
        items = self.sf.query(
            f"SELECT Id FROM ApexTestQueueItem WHERE ParentJobId = '{job_id}' AND Status IN ({open_statuses})"
        )
        for item in items:
            response = self.sf.patch(f"{self.sf.api}/sobjects/ApexTestQueueItem/{item['Id']}", {"Status": "Aborted"})
            if response.status_code not in (204, 200):
                raise SalesforceApiError(response, "Abort Apex test class")
        return len(items)

    def wait(self, job_id, timeout=240, poll=3):
        """Block until the job is done (used by the live tests)."""
        deadline = time.monotonic() + timeout
        while True:
            state = self.status(job_id)
            if state["done"]:
                return state
            if time.monotonic() > deadline:
                raise ApexError(f"Apex test job {job_id} did not finish within {timeout} s")
            time.sleep(poll)
