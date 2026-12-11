"""Apex testing: running the org's Apex tests and reading results and coverage.

These drive the same ApexTestService the portal uses, against the real org:
list the test classes, run one and check every method is reported the way
Salesforce recorded it, read its code coverage, run chosen methods only,
abort a run, and refuse bad input. On a Developer Edition org or sandbox a
temporary test class with a failing method checks how failures are shown;
it is deleted afterwards (Salesforce does not allow that on production).

Apex tests roll back everything they do, so running them changes no data.
"""

import pytest

from framework.services.apex_test_service import (
    FINAL_STATUSES, OPEN_STATUSES, ApexError, ApexTestService, nodeid,
)

pytestmark = pytest.mark.apex

OUTCOMES = {"passed", "failed", "error", "skipped"}


@pytest.fixture(scope="module")
def apex(sf_client):
    return ApexTestService(sf_client)


@pytest.fixture(scope="module")
def test_classes(apex):
    classes = [c for c in apex.classes()["test_classes"] if c["valid"] and c["methods"]]
    if not classes:
        pytest.skip("This org has no Apex test classes of its own")
    return classes


@pytest.fixture(scope="module")
def finished_run(apex, test_classes):
    """One test class, run to the end once for the tests that inspect a run."""
    cls = max(test_classes, key=lambda c: len(c["methods"]))
    job = apex.start(tests=[{"class_id": cls["id"]}])
    state = apex.wait(job, timeout=200, poll=2)
    return {"class": cls, "job": job, "state": state}


@pytest.mark.smoke
def test_test_user_may_run_apex_tests(apex):
    """The integration user has Author Apex, which running Apex tests needs."""
    assert apex.can_run_tests() is True, (
        "Give the integration user the 'Author Apex' permission (through a permission set)"
    )


@pytest.mark.smoke
def test_test_classes_and_methods_are_listed(apex, test_classes):
    """Test classes are found with their test methods; @TestSetup methods are not tests."""
    for cls in test_classes:
        assert cls["id"].startswith("01p")
        assert cls["methods"], f"{cls['name']} lists no test methods"
        assert not set(cls["methods"]) & set(cls["setup_methods"])
    listed = {c["name"] for c in apex.classes()["code_classes"]}
    assert not listed & {c["name"] for c in test_classes}, "a class cannot be both test and code"


@pytest.mark.regression
def test_running_a_class_reports_every_method(apex, sf_client, finished_run):
    """Every test method of the class comes back once, with a known outcome."""
    cls, state = finished_run["class"], finished_run["state"]
    assert state["done"] and not state["aborted"]
    assert [q["status"] for q in state["queue"]] == ["Completed"]

    reported = [r["name"] for r in state["results"]]
    assert sorted(reported) == sorted(cls["methods"]), "each method exactly once, setup methods excluded"
    for r in state["results"]:
        assert r["outcome"] in OUTCOMES
        assert r["nodeid"] == nodeid(cls["name"], r["name"])
        assert r["duration_s"] >= 0
        if r["outcome"] in ("failed", "error"):
            assert r["message"], f"{r['name']} failed without a message"


@pytest.mark.regression
def test_results_match_what_salesforce_recorded(apex, sf_client, finished_run):
    """Pass / fail counts agree with Salesforce's own record of the run."""
    summary = apex.tooling_query(
        "SELECT Status, MethodsCompleted, MethodsFailed FROM ApexTestRunResult "
        f"WHERE AsyncApexJobId = '{finished_run['job']}'"
    )[0]
    results = finished_run["state"]["results"]
    failed = sum(1 for r in results if r["outcome"] in ("failed", "error"))
    assert summary["Status"] == "Completed"
    assert summary["MethodsCompleted"] == len(results)
    assert summary["MethodsFailed"] == failed


@pytest.mark.regression
def test_run_coverage_is_reported_per_class(apex, finished_run):
    """Coverage of the run: per class / trigger, consistent line counts."""
    coverage = apex.coverage([finished_run["class"]["id"]])
    if not coverage:
        pytest.skip(f"{finished_run['class']['name']} covers no Apex code of this org")
    for c in coverage:
        total = c["covered"] + c["uncovered"]
        assert total > 0 and 0 <= c["percent"] <= 100
        assert c["percent"] == round(100 * c["covered"] / total, 1)
        assert c["type"] in ("class", "trigger")
        if c["uncovered_lines"]:
            assert len(c["uncovered_lines"]) == c["uncovered"]
            assert c["uncovered_lines"] == sorted(set(c["uncovered_lines"]))


@pytest.mark.regression
def test_org_wide_coverage_is_a_percentage(apex):
    value = apex.org_wide_coverage()
    assert value is None or 0 <= value <= 100


@pytest.mark.regression
def test_running_chosen_methods_only(apex, test_classes):
    """Choosing methods runs just those methods."""
    cls = max(test_classes, key=lambda c: len(c["methods"]))
    chosen = cls["methods"][:1]
    state = apex.wait(apex.start(tests=[{"class_id": cls["id"], "methods": chosen}]), timeout=200, poll=2)
    assert [r["name"] for r in state["results"]] == chosen


@pytest.mark.regression
def test_abort_stops_unfinished_classes(apex, test_classes):
    """Aborting leaves no class queued or running."""
    job = apex.start(tests=[{"class_id": c["id"]} for c in test_classes[:3]])
    apex.abort(job)
    state = apex.wait(job, timeout=60, poll=2)
    statuses = [q["status"] for q in state["queue"]]
    assert statuses and all(s in FINAL_STATUSES for s in statuses)
    assert not any(s in OPEN_STATUSES for s in statuses)


@pytest.mark.negative
def test_unknown_test_class_is_refused(apex):
    with pytest.raises(ApexError, match="doesn't exist|does not exist"):
        apex.start(tests=[{"class_id": "01p000000000000AAA"}])


@pytest.mark.negative
@pytest.mark.parametrize("bad", ["", "not-an-id", "001000000000000AAA", "01p000' OR Name != '"])
def test_malformed_ids_are_refused_before_calling_salesforce(apex, bad):
    with pytest.raises(ApexError, match="valid Salesforce id"):
        apex.start(tests=[{"class_id": bad}])


@pytest.mark.negative
def test_nothing_chosen_is_refused(apex):
    with pytest.raises(ApexError, match="at least one"):
        apex.start(tests=[])


FAILING_CLASS = """@IsTest
private class {name} {{
    @TestSetup static void setup() {{ insert new Account(Name = 'TestHub Apex setup'); }}
    @IsTest static void passes() {{ System.assertEquals(1, [SELECT count() FROM Account WHERE Name = 'TestHub Apex setup']); }}
    @IsTest static void fails() {{ System.assertEquals('expected', 'actual', 'deliberate failure'); }}
}}"""


@pytest.mark.regression
def test_failures_are_reported_with_message_and_line(apex, sf_client, tag):
    """A failing Apex test shows Salesforce's message and where it failed;
    the passing method and the @TestSetup method are handled correctly."""
    if apex.org()["is_production"]:
        pytest.skip("Production org: Salesforce only accepts new Apex classes there through a "
                    "deployment, so the failure path is checked on Developer Edition orgs and sandboxes")
    name = f"TestHubTmp{tag}Test"
    response = sf_client.post(f"{apex.tooling}/sobjects/ApexClass",
                              {"Name": name, "Body": FAILING_CLASS.format(name=name)})
    assert response.status_code == 201, response.text
    class_id = response.json()["id"]
    try:
        state = apex.wait(apex.start(tests=[{"class_id": class_id}]), timeout=200, poll=2)
        by_name = {r["name"]: r for r in state["results"]}
        assert set(by_name) == {"passes", "fails"}, "setup is not a test; both methods reported"
        assert by_name["passes"]["outcome"] == "passed"
        failed = by_name["fails"]
        assert failed["outcome"] == "failed"
        assert "deliberate failure" in failed["message"]
        assert f"Class.{name}.fails: line 5" in failed["details"]
    finally:
        sf_client.delete(f"{apex.tooling}/sobjects/ApexClass/{class_id}")
        left = apex.tooling_query(f"SELECT Id FROM ApexClass WHERE Name = '{name}'")
        assert not left, f"temporary class {name} was not deleted"
