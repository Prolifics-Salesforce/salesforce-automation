"""Unit tests for Apex testing, with recorded Salesforce responses
(no org, no database). The live checks are in tests/api/apex.

Run:  python -m pytest portal_tests -q
"""

import pytest

from framework.clients.salesforce_client import SalesforceClient, WritesBlocked
from framework.services import apex_test_service as svc_mod
from framework.services.apex_test_service import (
    ApexError, ApexTestService, coverage_summary, merge_coverage, result_row, sf_id,
)

JOB = "707g800000AbCdEAAZ"
CLASS_ID = "01pg800000HChKLAA1"


class FakeResponse:
    def __init__(self, status, body=None, text=""):
        self.status_code, self._body, self.text = status, body, text or str(body)

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class FakeSF:
    """Answers SOQL by the object queried, records writes."""
    api = "/services/data/v66.0"
    api_version = "v66.0"
    base_url = "https://acme.my.salesforce.com"

    def __init__(self, tables=None, post=None, tooling=None):
        self.tables = tables or {}
        self.tooling = tooling or {}
        self.post_response = post
        self.posts, self.patches, self.queries = [], [], []

    def _table(self, soql, tables):
        self.queries.append(soql)
        for name, rows in tables.items():
            if f"FROM {name} " in soql + " ":
                return rows(soql) if callable(rows) else rows
        raise AssertionError(f"unexpected query {soql}")

    def query(self, soql):
        return self._table(soql, self.tables)

    def get(self, endpoint, params=None):
        assert endpoint.endswith("/tooling/query")
        return FakeResponse(200, {"done": True, "records": self._table(params["q"], self.tooling)})

    def post(self, endpoint, payload):
        self.posts.append((endpoint, payload))
        return self.post_response

    def patch(self, endpoint, payload):
        self.patches.append((endpoint, payload))
        return FakeResponse(204)


def queue(status, name="PursuitServiceTest", detail="(3/3)", item="709g8000001AAAAAA1"):
    return {"Id": item, "ApexClassId": CLASS_ID, "ApexClass": {"Name": name}, "Status": status, "ExtendedStatus": detail}


def result(method, outcome="Pass", setup=False, message=None, trace=None, item="709g8000001AAAAAA1", ms=120):
    return {"Id": "07Mx", "QueueItemId": item, "ApexClassId": CLASS_ID, "ApexClass": {"Name": "PursuitServiceTest"},
            "MethodName": method, "Outcome": outcome, "Message": message, "StackTrace": trace,
            "RunTime": ms, "IsTestSetup": setup}


# ------------------------------------------------------------ ids

@pytest.mark.parametrize("value,prefix", [(CLASS_ID, "01p"), (JOB, "707"), ("01pg800000HChKL", "01p")])
def test_valid_ids_pass(value, prefix):
    assert sf_id(value, prefix) == value


@pytest.mark.parametrize("value,prefix", [
    ("", "01p"), (None, "707"), ("01p' OR Id != '", "01p"), (CLASS_ID, "707"),
    ("01pg800000HChKLAA1x", "01p"), ("01pg80000-HChKLAA1", "01p"),
])
def test_invalid_ids_are_refused(value, prefix):
    with pytest.raises(ApexError, match="valid Salesforce id"):
        sf_id(value, prefix)


# ------------------------------------------------------------ listing classes

def symbol_table(class_annotations=(), methods=()):
    return {"tableDeclaration": {"annotations": [{"name": a} for a in class_annotations]},
            "methods": [{"name": n, "annotations": [{"name": a} for a in ann], "modifiers": list(mods)}
                        for n, ann, mods in methods]}


BROKEN_SOURCE = """
@IsTest
private class BrokenTest {
    // @IsTest static void commentedOut() {}
    @TestSetup static void data() { insert new Account(Name = '@IsTest static void notReal()'); }
    @IsTest static void stillListed() { Missing.call(); }
    static testMethod void legacyStyle() {}
    private static void helper() {}
}
"""


class ClassOrg:
    """An org's ApexClass rows: standard query, tooling SymbolTable, Body."""

    def __init__(self, classes):
        self.classes = {c["Id"]: c for c in classes}
        self.tooling_calls = 0
        self.body_calls = 0

    def _ids(self, soql):
        import re
        return re.findall(r"'(01p[A-Za-z0-9]+)'", soql)

    def standard(self, soql):
        if "Body" in soql:
            self.body_calls += 1
            return [{"Id": i, "Body": self.classes[i].get("Body")} for i in self._ids(soql)]
        return [{k: c[k] for k in ("Id", "Name", "IsValid", "LastModifiedDate")} for c in self.classes.values()]

    def tooling(self, soql):
        self.tooling_calls += 1
        return [{"Id": i, "SymbolTable": self.classes[i].get("SymbolTable")} for i in self._ids(soql)]

    def sf(self):
        return FakeSF(tables={"ApexClass": self.standard}, tooling={"ApexClass": self.tooling})


def apex_class(cid, name, table=None, body=None, valid=True, modified="2026-01-01T00:00:00.000+0000"):
    return {"Id": cid, "Name": name, "IsValid": valid, "LastModifiedDate": modified, "SymbolTable": table, "Body": body}


@pytest.fixture(autouse=True)
def fresh_parse_cache():
    svc_mod._parsed.clear()
    yield
    svc_mod._parsed.clear()


def test_classes_split_tests_from_code_and_exclude_setup_methods():
    org = ClassOrg([
        apex_class(CLASS_ID, "PursuitServiceTest", symbol_table(
            ["IsTest"], [("setup", ["TestSetup"], ["static"]), ("one", ["IsTest"], ["static"]),
                         ("helper", [], ["private"]), ("legacy", [], ["static", "testMethod"])])),
        apex_class("01pg800000HChKMAA1", "PursuitService", symbol_table([], [("run", [], ["public"])])),
    ])
    out = ApexTestService(org.sf()).classes()
    [test] = out["test_classes"]
    assert test["methods"] == ["one", "legacy"]
    assert test["setup_methods"] == ["setup"]
    assert test["read_from"] == "symbol table" and test["needs_compile"] is False
    assert [c["name"] for c in out["code_classes"]] == ["PursuitService"]


def test_annotation_names_are_case_insensitive():
    org = ClassOrg([apex_class(CLASS_ID, "T", symbol_table(["isTest"], [("m", ["ISTEST"], [])]))])
    assert ApexTestService(org.sf()).classes()["test_classes"][0]["methods"] == ["m"]


def test_class_needing_recompile_is_still_listed_from_its_source():
    """IsValid false: Salesforce gives no symbol table; the source is read instead."""
    org = ClassOrg([apex_class("01pg800000HChKNAA1", "BrokenTest", None, BROKEN_SOURCE, valid=False)])
    [test] = ApexTestService(org.sf()).classes()["test_classes"]
    assert test["methods"] == ["stillListed", "legacyStyle"]
    assert test["setup_methods"] == ["data"]
    assert test["needs_compile"] is True and test["valid"] is False and test["read_from"] == "source"


def test_source_parser_ignores_comments_and_strings():
    is_test, methods, setup = svc_mod.methods_from_source(BROKEN_SOURCE)
    assert is_test and "commentedOut" not in methods and "notReal" not in methods


def test_code_class_without_tests_is_not_a_test_class():
    assert svc_mod.methods_from_source("public class Svc { public void run() {} }")[0] is False


def test_unchanged_classes_are_parsed_once():
    org = ClassOrg([apex_class(CLASS_ID, "T", symbol_table(["IsTest"], [("m", ["IsTest"], [])]))])
    ApexTestService(org.sf()).classes()
    ApexTestService(org.sf()).classes()
    assert org.tooling_calls == 1
    org.classes[CLASS_ID]["LastModifiedDate"] = "2026-02-01T00:00:00.000+0000"   # edited: read again
    ApexTestService(org.sf()).classes()
    assert org.tooling_calls == 2


def test_big_orgs_are_read_in_chunks():
    """One symbol-table query per 50 classes, so no URL is too long."""
    org = ClassOrg([apex_class(f"01pg8000000{i:04d}AAA", f"C{i}", symbol_table([], [])) for i in range(120)])
    out = ApexTestService(org.sf()).classes()
    assert len(out["code_classes"]) == 120
    assert org.tooling_calls == 3


# ------------------------------------------------------------ starting

def test_start_sends_classes_and_methods_with_coverage():
    sf = FakeSF(post=FakeResponse(200, JOB))
    job = ApexTestService(sf).start(tests=[{"class_id": CLASS_ID, "methods": ["a"]}, {"class_id": "01pg800000HChKMAA1"}])
    assert job == JOB
    endpoint, payload = sf.posts[0]
    assert endpoint.endswith("/tooling/runTestsAsynchronous")
    assert payload == {"tests": [{"classId": CLASS_ID, "testMethods": ["a"]}, {"classId": "01pg800000HChKMAA1"}],
                       "skipCodeCoverage": False}


def test_start_all_local_tests():
    sf = FakeSF(post=FakeResponse(200, JOB))
    ApexTestService(sf).start(run_local_tests=True)
    assert sf.posts[0][1] == {"testLevel": "RunLocalTests", "skipCodeCoverage": False}


def test_start_every_test_including_packages():
    sf = FakeSF(post=FakeResponse(200, JOB))
    ApexTestService(sf).start(run_all=True)
    assert sf.posts[0][1] == {"testLevel": "RunAllTestsInOrg", "skipCodeCoverage": False}


def test_start_suites():
    sf = FakeSF(post=FakeResponse(200, JOB))
    ApexTestService(sf).start(suite_ids=["05Fg80000000001AAA", "05Fg80000000002AAA"])
    assert sf.posts[0][1] == {"suiteids": "05Fg80000000001AAA,05Fg80000000002AAA", "skipCodeCoverage": False}


def test_bad_suite_id_is_refused():
    with pytest.raises(ApexError):
        ApexTestService(FakeSF()).start(suite_ids=["05F' OR Id != '"])


def test_suites_list_their_classes():
    sf = FakeSF(tooling={
        "ApexTestSuite": [{"Id": "05Fg80000000001AAA", "TestSuiteName": "Smoke"}],
        "TestSuiteMembership": [{"ApexTestSuiteId": "05Fg80000000001AAA", "ApexClassId": CLASS_ID}],
    })
    assert ApexTestService(sf).suites() == [{"id": "05Fg80000000001AAA", "name": "Smoke", "class_ids": [CLASS_ID]}]


def test_start_refusal_shows_salesforce_message():
    sf = FakeSF(post=FakeResponse(403, [{"errorCode": "INVALID_INPUT",
                                          "message": "The Apex class with ID 01p000000000000AAA doesn't exist"}]))
    with pytest.raises(ApexError, match="doesn't exist"):
        ApexTestService(sf).start(tests=[{"class_id": "01p000000000000AAA"}])


def test_start_refusal_without_json():
    with pytest.raises(ApexError, match="Service Unavailable"):
        ApexTestService(FakeSF(post=FakeResponse(503, None, "Service Unavailable"))).start(tests=[{"class_id": CLASS_ID}])


def test_start_with_nothing_chosen_never_calls_salesforce():
    sf = FakeSF()
    with pytest.raises(ApexError, match="at least one"):
        ApexTestService(sf).start(tests=[])
    assert sf.posts == []


# ------------------------------------------------------------ progress

def run_status(items, results):
    sf = FakeSF(tables={"ApexTestQueueItem": items, "ApexTestResult": results})
    return ApexTestService(sf).status(JOB)


@pytest.mark.parametrize("state", ["Holding", "Queued", "Preparing", "Processing"])
def test_open_queue_states_are_not_done(state):
    out = run_status([queue(state, detail=None)], [])
    assert out["done"] is False
    assert out["running"] == (["PursuitServiceTest"] if state == "Processing" else [])


def test_no_queue_items_yet_is_not_done():
    assert run_status([], [])["done"] is False


def test_completed_run_maps_outcomes_and_hides_passing_setup():
    out = run_status([queue("Completed")], [
        result("setup", setup=True), result("passes", ms=250),
        result("fails", "Fail", message="System.AssertException: Assertion Failed: no",
               trace="Class.PursuitServiceTest.fails: line 4, column 1"),
        result("broken", "CompileFail", message="Compile error"), result("later", "Skip"),
    ])
    assert out["done"] and not out["aborted"]
    by = {r["name"]: r for r in out["results"]}
    assert set(by) == {"passes", "fails", "broken", "later"}
    assert [by[n]["outcome"] for n in ("passes", "fails", "broken", "later")] == ["passed", "failed", "error", "skipped"]
    assert by["passes"]["duration_s"] == 0.25
    assert by["fails"]["nodeid"] == "apex/PursuitServiceTest::fails"
    assert "line 4, column 1" in by["fails"]["details"] and by["fails"]["message"].startswith("System.AssertException")


def test_failing_setup_method_is_reported():
    out = run_status([queue("Completed")], [result("setup", "Fail", setup=True, message="DML failed")])
    assert [r["name"] for r in out["results"]] == ["setup (test setup)"]
    assert out["results"][0]["outcome"] == "failed"


def test_class_that_failed_without_results_becomes_an_error():
    out = run_status([queue("Failed", detail="Class does not compile")], [])
    assert out["done"]
    [r] = out["results"]
    assert r["outcome"] == "error" and r["name"] == "(class)" and "compile" in r["message"]


def test_aborted_run():
    out = run_status([queue("Aborted", detail=None), queue("Completed", "Other", item="709g8000001AAAAAA2")],
                     [result("a", item="709g8000001AAAAAA2")])
    assert out["done"] and out["aborted"]


def test_status_refuses_a_bad_job_id_before_querying():
    sf = FakeSF()
    with pytest.raises(ApexError):
        ApexTestService(sf).status("707' OR Id != '")
    assert sf.queries == []


def test_unknown_outcome_counts_as_error():
    assert result_row({"Outcome": "Weird"})["outcome"] == "error"


# ------------------------------------------------------------ coverage

def cov_row(name, covered, uncovered, prefix="01p", counts=None):
    return {"ApexClassOrTriggerId": prefix + "g800000XXXXXAA1", "ApexClassOrTrigger": {"Name": name},
            "NumLinesCovered": counts[0] if counts else len(covered),
            "NumLinesUncovered": counts[1] if counts else len(uncovered),
            "Coverage": {"coveredLines": covered, "uncoveredLines": uncovered}}


def test_coverage_is_the_union_of_test_methods():
    merged = merge_coverage([
        cov_row("Svc", [1, 2], [3, 4, 5]),   # method A
        cov_row("Svc", [3], [1, 2, 4, 5]),   # method B covers line 3
    ])
    [svc] = merged
    assert (svc["covered"], svc["uncovered"], svc["percent"]) == (3, 2, 60.0)
    assert svc["uncovered_lines"] == [4, 5]


def test_triggers_are_recognised_and_lowest_coverage_comes_first():
    merged = merge_coverage([cov_row("Good", [1, 2, 3, 4], []), cov_row("LeadTrigger", [1], [2, 3, 4], prefix="01q")])
    assert [c["name"] for c in merged] == ["LeadTrigger", "Good"]
    assert merged[0]["type"] == "trigger" and merged[1]["type"] == "class"


def test_coverage_without_line_detail_uses_counts():
    [c] = merge_coverage([{**cov_row("X", [], [], counts=(3, 1)), "Coverage": None}])
    assert (c["covered"], c["uncovered"], c["percent"], c["uncovered_lines"]) == (3, 1, 75.0, [])


def test_class_with_no_lines_has_no_percentage():
    [c] = merge_coverage([cov_row("Empty", [], [])])
    assert c["percent"] is None


def test_summary_counts_classes_below_75_percent():
    classes = merge_coverage([cov_row("A", [1, 2, 3], [4]), cov_row("B", [1], [2, 3, 4]), cov_row("C", [1, 2, 3, 4], [])])
    s = coverage_summary(classes)
    assert (s["covered"], s["total"], s["percent"], s["below_threshold"]) == (8, 12, 66.7, 1)
    assert coverage_summary([])["percent"] is None


def test_coverage_names_the_test_methods_that_covered_each_class():
    rows = [
        {**cov_row("Svc", [1, 2], [3, 4]), "ApexTestClass": {"Name": "SvcTest"}, "TestMethodName": "a"},
        {**cov_row("Svc", [1, 2, 3], [4]), "ApexTestClass": {"Name": "SvcTest"}, "TestMethodName": "b"},
    ]
    [svc] = merge_coverage(rows)
    assert svc["covered_by"] == [{"test": "SvcTest.b", "lines": 3}, {"test": "SvcTest.a", "lines": 2}]


def test_coverage_is_limited_to_this_run_and_the_chosen_methods():
    from datetime import datetime, timezone
    rows = [
        {**cov_row("Svc", [1], [2]), "ApexTestClassId": CLASS_ID, "TestMethodName": "chosen"},
        {**cov_row("Svc", [2], [1]), "ApexTestClassId": CLASS_ID, "TestMethodName": "not_chosen"},
    ]
    sf = FakeSF(tooling={"ApexCodeCoverage": rows})
    started = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    [svc] = ApexTestService(sf).coverage([CLASS_ID], since=started, methods={CLASS_ID: ["chosen"]})
    assert (svc["covered"], svc["uncovered_lines"]) == (1, [2])
    assert "SystemModstamp >= 2026-12-01T09:58:00Z" in sf.queries[0]


def test_coverage_of_many_classes_is_read_in_chunks():
    sf = FakeSF(tooling={"ApexCodeCoverage": []})
    ApexTestService(sf).coverage([f"01pg8000000{i:04d}AAA" for i in range(51)])
    assert len(sf.queries) == 2


def test_coverage_query_uses_validated_ids_only():
    sf = FakeSF(tooling={"ApexCodeCoverage": []})
    with pytest.raises(ApexError):
        ApexTestService(sf).coverage(["01p' OR Id != '"])
    assert ApexTestService(sf).coverage([]) == []


# ------------------------------------------------------------ abort, permission

def test_abort_patches_each_unfinished_class():
    sf = FakeSF(tables={"ApexTestQueueItem": [{"Id": "709A"}, {"Id": "709B"}]})
    assert ApexTestService(sf).abort(JOB) == 2
    assert [p[1] for p in sf.patches] == [{"Status": "Aborted"}] * 2
    assert "Status IN ('Holding', 'Queued', 'Preparing', 'Processing')" in sf.queries[0]


def test_missing_author_apex_is_reported():
    sf = FakeSF(tables={"UserPermissionAccess": [{"PermissionsAuthorApex": False}]})
    assert ApexTestService(sf).can_run_tests() is False


def test_permission_that_cannot_be_read_is_unknown():
    def boom(_):
        raise RuntimeError("no access")
    assert ApexTestService(FakeSF(tables={"UserPermissionAccess": boom})).can_run_tests() is None


@pytest.mark.parametrize("org_type,sandbox,production", [
    ("Developer Edition", False, False), ("Unlimited Edition", False, True),
    ("Enterprise Edition", True, False), ("Enterprise Edition", False, True),
])
def test_production_detection(org_type, sandbox, production):
    sf = FakeSF(tables={"Organization": [{"Name": "Org", "OrganizationType": org_type, "IsSandbox": sandbox}]})
    assert ApexTestService(sf).org()["is_production"] is production


def test_wait_gives_up_after_timeout(monkeypatch):
    sf = FakeSF(tables={"ApexTestQueueItem": [queue("Processing")], "ApexTestResult": []})
    monkeypatch.setattr(svc_mod.time, "sleep", lambda s: None)
    clock = iter(range(0, 1000, 50))
    monkeypatch.setattr(svc_mod.time, "monotonic", lambda: next(clock))
    with pytest.raises(ApexError, match="did not finish"):
        ApexTestService(sf).wait(JOB, timeout=100)


# ------------------------------------------------------------ production write guard

@pytest.mark.parametrize("method,endpoint", [
    ("POST", "/services/data/v66.0/sobjects/Lead"),
    ("PATCH", "/services/data/v66.0/sobjects/Lead/00Q"),
    ("DELETE", "/services/data/v66.0/sobjects/Lead/00Q"),
    ("POST", "/services/data/v66.0/composite/sobjects"),
    ("POST", "/services/data/v66.0/tooling/sobjects/ApexClass"),
])
def test_blocked_client_refuses_writes(method, endpoint):
    client = SalesforceClient()
    client.block_writes("production")
    with pytest.raises(WritesBlocked, match="production"):
        client._check_write(method, endpoint)


@pytest.mark.parametrize("method,endpoint", [
    ("GET", "/services/data/v66.0/sobjects/Lead/describe"),
    ("POST", "/services/data/v66.0/tooling/runTestsAsynchronous"),
    ("PATCH", "/services/data/v66.0/sobjects/ApexTestQueueItem/709A"),
    ("POST", "/services/oauth2/token"),
])
def test_blocked_client_still_reads_and_runs_apex(method, endpoint):
    client = SalesforceClient()
    client.block_writes("production")
    client._check_write(method, endpoint)


def test_unblocked_client_allows_writes():
    SalesforceClient()._check_write("DELETE", "/services/data/v66.0/sobjects/Lead/00Q")


def test_lead_conversion_is_blocked_too():
    client = SalesforceClient()
    client.block_writes("production")
    with pytest.raises(WritesBlocked):
        client.convert_lead("00Qx", "Closed - Converted")


def test_client_uses_given_credentials():
    client = SalesforceClient(credentials={"client_id": "abc", "client_secret": "s",
                                           "login_url": "https://acme.my.salesforce.com/", "api_version": "v62.0"})
    assert client.api == "/services/data/v62.0"
    assert client.auth.client_id == "abc" and client.auth.login_url == "https://acme.my.salesforce.com"


# ------------------------------------------------------------ portal run lifecycle (backend/apex.py)

from datetime import datetime, timedelta, timezone  # noqa: E402

from backend import apex as portal_apex  # noqa: E402


class FakeDB:
    """In-memory stand-in for backend.db's run functions."""

    def __init__(self):
        self.runs, self.coverage = {}, {}

    def start_run(self, label, selection, trigger, environment, creds, kind, plan=None, schedule_id=None,
                  started_by=None):
        run_id = len(self.runs) + 1
        self.runs[run_id] = {"id": run_id, "status": "running", "kind": kind, "scope_label": label,
                             "selection": selection, "progress": None, "external_id": None, "notes": [],
                             "started_by": started_by, "schedule_id": schedule_id,
                             "started_at": datetime.now(timezone.utc) - timedelta(seconds=30)}
        return run_id

    def add_note(self, run_id, note):
        self.runs[run_id]["notes"].append(note)

    def set_external_id(self, run_id, job, progress):
        self.runs[run_id].update(external_id=job, progress=progress)

    def claim_sync(self, run_id, interval):
        r = self.runs[run_id]
        if r["status"] != "running" or r.get("claimed"):
            return None
        r["claimed"] = True
        return dict(r)

    def release_sync(self, run_id):
        self.runs[run_id]["claimed"] = False

    def update_progress(self, run_id, progress):
        self.runs[run_id]["progress"] = progress

    def finish_run(self, run_id, run):
        self.runs[run_id].update(status=run["status"], summary=run["summary"], tests=run["tests"])

    def fail_run(self, run_id, message):
        self.runs[run_id].update(status="error", errors=message)

    def abort_run(self, run_id, message):
        if self.runs[run_id]["status"] == "running":
            self.runs[run_id]["status"] = "aborted"

    def save_coverage(self, run_id, classes, summary):
        self.coverage[run_id] = (classes, summary)

    def get_run(self, run_id):
        return self.runs.get(run_id)

    def test_stats(self, kind):
        return {}


TEST_CLASSES = [{"id": CLASS_ID, "name": "PursuitServiceTest", "methods": ["one", "two", "three"]}]


class FakeService:
    def __init__(self, states, coverage=None, settings=None, others=(), suites=()):
        self.states, self.started, self.aborted = list(states), [], []
        self.cov = coverage or []
        self.coverage_calls = []
        self._settings = settings or {"aggregate_only": False, "parallel_disabled": False}
        self.others, self._suites = list(others), list(suites)
        self.options = []

    def start(self, tests, run_local_tests, run_all=False, suite_ids=None):
        self.started.append((tests, run_local_tests))
        self.options.append({"run_all": run_all, "suite_ids": suite_ids})
        return JOB

    def status(self, job):
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def coverage(self, ids, since=None, methods=None):
        self.coverage_calls.append({"ids": ids, "since": since, "methods": methods})
        return self.cov

    def settings(self):
        return self._settings

    def suites(self):
        return self._suites

    def other_jobs(self, job, ids, since):
        return self.others

    def coverage_by_class(self):
        return {"PursuitService": {"covered": 9, "uncovered": 1, "percent": 90.0, "type": "class"}}

    def org_wide_coverage(self):
        return 41

    def abort(self, job):
        self.aborted.append(job)


@pytest.fixture
def lifecycle(monkeypatch):
    fake_db = FakeDB()
    monkeypatch.setattr(portal_apex, "db", fake_db)
    monkeypatch.setattr(portal_apex, "_creds", lambda cid: {"name": "Dev org", "db_id": None, "environment": "dev",
                                                            "login_url": "https://a.my.salesforce.com", "client_id": "x"})
    monkeypatch.setattr(portal_apex, "_test_classes", lambda creds: (TEST_CLASSES, True))
    monkeypatch.setattr(portal_apex, "_forget_catalog", lambda creds: None)
    import backend.alerts
    monkeypatch.setattr(backend.alerts, "run_finished", lambda run_id: None)
    state = {}

    def use(service):
        state["svc"] = service
        monkeypatch.setattr(portal_apex, "service_for", lambda creds: service)
        return service

    return fake_db, use


def done_state(results, aborted=False):
    return {"queue": [{"id": "709A", "class_id": CLASS_ID, "class_name": "PursuitServiceTest",
                       "status": "Aborted" if aborted else "Completed", "detail": None}],
            "results": results, "done": True, "aborted": aborted, "running": []}


RUNNING = {"queue": [{"id": "709A", "class_id": CLASS_ID, "class_name": "PursuitServiceTest",
                      "status": "Processing", "detail": "(1/3)"}],
           "results": [result_row(result("one"))], "done": False, "aborted": False, "running": ["PursuitServiceTest"]}


def test_start_validates_methods_and_records_the_job(lifecycle):
    fake_db, use = lifecycle
    svc = use(FakeService([RUNNING]))
    run_id = portal_apex.start(None, tests=[{"class_id": CLASS_ID, "methods": ["two"]}])
    run = fake_db.runs[run_id]
    assert run["kind"] == "apex" and run["external_id"] == JOB
    assert run["scope_label"] == "Apex · PursuitServiceTest (1 of 3 methods)"
    assert run["progress"]["total"] == 1
    assert svc.started == [([{"class_id": CLASS_ID, "methods": ["two"]}], False)]


def test_choosing_every_method_runs_the_whole_class(lifecycle):
    fake_db, use = lifecycle
    svc = use(FakeService([RUNNING]))
    portal_apex.start(None, tests=[{"class_id": CLASS_ID, "methods": ["one", "two", "three"]}])
    assert svc.started[0][0] == [{"class_id": CLASS_ID, "methods": None}]


@pytest.mark.parametrize("tests,match", [
    ([{"class_id": "01pg800000ZZZZZAA1"}], "not an Apex test class"),
    ([{"class_id": CLASS_ID, "methods": ["nope"]}], "no test method nope"),
    ([], "at least one"),
])
def test_start_refuses_bad_choices_without_creating_a_run(lifecycle, tests, match):
    fake_db, use = lifecycle
    use(FakeService([RUNNING]))
    with pytest.raises(portal_apex.ApexError, match=match):
        portal_apex.start(None, tests=tests)
    assert fake_db.runs == {}


def test_start_refused_without_author_apex(lifecycle, monkeypatch):
    fake_db, use = lifecycle
    use(FakeService([RUNNING]))
    monkeypatch.setattr(portal_apex, "_test_classes", lambda creds: (TEST_CLASSES, False))
    with pytest.raises(portal_apex.ApexError, match="Author Apex"):
        portal_apex.start(None, run_local_tests=True)


def test_salesforce_refusal_marks_the_run_as_error(lifecycle):
    fake_db, use = lifecycle
    svc = use(FakeService([RUNNING]))

    def refuse(*args, **kwargs):
        raise ApexError("INVALID_INPUT")
    svc.start = refuse
    with pytest.raises(portal_apex.ApexError):
        portal_apex.start(None, run_local_tests=True)
    assert fake_db.runs[1]["status"] == "error"


def test_sync_updates_progress_then_finishes_with_coverage(lifecycle):
    fake_db, use = lifecycle
    final = done_state([result_row(result("one")), result_row(result("two", "Fail", message="boom"))])
    use(FakeService([RUNNING, final], coverage=merge_coverage([cov_row("PursuitService", [1, 2, 3], [4])])))
    run_id = portal_apex.start(None, run_local_tests=True)

    assert portal_apex.sync(run_id)
    progress = fake_db.runs[run_id]["progress"]
    assert fake_db.runs[run_id]["status"] == "running"
    assert progress["done"] == 1 and progress["current"] == "PursuitServiceTest" and progress["total"] == 3

    portal_apex.sync(run_id)
    run = fake_db.runs[run_id]
    assert run["status"] == "failed"
    assert run["summary"] == {"total": 2, "passed": 1, "failed": 1, "skipped": 0, "errors": 0}
    classes, summary = fake_db.coverage[run_id]
    assert summary["percent"] == 75.0 and summary["org_wide"] == 41 and summary["threshold"] == 75
    assert portal_apex.sync(run_id) is False  # finished runs are left alone


def test_all_passing_run_passes_and_empty_run_has_no_tests(lifecycle):
    fake_db, use = lifecycle
    use(FakeService([done_state([result_row(result("one"))])]))
    run_id = portal_apex.start(None, run_local_tests=True)
    portal_apex.sync(run_id)
    assert fake_db.runs[run_id]["status"] == "passed"

    use(FakeService([done_state([])]))
    run_id = portal_apex.start(None, run_local_tests=True)
    portal_apex.sync(run_id)
    assert fake_db.runs[run_id]["status"] == "no_tests"


def test_a_check_that_fails_keeps_the_run_going(lifecycle):
    fake_db, use = lifecycle
    svc = use(FakeService([RUNNING]))
    run_id = portal_apex.start(None, run_local_tests=True)

    def offline(job):
        raise ConnectionError("network down")
    svc.status = offline
    assert portal_apex.sync(run_id)
    assert fake_db.runs[run_id]["status"] == "running"
    assert "network down" in fake_db.runs[run_id]["progress"]["last_error"]


def test_job_never_queued_fails_after_grace_period(lifecycle):
    fake_db, use = lifecycle
    use(FakeService([{"queue": [], "results": [], "done": False, "aborted": False, "running": []}]))
    run_id = portal_apex.start(None, run_local_tests=True)
    fake_db.runs[run_id]["started_at"] -= timedelta(minutes=5)
    portal_apex.sync(run_id)
    assert fake_db.runs[run_id]["status"] == "error"


def test_abort_stops_the_job_and_keeps_finished_results(lifecycle, monkeypatch):
    fake_db, use = lifecycle
    monkeypatch.setattr(portal_apex.time, "sleep", lambda s: None)
    svc = use(FakeService([RUNNING, done_state([result_row(result("one"))], aborted=True)]))
    run_id = portal_apex.start(None, run_local_tests=True)
    out = portal_apex.abort(run_id)
    assert svc.aborted == [JOB]
    assert out["status"] == "aborted"
    assert fake_db.runs[run_id]["summary"]["passed"] == 1


def test_only_apex_runs_can_be_aborted(lifecycle):
    fake_db, _ = lifecycle
    fake_db.runs[1] = {"id": 1, "kind": "pytest", "status": "running"}
    with pytest.raises(portal_apex.ApexError, match="Not an Apex run"):
        portal_apex.abort(1)


def test_a_run_being_checked_is_not_checked_again_at_the_same_time(lifecycle):
    fake_db, use = lifecycle
    use(FakeService([RUNNING]))
    run_id = portal_apex.start(None, run_local_tests=True)
    fake_db.runs[run_id]["claimed"] = True          # another request is mid-check
    assert portal_apex.sync(run_id) is False
    fake_db.runs[run_id]["claimed"] = False
    assert portal_apex.sync(run_id) is True
    assert fake_db.runs[run_id]["claimed"] is False  # released afterwards


def test_check_is_released_even_when_it_fails(lifecycle, monkeypatch):
    fake_db, use = lifecycle
    use(FakeService([RUNNING]))
    run_id = portal_apex.start(None, run_local_tests=True)
    monkeypatch.setattr(portal_apex, "_finish", lambda *a: (_ for _ in ()).throw(RuntimeError("db down")))
    use(FakeService([done_state([])]))
    with pytest.raises(RuntimeError):
        portal_apex.sync(run_id)
    assert fake_db.runs[run_id]["claimed"] is False


def test_abort_keeps_finished_results_when_salesforce_is_slow_to_stop(lifecycle, monkeypatch):
    fake_db, use = lifecycle
    monkeypatch.setattr(portal_apex.time, "sleep", lambda s: None)
    clock = iter(range(0, 10000, 5))
    monkeypatch.setattr(portal_apex.time, "monotonic", lambda: next(clock))
    svc = use(FakeService([RUNNING]))       # Salesforce keeps saying "Processing"
    run_id = portal_apex.start(None, run_local_tests=True)
    out = portal_apex.abort(run_id)
    assert svc.aborted == [JOB]
    assert out["status"] == "aborted"
    assert fake_db.runs[run_id]["summary"]["passed"] == 1   # the method that finished is kept
