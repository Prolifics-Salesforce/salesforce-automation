"""Login and navigation tests."""
import os
import re

import pytest

from snow.settings import INSTANCE
from snow.ui import EVIDENCE, EVIDENCE_DIR, open_list

pytestmark = pytest.mark.ui


def test_login_succeeds(page):
    # The `page` fixture fails if login fails; here we just confirm where we landed.
    assert "login" not in page.url


def test_invalid_login_is_rejected(browser):
    # A made-up user name, so no real account gets locked out.
    video_dir = os.path.join(EVIDENCE_DIR, "videos")
    context = browser.new_context(viewport={"width": 1400, "height": 900},
                                  **({"record_video_dir": video_dir} if EVIDENCE else {}))
    pg = context.new_page()
    try:
        pg.goto(f"{INSTANCE}/login.do")
        pg.fill("#user_name", "atf_py_no_such_user")
        pg.fill("#user_password", "wrong-password")
        pg.click("#sysverb_login")
        pg.get_by_text(re.compile("invalid", re.I)).first.wait_for(timeout=30_000)
        assert pg.locator("#user_name").is_visible()
    finally:
        video = pg.video.path() if EVIDENCE and pg.video else None
        if EVIDENCE:
            pg.screenshot(path=os.path.join(EVIDENCE_DIR, "screenshots",
                                            "test_invalid_login_is_rejected.png"))
        context.close()
        if video and os.path.exists(video):
            os.replace(video, os.path.join(video_dir, "test_invalid_login_is_rejected.webm"))


@pytest.mark.parametrize("table", ["incident", "change_request", "problem",
                                   "sc_request", "sc_req_item", "sys_user"])
def test_module_list_opens(page, table):
    frame = open_list(page, table)
    assert f"{table}_list.do" in frame.url
