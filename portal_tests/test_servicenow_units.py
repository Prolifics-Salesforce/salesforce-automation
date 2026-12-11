"""Unit tests for the ServiceNow side of the portal: instance settings, the
production guard, the test catalog per platform, runs and imported results
(no instance, no database).

Run:  python -m pytest portal_tests -q
"""

import pytest

from backend import catalog, imports, sn_instances, worker


# ------------------------------------------------------------ instances

GOOD = {"name": "Dev instance", "instance_url": "https://dev12345.service-now.com",
        "api_user": "admin", "api_password": "pw-123456"}


@pytest.mark.parametrize("url, expected", [
    ("dev1.service-now.com", "https://dev1.service-now.com"),
    ("https://acme.service-now.com/", "https://acme.service-now.com"),
    ("https://ACME.service-now.com/now/nav/ui", "https://acme.service-now.com"),
    ("https://gov.servicenowservices.com", "https://gov.servicenowservices.com"),
])
def test_instance_urls_are_normalised(url, expected):
    assert sn_instances.normalise_url(url) == expected


@pytest.mark.parametrize("url", [
    "http://dev1.service-now.com",            # not https
    "https://service-now.com.evil.example",   # not a ServiceNow host
    "https://evil.example/dev1.service-now.com",
    "https://user@dev1.service-now.com",
    "",
])
def test_only_servicenow_hosts_are_accepted(url):
    with pytest.raises(ValueError):
        sn_instances.normalise_url(url)


def test_a_new_instance_needs_name_url_user_and_password():
    assert sn_instances.validate(GOOD)["instance_url"] == GOOD["instance_url"]
    for missing in ("name", "instance_url", "api_user", "api_password"):
        with pytest.raises(ValueError):
            sn_instances.validate({k: v for k, v in GOOD.items() if k != missing})


def test_an_edit_may_leave_the_passwords_out():
    out = sn_instances.validate({"name": "Renamed"}, partial=True)
    assert out == {"name": "Renamed"}


def test_atf_suite_id_must_look_like_a_sys_id():
    assert sn_instances.validate({**GOOD, "atf_suite_id": "A" * 32})["atf_suite_id"] == "a" * 32
    with pytest.raises(ValueError):
        sn_instances.validate({**GOOD, "atf_suite_id": "not-a-sys-id"})


@pytest.mark.parametrize("row, production", [
    ({"instance_url": "https://dev12345.service-now.com", "is_production": None}, False),   # developer instance
    ({"instance_url": "https://acme.service-now.com", "is_production": None}, True),        # unknown: be careful
    ({"instance_url": "https://acme.service-now.com", "is_production": False}, False),      # checked: not production
    ({"instance_url": "https://dev1.service-now.com", "is_production": True}, False),       # developer: never production
    ({"instance_url": "https://acme.service-now.com", "is_production": True}, True),
])
def test_unknown_instances_count_as_production(row, production):
    assert sn_instances._effective_production(row) is production


def creds(**kw):
    base = {"instance_url": "https://acme.service-now.com", "api_user": "api", "api_password": "pw",
            "ui_user": None, "ui_password": None, "atf_suite_id": None, "environment": None,
            "production": False, "allow_writes": False}
    return {**base, **kw}


def test_production_blocks_writes_unless_allowed():
    assert sn_instances.run_env(creds(production=True))["SN_BLOCK_WRITES"] == "1"
    assert sn_instances.run_env(creds(production=True, allow_writes=True))["SN_BLOCK_WRITES"] == "0"
    assert sn_instances.run_env(creds())["SN_BLOCK_WRITES"] == "0"


def test_run_env_carries_only_what_is_set():
    env = sn_instances.run_env(creds(ui_user="ui", ui_password="uipw", atf_suite_id="a" * 32))
    assert env["SN_INSTANCE"] == "https://acme.service-now.com"
    assert env["SN_UI_USER"] == "ui" and env["SN_UI_PASSWORD"] == "uipw" and env["SN_ATF_SUITE_SYS_ID"] == "a" * 32
    assert "SN_UI_USER" not in sn_instances.run_env(creds())


def test_server_servicenow_secrets_never_reach_test_processes(monkeypatch):
    monkeypatch.setenv("SN_PASSWORD", "server-secret")
    env = catalog.child_env({"SN_PASSWORD": "run-password"})
    assert env["SN_PASSWORD"] == "run-password"
    assert "SN_PASSWORD" not in catalog.child_env()


def test_public_view_never_contains_passwords():
    row = {"id": 1, "name": "Dev", "instance_url": "https://dev1.service-now.com", "api_user": "admin",
           "ui_user": None, "ui_password_enc": "x", "api_password_enc": "y", "atf_suite_id": None,
           "environment": None, "is_default": True, "allow_writes": False, "is_production": None,
           "instance_name": None, "last_check_at": None, "last_check_ok": None, "last_check_message": None,
           "updated_at": None}
    public = sn_instances._public(row)
    assert not any("password" in k and k != "has_ui_password" for k in public)
    assert public["has_ui_password"] is True and public["developer_instance"] is True


# ------------------------------------------------------------ catalog

def test_each_platform_has_its_own_catalog():
    sf = catalog.collect(platform="salesforce")
    sn = catalog.collect(platform="servicenow")
    assert sf["tests"] and sn["tests"]
    assert not sn["collection_error"]
    assert {t["platform"] for t in sn["tests"]} == {"servicenow"}
    assert {m["key"] for m in sn["modules"]} >= {"incident", "navigation", "atf"}
    assert all(t["nodeid"].startswith("tests/") for t in sn["tests"])


def test_selections_only_accept_tests_of_their_platform():
    sf_id = catalog.collect(platform="salesforce")["tests"][0]["nodeid"]
    with pytest.raises(ValueError):
        catalog.build_selection(nodeids=[sf_id], platform="servicenow")
    _, label, _ = catalog.build_selection(platform="servicenow")
    assert label == "ServiceNow full suite"


def test_unknown_platform_is_refused():
    with pytest.raises(ValueError):
        catalog.platform_of("jira")


# ------------------------------------------------------------ runs

def test_worker_picks_the_platform_of_a_run():
    assert worker._platform({"selection": {"platform": "servicenow"}}) == "servicenow"
    assert worker._platform({"selection": {}}) == "salesforce"
    assert worker._platform({"selection": None}) == "salesforce"


def test_worker_uses_the_instance_for_servicenow_runs(monkeypatch):
    monkeypatch.setattr(sn_instances, "resolve", lambda ref: creds(production=True))
    env = worker._run_env({"selection": {"platform": "servicenow", "connection_id": "3"}})
    assert env["SN_INSTANCE"] == "https://acme.service-now.com" and env["SN_BLOCK_WRITES"] == "1"


JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="2">
  <testcase classname="tests.incident.test_incident_ui" name="test_create_incident" time="12.5"/>
  <testcase classname="tests.navigation.test_navigation_ui" name="test_login" time="3.1">
    <failure message="instance is asleep">trace</failure>
  </testcase>
</testsuite></testsuites>"""


def test_imported_screen_tests_match_catalog_ids():
    tests = imports.parse_junit(JUNIT)
    assert tests[0]["nodeid"] == "tests/incident/test_incident_ui.py::test_create_incident"
    assert tests[0]["module"] == "incident"
    assert tests[1]["outcome"] == "failed"
    catalog_files = {t["nodeid"].split("::")[0] for t in catalog.collect(platform="servicenow")["tests"]}
    assert {t["file"] for t in tests} <= catalog_files


def test_servicenow_screen_results_can_be_imported():
    assert "sn_ui" in imports.KINDS
