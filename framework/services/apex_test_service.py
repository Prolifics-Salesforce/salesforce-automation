"""Run an org's Apex tests and read their results and code coverage.

Salesforce runs Apex tests itself, asynchronously, through the Tooling API:

  classes()   the org's own classes; test classes with their test methods
              (read from Salesforce's symbol table, or from the source when
              a class needs recompiling and Salesforce has no symbol table)
  start()     queues test classes (or methods, suites, all local tests, or
              all tests) and returns the job id (AsyncApexJob, "707...")
  status()    the job's per-class queue items and the per-method results so
              far; `done` once every class has finished, failed or been aborted
  coverage()  lines covered by the run's own test methods, per class /
              trigger, and which test method covered how many lines
  abort()     stops classes that have not started (Salesforce cannot stop
              a class that is already running; it finishes first)
  settings()  the org's Apex test settings (combined coverage only,
              parallel testing off)
  flows()     active Flows and their test coverage

The portal calls these across many short requests (a run can outlast any
single serverless call); the live tests in tests/api/apex call the same
methods, so they check exactly what the portal uses.
"""

import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import requests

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

# Ids per SOQL "IN (...)": keeps query URLs short in orgs with many classes.
CHUNK = 50

# Flow types Apex tests can cover (screen flows cannot be).
TESTABLE_FLOW_TYPES = {"AutoLaunchedFlow", "Workflow", "CustomEvent", "InvocableProcess",
                       "RecordTriggeredFlow", "PlatformEventTriggeredFlow"}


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


def _chunks(items, size=CHUNK):
    items = list(items)
    for start in range(0, len(items), size):
        yield items[start:start + size]


def merge_coverage(rows):
    """Per-test-method coverage rows (ApexCodeCoverage) -> one entry per class
    or trigger: covered / uncovered counts, the uncovered line numbers, and
    which test methods covered it (covered_by, most lines first).

    A line counts as covered if any test method covered it.
    """
    merged = {}
    for row in rows:
        target = row.get("ApexClassOrTrigger") or {}
        name = target.get("Name") or row.get("ApexClassOrTriggerId")
        entry = merged.setdefault(name, {
            "name": name,
            "type": "trigger" if str(row.get("ApexClassOrTriggerId", "")).startswith("01q") else "class",
            "covered": set(), "lines": set(), "counted": [0, 0], "by": {},
        })
        lines = row.get("Coverage") or {}
        covered = set(lines.get("coveredLines") or [])
        uncovered = set(lines.get("uncoveredLines") or [])
        entry["covered"] |= covered
        entry["lines"] |= covered | uncovered
        entry["counted"][0] = max(entry["counted"][0], row.get("NumLinesCovered") or 0)
        entry["counted"][1] = max(entry["counted"][1], (row.get("NumLinesCovered") or 0) + (row.get("NumLinesUncovered") or 0))
        test_class = (row.get("ApexTestClass") or {}).get("Name")
        if test_class and row.get("TestMethodName"):
            key = f"{test_class}.{row['TestMethodName']}"
            entry["by"][key] = max(entry["by"].get(key, 0), len(covered) or (row.get("NumLinesCovered") or 0))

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
            "covered_by": [{"test": t, "lines": n} for t, n in
                           sorted(entry["by"].items(), key=lambda kv: (-kv[1], kv[0])) if n],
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


# Test methods in source, for classes Salesforce has no symbol table for.
_COMMENTS = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
_STRINGS = re.compile(r"'(?:\\.|[^'\\])*'")
_CLASS_ISTEST = re.compile(r"@istest\b[^{;]*?\bclass\b", re.I | re.S)
_METHOD = re.compile(
    r"((?:@\w+(?:\s*\([^)]*\))?\s*)*)((?:\b(?:public|private|global|protected|static|testmethod|override|virtual)\s+)*)"
    r"void\s+(\w+)\s*\(",
    re.I,
)


def methods_from_source(body):
    """(is_test_class, test methods, test setup methods) read from Apex source."""
    code = _STRINGS.sub("''", _COMMENTS.sub(" ", body or ""))
    is_test = bool(_CLASS_ISTEST.search(code))
    methods, setup = [], []
    for annotations, modifiers, name in _METHOD.findall(code):
        ann = annotations.lower()
        if "@testsetup" in ann:
            setup.append(name)
        elif "@istest" in ann or "testmethod" in modifiers.lower():
            methods.append(name)
    return is_test or bool(methods), methods, setup


def methods_from_symbols(table):
    class_annotations = {a["name"].lower() for a in (table.get("tableDeclaration") or {}).get("annotations", [])}
    methods, setup = [], []
    for m in table.get("methods", []):
        annotations = {a["name"].lower() for a in m.get("annotations", [])}
        modifiers = {x.lower() for x in m.get("modifiers", [])}
        if "testsetup" in annotations:
            setup.append(m["name"])
        elif "istest" in annotations or "testmethod" in modifiers:
            methods.append(m["name"])
    return "istest" in class_annotations or bool(methods), methods, setup


# Parsed classes, reused while a class is unchanged (keyed by org, class id
# and last-modified time), so big orgs only pay for what changed.
_parsed = {}
_parsed_lock = threading.Lock()
_PARSED_MAX = 20000


def _soap_text(element, name):
    found = element.find(f"{{http://soap.sforce.com/2006/04/metadata}}{name}")
    return found.text if found is not None else None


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
        test classes with their test methods, and code classes.

        Test methods come from Salesforce's symbol table. A class that
        needs recompiling (IsValid false, e.g. after something it uses
        changed) has no symbol table, so its methods are read from its
        source instead and it is flagged needs_compile; it is never left
        out. Parsed classes are cached until they change.
        """
        rows = self.sf.query(
            "SELECT Id, Name, IsValid, LastModifiedDate FROM ApexClass WHERE NamespacePrefix = null ORDER BY Name"
        )
        org_key = self.sf.base_url
        parsed, missing = {}, []
        with _parsed_lock:
            for r in rows:
                hit = _parsed.get((org_key, r["Id"], r["LastModifiedDate"], r["IsValid"]))
                if hit is not None:
                    parsed[r["Id"]] = hit
                else:
                    missing.append(r)
        if missing:
            by_id = {r["Id"]: r for r in missing}
            no_table = []
            for chunk in _chunks(by_id):
                ids = ", ".join(f"'{i}'" for i in chunk)
                for row in self.tooling_query(f"SELECT Id, SymbolTable FROM ApexClass WHERE Id IN ({ids})"):
                    table = row.get("SymbolTable")
                    if table:
                        parsed[row["Id"]] = (*methods_from_symbols(table), "symbol table")
                    else:
                        no_table.append(row["Id"])
            for chunk in _chunks(no_table):
                ids = ", ".join(f"'{i}'" for i in chunk)
                for row in self.sf.query(f"SELECT Id, Body FROM ApexClass WHERE Id IN ({ids})"):
                    parsed[row["Id"]] = (*methods_from_source(row.get("Body")), "source")
            with _parsed_lock:
                if len(_parsed) > _PARSED_MAX:
                    _parsed.clear()
                for r in missing:
                    if r["Id"] in parsed:
                        _parsed[(org_key, r["Id"], r["LastModifiedDate"], r["IsValid"])] = parsed[r["Id"]]

        tests, code = [], []
        for r in rows:
            is_test, methods, setup, source = parsed.get(r["Id"], (False, [], [], "unknown"))
            entry = {"id": r["Id"], "name": r["Name"], "valid": bool(r["IsValid"]),
                     "needs_compile": not r["IsValid"], "read_from": source}
            if is_test:
                tests.append({**entry, "methods": methods, "setup_methods": setup})
            else:
                code.append(entry)
        return {"test_classes": tests, "code_classes": code}

    def suites(self):
        """The org's Apex test suites and their classes."""
        try:
            suites = self.tooling_query("SELECT Id, TestSuiteName FROM ApexTestSuite ORDER BY TestSuiteName")
        except SalesforceApiError:
            logger.exception("Could not read Apex test suites")
            return []
        members = {}
        if suites:
            for row in self.tooling_query("SELECT ApexTestSuiteId, ApexClassId FROM TestSuiteMembership"):
                members.setdefault(row["ApexTestSuiteId"], []).append(row["ApexClassId"])
        return [{"id": s["Id"], "name": s["TestSuiteName"], "class_ids": members.get(s["Id"], [])} for s in suites]

    def settings(self):
        """The org's Apex test settings, from the Metadata API (ApexSettings).

        aggregate_only: "Store Only Aggregated Code Coverage" is on, so
        Salesforce keeps no per-test coverage and a run's own coverage
        cannot be told apart from the org's total.
        parallel_disabled: "Disable Parallel Apex Testing" is on.
        Returns None values when the settings cannot be read.
        """
        out = {"aggregate_only": None, "parallel_disabled": None}
        token = getattr(self.sf.auth, "access_token", None)
        if not token or not self.sf.base_url:
            return out
        version = self.sf.api_version.lstrip("v")
        envelope = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
            'xmlns:met="http://soap.sforce.com/2006/04/metadata"><soapenv:Header><met:SessionHeader>'
            f"<met:sessionId>{token}</met:sessionId></met:SessionHeader></soapenv:Header><soapenv:Body>"
            "<met:readMetadata><met:type>ApexSettings</met:type><met:fullNames>Apex</met:fullNames>"
            "</met:readMetadata></soapenv:Body></soapenv:Envelope>"
        )
        try:
            response = requests.post(
                f"{self.sf.base_url}/services/Soap/m/{version}", data=envelope.encode(),
                headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": '""'}, timeout=30,
            )
            if response.status_code != 200:
                return out
            root = ET.fromstring(response.content)
            record = next(iter(root.iter("{http://soap.sforce.com/2006/04/metadata}records")), None)
            if record is None:
                return out
            out["aggregate_only"] = _soap_text(record, "enableAggregateCodeCoverageOnly") == "true"
            out["parallel_disabled"] = _soap_text(record, "enableDisableParallelApexTesting") == "true"
        except (requests.RequestException, ET.ParseError):
            logger.exception("Could not read the org's Apex settings")
        return out

    def flows(self):
        """Active Flows (and processes) with their Apex test coverage."""
        try:
            flows = self.tooling_query(
                "SELECT Id, MasterLabel, Definition.DeveloperName, ProcessType, VersionNumber "
                "FROM Flow WHERE Status = 'Active'"
            )
            coverage = self.tooling_query(
                "SELECT FlowVersionId, NumElementsCovered, NumElementsNotCovered FROM FlowTestCoverage"
            )
        except SalesforceApiError:
            logger.exception("Could not read Flow coverage")
            return None
        by_version = {}
        for row in coverage:
            covered, missed = row.get("NumElementsCovered") or 0, row.get("NumElementsNotCovered") or 0
            best = by_version.get(row["FlowVersionId"])
            if not best or covered > best[0]:
                by_version[row["FlowVersionId"]] = (covered, missed)
        out = []
        for f in flows:
            covered, missed = by_version.get(f["Id"], (0, None))
            total = covered + (missed or 0)
            out.append({
                "name": f["MasterLabel"], "api_name": (f.get("Definition") or {}).get("DeveloperName"),
                "type": f["ProcessType"], "version": f.get("VersionNumber"),
                "testable": f["ProcessType"] in TESTABLE_FLOW_TYPES,
                "covered": f["Id"] in by_version and covered > 0,
                "elements_covered": covered if f["Id"] in by_version else None,
                "elements_total": total if f["Id"] in by_version else None,
                "percent": round(100 * covered / total, 1) if f["Id"] in by_version and total else None,
            })
        testable = [f for f in out if f["testable"]]
        return {
            "flows": sorted(out, key=lambda f: (not f["testable"], f["covered"], f["name"])),
            "testable": len(testable),
            "covered": sum(1 for f in testable if f["covered"]),
            "percent": round(100 * sum(1 for f in testable if f["covered"]) / len(testable), 1) if testable else None,
        }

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

    def start(self, tests=None, run_local_tests=False, run_all=False, suite_ids=None):
        """Queue Apex tests; returns the job id.

        tests: [{"class_id": "01p...", "methods": ["m1", ...] or None}, ...]
        run_local_tests: all test classes in the org except managed packages.
        run_all: every test class, including installed packages'.
        suite_ids: Apex test suites.
        """
        if run_all:
            payload = {"testLevel": "RunAllTestsInOrg"}
        elif run_local_tests:
            payload = {"testLevel": "RunLocalTests"}
        elif suite_ids:
            payload = {"suiteids": ",".join(sf_id(s, "05F") for s in suite_ids)}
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

    def coverage(self, test_class_ids, since=None, methods=None):
        """Coverage achieved by these test classes' methods in this run.

        Salesforce keeps the latest coverage of each test method. since
        (the run's start, UTC) leaves out methods that did not run now;
        methods {test class id: [method, ...]} keeps only the chosen ones.
        """
        if not test_class_ids:
            return []
        rows = []
        for chunk in _chunks(sorted(set(test_class_ids))):
            ids = ", ".join(f"'{sf_id(i, '01p')}'" for i in chunk)
            soql = (
                "SELECT ApexTestClassId, ApexTestClass.Name, TestMethodName, ApexClassOrTriggerId, "
                "ApexClassOrTrigger.Name, NumLinesCovered, NumLinesUncovered, Coverage "
                f"FROM ApexCodeCoverage WHERE ApexTestClassId IN ({ids})"
            )
            if since:
                soql += f" AND SystemModstamp >= {_soql_time(since - timedelta(minutes=2))}"
            rows.extend(self.tooling_query(soql))
        if methods:
            rows = [r for r in rows if not methods.get(r.get("ApexTestClassId"))
                    or r.get("TestMethodName") in methods[r["ApexTestClassId"]]]
        return merge_coverage(rows)

    def other_jobs(self, job_id, test_class_ids, since):
        """Other Apex test jobs that ran these classes since `since`: their
        coverage may be mixed into this run's (Salesforce keeps one per method)."""
        job_id = sf_id(job_id, "707")
        jobs = set()
        for chunk in _chunks(sorted(set(test_class_ids))):
            ids = ", ".join(f"'{sf_id(i, '01p')}'" for i in chunk)
            for row in self.sf.query(
                f"SELECT AsyncApexJobId FROM ApexTestResult WHERE ApexClassId IN ({ids}) "
                f"AND SystemModstamp >= {_soql_time(since)} AND AsyncApexJobId != '{job_id}'"
            ):
                jobs.add(row["AsyncApexJobId"])
        return sorted(jobs)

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


def _soql_time(moment):
    """A datetime (aware or UTC-naive) as a SOQL datetime literal."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_now():
    return datetime.now(timezone.utc)
