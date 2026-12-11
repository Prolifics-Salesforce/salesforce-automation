"""Service Portal (/sp) tests: home page and ordering a catalog item."""
import re
from urllib.parse import parse_qs, urlparse

import pytest

from snow.settings import CATALOG_ITEM, INSTANCE
from snow.client import wait_for

pytestmark = pytest.mark.ui


def test_portal_home_loads(page):
    page.goto(f"{INSTANCE}/sp")
    page.wait_for_function("() => document.querySelectorAll('sp-widget, [sp-widget]').length > 0",
                           timeout=60_000)
    assert "/sp" in page.url
    assert page.get_by_text("Page not found", exact=False).count() == 0


@pytest.mark.writes
def test_order_catalog_item(page, sn, cleanup):
    items = sn.query("sc_cat_item", f"active=true^name={CATALOG_ITEM}", limit=1,
                     fields="sys_id,name")
    if not items:
        pytest.skip(f"Catalog item '{CATALOG_ITEM}' not found. Set SN_CATALOG_ITEM in .env")
    item_id = items[0]["sys_id"]

    page.goto(f"{INSTANCE}/sp?id=sc_cat_item&sys_id={item_id}")
    order = page.get_by_role("button", name=re.compile(r"^\s*(Order Now|Submit)\s*$", re.I)).first
    checkout = page.get_by_role("button", name=re.compile(r"^\s*Checkout\s*$", re.I))
    done = re.compile(r"[?&]id=(sc_request|ticket)")
    order.wait_for(timeout=60_000)

    # The portal ignores clicks made before its widgets finish loading, so click Order Now
    # again if nothing happened. Two-step checkout then opens an "Order Confirmation"
    # dialog with a Checkout button; one-step checkout goes straight to the request page.
    checked_out = False
    for attempt in range(60):
        if done.search(page.url):
            break
        if not checked_out and checkout.count() and checkout.first.is_visible():
            checkout.first.click()
            checked_out = True
        elif not checked_out and attempt % 10 == 0 and order.is_enabled():
            order.click()
        page.wait_for_timeout(1000)

    page.wait_for_url(done, timeout=60_000)
    request_id = parse_qs(urlparse(page.url).query).get("sys_id", [""])[0]
    assert request_id, f"No request sys_id in confirmation URL: {page.url}"
    cleanup("sc_request", request_id)

    ritms = wait_for(lambda: sn.query("sc_req_item", f"request={request_id}", limit=5,
                                      fields="sys_id,number,cat_item"),
                     timeout=60, message="No requested item (RITM) was created")
    for r in ritms:
        cleanup("sc_req_item", r["sys_id"])  # deleted before the request
    ordered = [r["cat_item"]["value"] if isinstance(r["cat_item"], dict) else r["cat_item"]
               for r in ritms]
    assert item_id in ordered
