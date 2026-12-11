"""Screen tests: the org's Lightning pages in a real browser (Playwright).

Signs in without a password: the integration user's API session is turned
into a browser session through Salesforce's single-access UI bridge
(/services/oauth2/singleaccess). That needs the "web" OAuth scope on the
connected app; without it every test is skipped with the fix.

Runs in CI (.github/workflows/ci.yml, job "screen-tests"), not on the
portal's server; the results are sent to the portal with
scripts/ci_run.py --import-junit. Locally:

    pip install -r requirements-ui.txt && playwright install chromium
    pytest ui_tests
"""

import os
import re

import pytest
import requests

from framework.clients.salesforce_client import SalesforceClient
from framework.utilities.records import RecordTracker, run_tag

NO_WEB_SCOPE = (
    "The connected app does not allow browser sign-in. In Salesforce Setup, open the "
    "connected app (or External Client App) the portal uses and add the OAuth scope "
    "'Access the Salesforce API platform... web' ('web'), then save."
)
TIMEOUT_MS = int(os.getenv("UI_TIMEOUT_MS", "45000"))


@pytest.fixture(scope="session")
def sf_client():
    if not (os.getenv("SF_CLIENT_ID") and os.getenv("SF_CLIENT_SECRET") and os.getenv("SF_LOGIN_URL")):
        pytest.skip("No Salesforce org configured (SF_CLIENT_ID / SF_CLIENT_SECRET / SF_LOGIN_URL)")
    client = SalesforceClient()
    client.connect()
    org = client.query("SELECT OrganizationType, IsSandbox FROM Organization")[0]
    client.is_production = not org["IsSandbox"] and org["OrganizationType"] != "Developer Edition"
    yield client
    client.close()


@pytest.fixture(scope="session")
def frontdoor(sf_client):
    """-> function(path) giving a one-time sign-in address that lands on `path`."""
    def make(path):
        token = sf_client.session.headers["Authorization"].split(" ", 1)[1]
        r = requests.post(f"{sf_client.base_url}/services/oauth2/singleaccess",
                          headers={"Authorization": f"Bearer {token}"}, timeout=30)
        if r.status_code != 200 or "frontdoor_uri" not in r.json():
            pytest.skip(NO_WEB_SCOPE)
        uri = r.json()["frontdoor_uri"]
        return f"{uri}&retURL={requests.utils.quote(path, safe='')}"
    make("/")  # skip early, once, when browser sign-in is not allowed
    return make


@pytest.fixture(scope="session")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api", reason="pip install -r requirements-ui.txt")
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:  # browsers not installed
            pytest.skip(f"Chromium is not installed (run: playwright install chromium): {str(exc).splitlines()[0]}")
        yield b
        b.close()


@pytest.fixture
def page(browser, request):
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    context.set_default_timeout(TIMEOUT_MS)
    pg = context.new_page()
    errors = []
    pg.on("pageerror", lambda exc: errors.append(str(exc)))
    pg.errors = errors
    yield pg
    if request.node.rep_call.failed if hasattr(request.node, "rep_call") else False:
        os.makedirs("ui-artifacts", exist_ok=True)
        name = re.sub(r"[^\w.-]", "_", request.node.nodeid)[-120:]
        pg.screenshot(path=f"ui-artifacts/{name}.png", full_page=True)
    context.close()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    setattr(item, f"rep_{report.when}", report)


@pytest.fixture
def records(sf_client):
    if sf_client.is_production and os.getenv("SF_ALLOW_PRODUCTION_WRITES") != "1":
        pytest.skip("Production org: screen tests that create records are off")
    tracker = RecordTracker(sf_client)
    yield tracker
    tracker.cleanup()


@pytest.fixture
def tag():
    return run_tag()


@pytest.fixture
def open_page(frontdoor, page):
    """open_page('/lightning/r/Lead/00Q.../view') -> the page, signed in, loaded."""
    def go(path):
        page.goto(frontdoor(path))
        page.wait_for_url(re.compile(r"/lightning/"), timeout=TIMEOUT_MS)
        page.locator("one-appnav, .slds-global-header, one-app-nav-bar").first.wait_for()
        return page
    return go
