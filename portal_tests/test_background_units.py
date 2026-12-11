"""Unit tests for work done in the background: batched API runs, schedules,
alerts and the deploy check (no org, no database).

Run:  python -m pytest portal_tests -q
"""

import io
import zipfile
from datetime import datetime, timezone

import pytest

from backend import alerts, deploycheck, schedules, worker


# ------------------------------------------------------------ batching

def ids(file, n):
    return [f"tests/api/{file}.py::test_{i}" for i in range(n)]


def test_whole_files_are_grouped_up_to_the_target():
    nodeids = ids("a", 5) + ids("b", 5) + ids("c", 5)
    durations = {n: 10 for n in nodeids}                       # 50 s per file
    assert worker.make_batches(nodeids, durations, target_s=100) == [nodeids[:10], nodeids[10:]]
    assert worker.make_batches(nodeids, durations, target_s=60) == [nodeids[:5], nodeids[5:10], nodeids[10:]]


def test_a_file_longer_than_a_batch_is_split_by_test():
    nodeids = ids("slow", 6)
    batches = worker.make_batches(nodeids, {n: 50 for n in nodeids}, target_s=120)
    assert [len(b) for b in batches] == [2, 2, 2]
    assert sum(batches, []) == nodeids                        # nothing lost, order kept


def test_unknown_durations_use_the_default_estimate():
    nodeids = ids("new", 40)
    batches = worker.make_batches(nodeids, {}, target_s=worker.DEFAULT_TEST_S * 10)
    assert all(len(b) <= 10 for b in batches) and sum(batches, []) == nodeids


def test_plan_picks_modules_ids_and_markers():
    tests = [{"nodeid": "a::1", "module": "lead", "markers": ["smoke"]},
             {"nodeid": "a::2", "module": "lead", "markers": []},
             {"nodeid": "b::1", "module": "case", "markers": ["smoke"]}]
    assert worker.plan_nodeids(tests) == ["a::1", "a::2", "b::1"]
    assert worker.plan_nodeids(tests, modules=["lead"]) == ["a::1", "a::2"]
    assert worker.plan_nodeids(tests, nodeids=["b::1"]) == ["b::1"]
    assert worker.plan_nodeids(tests, marker="smoke") == ["a::1", "b::1"]


def result(status, done=(), current=None):
    return {"status": status, "current": current, "output": "", "errors": None,
            "tests": [{"nodeid": n, "outcome": "passed"} for n in done]}


def test_tests_cut_off_by_a_timeout_run_again_in_the_next_batch():
    plan = worker.new_plan(["f::a", "f::b", "f::c"])
    batch = plan["batches"][0]
    worker._after_batch(1, plan, {}, batch, result("timeout", done=["f::a"], current="f::b"))
    assert plan["batches"][plan["next"]] == ["f::b", "f::c"]
    assert plan["kills"] == {"f::b": 1}


def test_a_test_that_hangs_twice_is_reported_instead_of_retried_forever():
    plan = worker.new_plan(["f::a", "f::b"])
    plan["kills"] = {"f::a": 1}
    r = result("timeout", current="f::a")
    worker._after_batch(1, plan, {}, plan["batches"][0], r)
    assert plan["batches"][plan["next"]] == ["f::b"]
    [hung] = r["tests"]
    assert hung["nodeid"] == "f::a" and hung["outcome"] == "error" and "twice" in hung["message"]


def test_progress_adds_this_batch_to_earlier_ones():
    plan = worker.new_plan(["f::a", "f::b", "g::a"])
    base = {"results": [["f::a", "passed", 1.0]]}
    out = worker._merge_progress(base, {"results": [["f::b", "failed", 2.0]], "current": "g::a"}, plan)
    assert out["done"] == 2 and out["total"] == 3 and out["current"] == "g::a"
    assert out["counts"] == {"passed": 1, "failed": 1, "skipped": 0, "error": 0}


class DriveDB:
    """backend.db as seen by worker.drive()."""

    def __init__(self, plan):
        self.row = {"id": 1, "plan": plan, "progress": None, "selection": {}}
        self.status, self.saved, self.finished, self.claimed = "running", [], None, False

    def claim_run(self, run_id, lease):
        if self.claimed or self.status != "running":
            return None
        self.claimed = True
        return dict(self.row)

    def release_run(self, run_id):
        self.claimed = False

    def run_status(self, run_id):
        return self.status

    def update_progress(self, run_id, progress):
        pass

    def save_batch(self, run_id, tests, output, errors, plan, progress):
        self.saved.append([t["nodeid"] for t in tests])
        self.row["plan"] = plan

    def finish_batched_run(self, run_id, status=None):
        self.finished = status or "decided"
        self.status = "passed"


@pytest.fixture
def driving(monkeypatch):
    def setup(nodeids, durations=None, runner=None):
        fake = DriveDB(worker.new_plan(nodeids, durations))
        monkeypatch.setattr(worker, "db", fake)
        monkeypatch.setattr(worker, "_run_env", lambda row: {})
        monkeypatch.setattr(worker, "_after_finish", lambda run_id: None)
        monkeypatch.setattr(worker, "run_tests", runner or (lambda batch, **kw: result("passed", done=batch)))
        return fake
    return setup


def test_a_run_is_worked_batch_by_batch_and_finished(driving):
    nodeids = ids("a", 3) + ids("b", 3)
    fake = driving(nodeids, {n: 30 for n in nodeids})
    assert worker.drive(1, budget_s=10_000) == "finished"
    assert fake.saved == [nodeids[:3], nodeids[3:]]
    assert fake.finished == "decided" and fake.claimed is False


def test_a_run_hands_over_when_its_time_is_up(driving, monkeypatch):
    nodeids = ids("a", 3) + ids("b", 3)
    fake = driving(nodeids, {n: 30 for n in nodeids})
    clock = iter([0, 0, 200, 200, 200])
    monkeypatch.setattr(worker.time, "monotonic", lambda: next(clock, 200))
    assert worker.drive(1, budget_s=250) == "continue"
    assert fake.saved == [nodeids[:3]] and fake.finished is None
    assert fake.row["plan"]["next"] == 1 and fake.claimed is False


def test_a_run_held_by_another_worker_is_left_alone(driving):
    fake = driving(ids("a", 2))
    fake.claimed = True
    assert worker.drive(1) == "busy" and fake.saved == []


def test_a_stopped_run_is_not_continued(driving):
    fake = driving(ids("a", 2))
    fake.status = "aborted"
    worker.drive(1)
    assert fake.saved == []


def test_a_crashing_batch_closes_the_run_instead_of_losing_it(driving):
    def boom(batch, **kw):
        raise PermissionError("file in use")
    fake = driving(ids("a", 2), runner=boom)
    assert worker.drive(1) == "finished" and fake.finished == "error" and fake.claimed is False


def test_an_aborted_batch_keeps_what_finished(driving):
    nodeids = ids("a", 4)
    fake = driving(nodeids, runner=lambda batch, **kw: result("aborted", done=batch[:2]))
    fake.status = "running"
    assert worker.drive(1, budget_s=10_000) == "finished"
    assert fake.saved == [nodeids[:2]] and fake.finished == "decided"


def test_a_bad_org_ends_the_run_with_an_error(driving, monkeypatch):
    fake = driving(ids("a", 2))
    monkeypatch.setattr(worker, "_run_env", lambda row: (_ for _ in ()).throw(KeyError("org deleted")))
    assert worker.drive(1) == "finished" and fake.finished == "error"


def test_work_tokens_are_per_run(monkeypatch):
    monkeypatch.setattr(worker.appsettings, "server_secret", lambda: "s3cret")
    assert worker.valid_work_token(5, worker.work_token(5))
    assert not worker.valid_work_token(6, worker.work_token(5))
    assert not worker.valid_work_token(5, "") and not worker.valid_work_token(5, None)


# ------------------------------------------------------------ schedules

UTC = timezone.utc


@pytest.mark.parametrize("freq,after,expected", [
    ({"type": "hourly", "every": 1, "minute": 15}, "2026-12-11T10:20", "2026-12-11T11:15"),
    ({"type": "hourly", "every": 1, "minute": 15}, "2026-12-11T10:10", "2026-12-11T10:15"),
    ({"type": "hourly", "every": 6, "minute": 0}, "2026-12-11T07:00", "2026-12-11T12:00"),
    ({"type": "daily", "time": "02:30", "days": list(range(7))}, "2026-12-11T03:00", "2026-12-12T02:30"),
    # Friday 11 Dec, weekdays only: next is Monday 14 Dec
    ({"type": "daily", "time": "02:30", "days": [0, 1, 2, 3, 4]}, "2026-12-11T03:00", "2026-12-14T02:30"),
])
def test_next_run_in_utc(freq, after, expected):
    got = schedules.next_run(freq, "UTC", datetime.fromisoformat(after).replace(tzinfo=UTC))
    assert got == datetime.fromisoformat(expected).replace(tzinfo=UTC)


def test_next_run_follows_the_schedule_time_zone():
    freq = {"type": "daily", "time": "09:00", "days": list(range(7))}
    got = schedules.next_run(freq, "Asia/Kolkata", datetime(2026, 12, 11, 0, 0, tzinfo=UTC))
    assert got == datetime(2026, 12, 11, 3, 30, tzinfo=UTC)   # 09:00 IST


@pytest.mark.parametrize("freq", [
    None, {"type": "weekly"}, {"type": "hourly", "every": 13}, {"type": "hourly", "minute": 60},
    {"type": "daily", "time": "25:00"}, {"type": "daily", "time": "nine"}, {"type": "daily", "time": "09:00", "days": [7]},
])
def test_bad_frequencies_are_refused(freq):
    with pytest.raises(ValueError):
        schedules.validate_frequency(freq)


def test_unknown_time_zone_is_refused():
    with pytest.raises(ValueError, match="time zone"):
        schedules.next_run({"type": "hourly", "every": 1, "minute": 0}, "Mars/Olympus")


def test_schedules_describe_themselves():
    assert schedules.describe({"type": "hourly", "every": 1, "minute": 5}) == "every hour at :05"
    assert schedules.describe({"type": "daily", "time": "02:30", "days": [0, 1, 2, 3, 4]}) == "weekdays at 02:30"
    assert schedules.describe({"type": "daily", "time": "02:30", "days": [5, 6]}) == "Sat, Sun at 02:30"


# ------------------------------------------------------------ alerts

@pytest.mark.parametrize("url,ok", [
    ("https://hooks.slack.com/services/T0/B0/x", True),
    ("https://acme.webhook.office.com/webhookb2/x", True),
    ("https://prod-12.westus.logic.azure.com/workflows/x", True),
    ("http://hooks.slack.com/services/x", False),           # not https
    ("https://hooks.slack.com.evil.example/x", False),
    ("https://evil.example/?hooks.slack.com", False),
    ("https://webhook.office.com.evil.example/x", False),
    ("", False),
])
def test_only_slack_and_teams_addresses_are_accepted(url, ok):
    if ok:
        assert alerts.validate_webhook(url) == url
    else:
        with pytest.raises(ValueError):
            alerts.validate_webhook(url)


def test_channel_is_detected_from_the_address():
    assert alerts.channel("https://hooks.slack.com/services/x") == "slack"
    assert alerts.channel("https://acme.webhook.office.com/x") == "teams"


CFG = dict(alerts.DEFAULTS)


def run(status, trigger="Schedule: nightly"):
    return {"id": 7, "status": status, "trigger": trigger, "kind": "pytest", "scope_label": "All tests",
            "passed": 10, "failed": 1, "errors_count": 0, "skipped": 0, "errors": None}


def failure(known):
    return {"name": "test_x", "message": "AssertionError: boom", "known": known}


def test_new_failures_alert():
    kind, unknown = alerts.decide(run("failed"), [failure(False), failure(True)], "passed", CFG)
    assert kind == "failure" and len(unknown) == 1


def test_known_issues_alone_do_not_alert():
    assert alerts.decide(run("failed"), [failure(True)], "failed", CFG) == (None, [])


def test_runs_started_by_hand_do_not_alert_by_default():
    assert alerts.decide(run("failed", trigger="Portal"), [failure(False)], None, CFG)[0] is None
    assert alerts.decide(run("failed", trigger="Portal"), [failure(False)], None, {**CFG, "scope": "all"})[0] == "failure"


def test_ci_runs_alert():
    assert alerts.decide(run("error", trigger="API token: GitHub"), [], None, CFG)[0] == "failure"


def test_recovery_and_success():
    assert alerts.decide(run("passed"), [], "failed", CFG)[0] == "recovery"
    assert alerts.decide(run("passed"), [], "passed", CFG)[0] is None
    assert alerts.decide(run("passed"), [], "passed", {**CFG, "on_success": True})[0] == "success"


def test_messages_for_slack_and_teams(monkeypatch):
    monkeypatch.setattr(alerts, "_portal_url", lambda: "https://portal.example")
    msg = alerts.message(run("failed"), "failure", [failure(False)], 1)
    assert msg["title"] == "Run #7 failed: All tests" and msg["link"] == "https://portal.example/runs/7"
    assert ("Known issues", "1 failure(s) already marked as known") in msg["facts"]
    slack = alerts._slack(msg)["text"]
    assert "*Run #7 failed" in slack and "<https://portal.example/runs/7|Open the run>" in slack
    card = alerts._teams(msg)["attachments"][0]["content"]
    assert card["type"] == "AdaptiveCard" and card["actions"][0]["url"] == "https://portal.example/runs/7"
    assert card["body"][0]["color"] == "Attention"


# ------------------------------------------------------------ deploy check

def test_package_holds_classes_triggers_and_a_manifest():
    pkg = deploycheck.build_package(
        [{"Name": "Svc", "Body": "public class Svc {}", "ApiVersion": 62.0}],
        [{"Name": "LeadTrigger", "Body": "trigger LeadTrigger on Lead (after insert) {}", "ApiVersion": 66.0}],
        "v66.0",
    )
    z = zipfile.ZipFile(io.BytesIO(pkg))
    names = set(z.namelist())
    assert {"src/package.xml", "src/classes/Svc.cls", "src/classes/Svc.cls-meta.xml",
            "src/triggers/LeadTrigger.trigger", "src/triggers/LeadTrigger.trigger-meta.xml"} <= names
    manifest = z.read("src/package.xml").decode()
    assert "<members>Svc</members><name>ApexClass</name>" in manifest
    assert "<members>LeadTrigger</members><name>ApexTrigger</name>" in manifest
    assert "<version>66.0</version>" in manifest
    assert "<apiVersion>62.0</apiVersion>" in z.read("src/classes/Svc.cls-meta.xml").decode()


DEPLOY_RESULT = {
    "status": "Failed", "numberTestsTotal": 3, "numberTestsCompleted": 2, "numberTestErrors": 1,
    "details": {
        "componentFailures": {"componentType": "ApexClass", "fullName": "Broken", "problem": "Variable does not exist: x",
                              "lineNumber": "4"},
        "runTestResult": {
            "successes": [{"name": "SvcTest", "methodName": "a", "time": "120"}],
            "failures": {"name": "SvcTest", "methodName": "b", "message": "Assertion Failed", "stackTrace": "line 9",
                         "time": "40"},
            "codeCoverageWarnings": [{"name": "LeadTrigger", "message": "0% coverage"}],
            "codeCoverage": [{"name": "Svc", "type": "Class", "numLocations": "4", "numLocationsNotCovered": "1",
                              "locationsNotCovered": {"line": "7"}}],
        },
    },
}


def test_deploy_results_become_tests_and_coverage():
    tests, coverage, problems, progress = deploycheck.interpret(DEPLOY_RESULT)
    by = {t["nodeid"]: t for t in tests}
    assert by["apex/SvcTest::a"]["outcome"] == "passed" and by["apex/SvcTest::a"]["duration_s"] == 0.12
    assert by["apex/SvcTest::b"]["outcome"] == "failed" and "line 9" in by["apex/SvcTest::b"]["details"]
    assert by["deploy/compile::Broken"]["outcome"] == "error"
    assert by["deploy/coverage::LeadTrigger"]["outcome"] == "failed"
    assert coverage == [{"name": "Svc", "type": "class", "covered": 3, "uncovered": 1, "percent": 75.0,
                         "uncovered_lines": [7], "covered_by": []}]
    assert any("line 4" in p for p in problems)
    assert progress["total"] == 3 and progress["done"] == 3


def test_a_successful_deploy_check_has_no_problems():
    ok = {"status": "Succeeded", "details": {"runTestResult": {"successes": {"name": "T", "methodName": "m"}}}}
    tests, coverage, problems, _ = deploycheck.interpret(ok)
    assert [t["outcome"] for t in tests] == ["passed"] and problems == [] and coverage == []


def test_deploy_check_refuses_unknown_test_levels():
    with pytest.raises(deploycheck.ApexError, match="Test level"):
        deploycheck.start(test_level="RunEverything")


# ------------------------------------------------------- imported results

from backend import imports as imports_mod

JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="4">
<testcase classname="tests.ui.test_lead_screens" name="test_new_lead_form" time="3.5"/>
<testcase classname="tests.ui.test_lead_screens" name="test_convert_button" time="2.0">
  <failure message="Convert button missing">Traceback ...</failure></testcase>
<testcase classname="tests.ui.test_home" name="test_home_loads" time="1"><skipped message="no web scope"/></testcase>
<testcase classname="tests.ui.test_home" name="test_errors" time="0.1"><error message="boom"/></testcase>
</testsuite></testsuites>"""


def test_junit_is_parsed_into_results():
    tests = imports_mod.parse_junit(JUNIT)
    assert [t["outcome"] for t in tests] == ["passed", "failed", "skipped", "error"]
    assert tests[0]["nodeid"] == "tests/ui/test_lead_screens.py::test_new_lead_form"
    assert tests[0]["module"] == "ui" and tests[0]["file"] == "tests/ui/test_lead_screens.py"
    assert tests[1]["message"] == "Convert button missing" and tests[1]["details"] == "Traceback ..."
    status, counts = imports_mod.summarise(tests)
    assert status == "failed" and counts == {"passed": 1, "failed": 1, "skipped": 1, "error": 1}


@pytest.mark.parametrize("bad", [
    "not xml", "<testsuite/>",
    '<!DOCTYPE x [<!ENTITY a "aaa">]><testsuite><testcase name="&a;"/></testsuite>',
])
def test_bad_reports_are_refused(bad):
    with pytest.raises(imports_mod.BadReport):
        imports_mod.parse_junit(bad)


def test_imported_run_is_stored_finished(monkeypatch):
    stored = {}
    monkeypatch.setattr(imports_mod.db, "insert_finished_run",
                        lambda label, sel, trig, conn, kind, by, run: stored.update(label=label, kind=kind, run=run) or 7)
    monkeypatch.setattr("backend.alerts.run_finished", lambda run_id: stored.setdefault("alerted", run_id))
    run_id = imports_mod.import_run(JUNIT, label="Screen tests · nightly", ci_url="https://github.com/x/y/actions/runs/1")
    assert run_id == 7 and stored["alerted"] == 7 and stored["kind"] == "ui"
    assert stored["run"]["status"] == "failed" and stored["run"]["summary"]["total"] == 4
    with pytest.raises(imports_mod.BadReport):
        imports_mod.import_run(JUNIT, kind="pytest")


# ------------------------------------------------------- test loading

from backend import catalog as catalog_mod

COLLECT_OUT = """tests/api/a/test_a.py::test_one
tests/api/b/test_b.py::test_two
==================================== ERRORS ====================================
____________ ERROR collecting tests/api/security/test_access.py ____________
FileNotFoundError: config/access.yaml
=========================== short test summary info ============================
ERROR tests/api/security/test_access.py - FileNotFoundError
2 tests collected, 1 error in 0.2s
"""


def test_load_errors_show_the_error_not_the_test_list():
    shown = catalog_mod.collection_problem(COLLECT_OUT, "")
    assert shown.startswith("===") and "FileNotFoundError" in shown
    assert "test_a.py::test_one" not in shown


def test_load_errors_without_an_errors_section_keep_error_lines():
    shown = catalog_mod.collection_problem("tests/x.py::t\nImportError: no module y\n", "warning on stderr")
    assert "ImportError" in shown and "tests/x.py::t" not in shown and "warning on stderr" in shown


def test_test_processes_know_the_project_folder():
    assert catalog_mod.child_env()["PORTAL_PROJECT_ROOT"] == str(catalog_mod.PROJECT_ROOT)


def test_repository_source_serves_only_catalogued_test_files(monkeypatch):
    monkeypatch.setattr(catalog_mod, "collect", lambda force=False: {"tests": [
        {"file": "tests/api/lead/test_lead_crud.py", "custom_id": None},
        {"file": "tests/api/metadata/test_mine.py", "custom_id": 9},
    ]})
    src = catalog_mod.repository_source("tests/api/lead/test_lead_crud.py")
    assert (src["module"], src["filename"]) == ("lead", "test_lead_crud.py") and "def test_" in src["content"]
    for bad in ("tests/api/metadata/test_mine.py", "backend/main.py", "tests/../.env", "tests/api/lead/../../../.env"):
        with pytest.raises(ValueError):
            catalog_mod.repository_source(bad)
