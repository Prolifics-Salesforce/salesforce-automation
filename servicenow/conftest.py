"""Shared fixtures for the ServiceNow tests. pytest loads this file automatically."""
import os

import pytest

from snow.client import SNClient, WRITES_BLOCKED_MESSAGE, WritesBlocked
from snow.settings import HEADLESS, INSTANCE, SLOW_MO, UI_PASSWORD, UI_USER, USER, WRITES_BLOCKED
from snow.ui import EVIDENCE, EVIDENCE_DIR, evidence_name

NO_BROWSER_MESSAGE = (
    "Browser tests cannot run on this server (no browser here). They run in GitHub Actions "
    "and their results appear in the portal as 'ServiceNow screen tests'."
)


def pytest_collection_modifyitems(config, items):
    """On a production instance that does not allow it, tests marked `writes` are skipped."""
    if not WRITES_BLOCKED:
        return
    skip = pytest.mark.skip(reason=WRITES_BLOCKED_MESSAGE)
    for item in items:
        if item.get_closest_marker("writes"):
            item.add_marker(skip)


@pytest.fixture(scope="session")
def sn():
    """One REST client shared by all tests."""
    return SNClient()


@pytest.fixture(scope="session")
def caller(sn):
    """An active user to put in the Caller field (demo user Abel Tuter if present)."""
    rows = (sn.query("sys_user", "active=true^user_name=abel.tuter", limit=1, fields="sys_id,name")
            or sn.query("sys_user", "active=true^nameISNOTEMPTY", limit=1, fields="sys_id,name"))
    if not rows:
        pytest.skip("No active user found to use as caller")
    return rows[0]


@pytest.fixture
def cleanup(sn):
    """Register records to delete after the test (like ATF's automatic rollback).
    Usage: cleanup("incident", sys_id)
    Safety net: only records created by our test users (SN_USER / SN_UI_USER) are deleted,
    so a wrong lookup can never remove real data."""
    created = []
    yield lambda table, sys_id: created.append((table, sys_id))
    for table, sys_id in reversed(created):
        try:
            rows = sn.query(table, f"sys_id={sys_id}", limit=1, fields="sys_created_by")
            if not rows:
                continue  # already gone
            owner = rows[0]["sys_created_by"]
            if owner not in (USER, UI_USER):
                print(f"NOT deleting {table}/{sys_id}: created by '{owner}', not a test user")
                continue
            sn.delete(table, sys_id)
        except Exception as e:  # don't hide the real test result
            print(f"Cleanup failed for {table}/{sys_id}: {e}")


# ---------------- UI (Playwright) ----------------
@pytest.fixture(scope="session")
def browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip(NO_BROWSER_MESSAGE)

    with sync_playwright() as p:
        try:
            b = p.chromium.launch(headless=HEADLESS, slow_mo=0 if HEADLESS else SLOW_MO)
        except Exception as exc:  # Chromium not installed on this machine
            if "Executable doesn't exist" in str(exc) or "playwright install" in str(exc):
                pytest.skip(NO_BROWSER_MESSAGE)
            raise
        yield b
        b.close()


def _save_screenshot(pg, path):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        pg.screenshot(path=path, full_page=True)
    except Exception as e:  # a read-only folder must never fail the test
        print(f"Could not save screenshot {path}: {e}")


@pytest.fixture
def page(browser, request, sn):
    """A logged-in ServiceNow page. Saves a screenshot if the test fails.
    With EVIDENCE=true it also saves, for every test, a final screenshot in
    evidence/screenshots/ and a video of the whole test in evidence/videos/."""
    sn.query("sys_user", f"user_name={UI_USER}", limit=1, fields="sys_id")  # clear message if asleep
    video_dir = os.path.join(EVIDENCE_DIR, "videos")
    context = browser.new_context(viewport={"width": 1400, "height": 900},
                                  **({"record_video_dir": video_dir,
                                      "record_video_size": {"width": 1400, "height": 900}}
                                     if EVIDENCE else {}))
    pg = context.new_page()
    pg.set_default_timeout(30_000)

    pg.goto(f"{INSTANCE}/login.do")
    pg.fill("#user_name", UI_USER)
    pg.fill("#user_password", UI_PASSWORD)
    pg.click("#sysverb_login")

    # Wait until we have really left the login page
    try:
        pg.wait_for_url(
            lambda url: "login.do" not in url and "login_redirect" not in url,
            timeout=60_000,
        )
    except Exception:
        context.close()
        raise RuntimeError(
            f"UI login failed for '{UI_USER}'. Check the instance's UI user and password "
            "(Settings > ServiceNow instances) and make sure it is a normal user, "
            "not an Internal Integration User."
        )
    pg.wait_for_load_state("domcontentloaded")
    if "login_cpw.do" in pg.url:
        context.close()
        raise RuntimeError(
            f"ServiceNow wants '{UI_USER}' to change its password. Log in once manually "
            "in a browser, set a new password, and update the instance's UI password."
        )

    yield pg

    if getattr(request.node, "rep_call", None) and request.node.rep_call.failed:
        _save_screenshot(pg, os.path.join("screenshots", f"{evidence_name(request.node.name)}.png"))
    if EVIDENCE:
        name = evidence_name(request.node.name)
        _save_screenshot(pg, os.path.join(EVIDENCE_DIR, "screenshots", f"{name}.png"))
        video = pg.video.path() if pg.video else None
        context.close()
        if video and os.path.exists(video):
            os.replace(video, os.path.join(video_dir, f"{name}.webm"))
        return
    context.close()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Lets the page fixture know whether the test failed, and reports a test
    stopped by the production guard as skipped, with the reason."""
    outcome = yield
    rep = outcome.get_result()
    if call.excinfo is not None and call.excinfo.errisinstance(WritesBlocked):
        rep.outcome = "skipped"
        rep.longrepr = (str(item.path), item.location[1] or 0, f"Skipped: {call.excinfo.value}")
    setattr(item, f"rep_{rep.when}", rep)
