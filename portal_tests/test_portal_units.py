"""Unit tests for the portal itself (no Salesforce, no database needed).

Run:  python -m pytest portal_tests -q
"""

import os

import pytest

from backend import catalog, connections, custom_tests, secretbox


# ------------------------------------------------------------ org settings

def test_login_url_is_normalised_to_https_my_domain():
    assert connections.normalise_login_url("acme.my.salesforce.com/") == "https://acme.my.salesforce.com"


@pytest.mark.parametrize("url", [
    "https://evil.example.com",                  # not Salesforce: credentials must never go elsewhere
    "http://acme.my.salesforce.com",             # not https
    "https://login.salesforce.com",              # client credentials need My Domain
    "https://acme.my.salesforce.com.evil.io",    # look-alike host
])
def test_login_url_rejects_non_salesforce_or_generic_hosts(url):
    with pytest.raises(ValueError):
        connections.normalise_login_url(url)


def test_validate_accepts_complete_org_and_fixes_version_prefix():
    clean = connections.validate({
        "name": "QA sandbox", "login_url": "acme--qa.sandbox.my.salesforce.com",
        "api_version": "68.0", "client_id": "3MVG9abcdefghijk", "client_secret": "s3cret-value",
        "environment": "QA",
    })
    assert clean["api_version"] == "v68.0"
    assert clean["environment"] == "qa"
    assert clean["login_url"] == "https://acme--qa.sandbox.my.salesforce.com"


@pytest.mark.parametrize("field, value, message", [
    ("api_version", "latest", "API version"),
    ("client_id", "short", "Client ID"),
    ("client_secret", "", "Client secret"),
    ("name", "x", "Name"),
])
def test_validate_rejects_bad_fields(field, value, message):
    data = {
        "name": "QA", "login_url": "acme.my.salesforce.com", "api_version": "v68.0",
        "client_id": "3MVG9abcdefghijk", "client_secret": "s3cret-value", field: value,
    }
    with pytest.raises(ValueError, match=message):
        connections.validate(data)


def test_partial_update_keeps_secret_when_blank():
    assert "client_secret" not in connections.validate({"name": "Renamed org"}, partial=True)


def test_run_env_maps_org_to_framework_variables():
    env = connections.run_env({
        "client_id": "id", "client_secret": "secret", "login_url": "https://a.my.salesforce.com",
        "api_version": "v68.0", "environment": "uat",
    })
    assert env == {
        "SF_CLIENT_ID": "id", "SF_CLIENT_SECRET": "secret",
        "SF_LOGIN_URL": "https://a.my.salesforce.com", "SF_API_VERSION": "v68.0", "SF_ENV": "uat",
        "SF_ALLOW_PRODUCTION_WRITES": "0",
    }


def test_run_env_passes_the_orgs_production_write_choice():
    env = connections.run_env({
        "client_id": "id", "client_secret": "secret", "login_url": "https://a.my.salesforce.com",
        "api_version": "v68.0", "allow_writes": True,
    })
    assert env["SF_ALLOW_PRODUCTION_WRITES"] == "1"


# --------------------------------------------------------------- secrets

def test_secret_round_trip_and_ciphertext_hides_value(monkeypatch):
    monkeypatch.setenv("SETTINGS_KEY", "unit-test-key")
    token = secretbox.encrypt("consumer-secret-123")
    assert "consumer-secret-123" not in token
    assert secretbox.decrypt(token) == "consumer-secret-123"


def test_secret_from_other_key_is_rejected_clearly(monkeypatch):
    monkeypatch.setenv("SETTINGS_KEY", "key-one")
    monkeypatch.setenv("DATABASE_URL", "postgres://one")
    token = secretbox.encrypt("value")
    monkeypatch.setenv("SETTINGS_KEY", "key-two")
    monkeypatch.setenv("DATABASE_URL", "postgres://two")
    with pytest.raises(secretbox.SecretError, match="enter the client secret again"):
        secretbox.decrypt(token)


# ------------------------------------------------------- test processes

def test_test_processes_never_receive_server_secrets(monkeypatch):
    for name in ("DATABASE_URL", "POSTGRES_PASSWORD", "PGPASSWORD", "AWS_SECRET_ACCESS_KEY",
                 "NEON_AI_GATEWAY_TOKEN", "SETTINGS_KEY", "ADMIN_PASSWORD", "GITHUB_TOKEN",
                 "SF_CLIENT_SECRET", "VERCEL_OIDC_TOKEN"):
        monkeypatch.setenv(name, "secret-value")
    monkeypatch.setenv("UNRELATED_SETTING", "kept")

    env = catalog.child_env({"SF_CLIENT_ID": "chosen-org"})

    leaked = [k for k, v in env.items() if v == "secret-value"]
    assert leaked == []
    assert env["UNRELATED_SETTING"] == "kept"
    assert env["SF_CLIENT_ID"] == "chosen-org"  # the selected org is passed on purpose
    assert "PYTHONPATH" in env


# ----------------------------------------------------- browser-written tests

def test_browser_tests_are_off_by_default(monkeypatch):
    monkeypatch.delenv("ALLOW_BROWSER_TESTS", raising=False)
    assert custom_tests.enabled() is False
    with pytest.raises(PermissionError):
        custom_tests.require_enabled()


def test_analyse_lists_tests_and_reports_syntax_errors():
    info = custom_tests.analyse("def test_a():\n    pass\n\nclass TestB:\n    def test_c(self):\n        pass\n")
    assert info["tests"] == ["test_a", "TestB::test_c"]
    with pytest.raises(ValueError, match="line 1"):
        custom_tests.analyse("def test_x(:\n")


# ------------------------------------------------------------ run scopes

def test_selection_rejects_unknown_marker_and_path_injection():
    with pytest.raises(ValueError):
        catalog.build_selection(modules=[], marker="smoke; rm -rf /", nodeids=[])
    with pytest.raises(ValueError):
        catalog.build_selection(modules=[], marker=None, nodeids=["../../etc/passwd::x"])


def test_pytest_markers_used_by_tests_are_registered():
    with open(os.path.join(os.path.dirname(__file__), "..", "pytest.ini"), encoding="utf-8") as fh:
        ini = fh.read()
    for marker in ("smoke", "regression", "positive", "negative", "integration", "bulk", "security", "metadata"):
        assert f"    {marker}:" in ini


# ------------------------------------------------------------ live progress

def test_progress_reader_counts_finished_tests_and_skips_partial_lines(tmp_path):
    from backend.test_runner import _Progress

    path = tmp_path / "progress.jsonl"
    path.write_text(
        '{"e": "collected", "total": 3}\n'
        '{"e": "start", "id": "t::a"}\n'
        '{"e": "done", "id": "t::a", "o": "passed", "d": 0.5}\n'
        '{"e": "start", "id": "t::b"}\n'
        '{"e": "done", "id": "t::b", "o": "fai',          # still being written
        encoding="utf-8",
    )
    progress = _Progress(path)
    assert progress.read() is True
    snap = progress.snapshot()
    assert snap["total"] == 3 and snap["done"] == 1
    assert snap["current"] == "t::b"
    assert snap["counts"]["passed"] == 1

    with open(path, "a", encoding="utf-8") as fh:
        fh.write('led", "d": 1.2}\n')
    progress.read()
    snap = progress.snapshot()
    assert snap["done"] == 2 and snap["counts"]["failed"] == 1 and snap["current"] is None
    assert snap["results"][-1] == ["t::b", "failed", 1.2]


def test_failure_messages_lose_terminal_colour_codes():
    from backend.pytest_portal_plugin import _plain

    assert _plain("\x1b[0m\x1b[33mContacted\x1b[39;49;00m == ['New']") == "Contacted == ['New']"
