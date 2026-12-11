"""Helpers for Playwright tests on classic ServiceNow forms and lists.

Works with both Next Experience and UI16: classic pages are opened via nav_to.do
and every helper works inside the content iframe that shows them.
"""
import os
import re
import uuid
from urllib.parse import quote

from snow.settings import INSTANCE, TEST_PREFIX

MANDATORY_MSG = "mandatory fields are not filled in"

# Evidence: EVIDENCE=true saves a screenshot and a video of every UI test
EVIDENCE = os.getenv("EVIDENCE", "false").strip().lower() == "true"
EVIDENCE_DIR = "evidence"


def evidence_name(test_name: str) -> str:
    """File-safe name, e.g. 'test_module_list_opens[incident]' -> 'test_module_list_opens-incident'."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", test_name).strip("-")


def unique_text(label: str) -> str:
    """Test text that no other record has, e.g. 'ATF-PY: created from UI 3f9a1c2b'.
    Use it to find records created through the UI: record numbers are not always unique."""
    return f"{TEST_PREFIX} {label} {uuid.uuid4().hex[:8]}"


def open_classic(page, uri: str, timeout_s: int = 60):
    """Open a classic page (e.g. 'incident_list.do') and return the frame that shows it."""
    page.goto(f"{INSTANCE}/nav_to.do?uri={quote(uri, safe='')}")
    base = uri.split("?")[0]
    for _ in range(timeout_s):
        for f in page.frames:
            if f is not page.main_frame and base in f.url:
                return f
        page.wait_for_timeout(1000)
    raise AssertionError(f"Could not find a frame showing {uri}. Current URL: {page.url}")


def open_form(page, table: str, sys_id: str = "-1"):
    """Open a form (sys_id -1 = new record) and wait until g_form is ready."""
    frame = open_classic(page, f"{table}.do?sys_id={sys_id}")
    frame.wait_for_function(
        "() => window.g_form && document.readyState === 'complete'", timeout=60_000
    )
    return frame


def open_list(page, table: str, query: str = ""):
    """Open a list, optionally filtered by an encoded query, and wait for the table."""
    uri = f"{table}_list.do"
    if query:
        uri += f"?sysparm_query={quote(query, safe='')}"
    frame = open_classic(page, uri)
    frame.wait_for_selector(f"#{table}_table", timeout=60_000)
    return frame


def field(table: str, name: str) -> str:
    """CSS selector of a form field, e.g. field('incident', 'short_description')."""
    return f"#{table}\\.{name}"


def get_value(frame, name: str) -> str:
    return frame.evaluate("n => g_form.getValue(n)", name)


def set_value(frame, name: str, value: str) -> None:
    """Set a field through g_form. Use it for fields on hidden form tabs."""
    frame.evaluate("([n, v]) => g_form.setValue(n, v)", [name, value])


def set_reference(frame, table: str, name: str, sys_id: str, display: str) -> None:
    """Type into a reference field like a user does, then Tab out so ServiceNow resolves it."""
    box = frame.locator(f"#sys_display\\.{table}\\.{name}")
    box.click()
    box.fill(display)
    box.press("Tab")
    try:
        frame.wait_for_function(
            "id => { const el = document.getElementById(id); return el && el.value !== ''; }",
            arg=f"{table}.{name}",
            timeout=15_000,
        )
    except Exception:
        # Fallback: fill the hidden reference field directly
        frame.evaluate(
            "([id, value, text]) => {"
            " document.getElementById(id).value = value;"
            " document.getElementById('sys_display.' + id).value = text; }",
            [f"{table}.{name}", sys_id, display],
        )


def submit(frame) -> None:
    frame.click("#sysverb_insert")


def save(frame) -> None:
    """Click the Update button on an existing record."""
    frame.click("#sysverb_update")


def click_expecting_mandatory_error(page, frame, button: str, timeout_ms: int = 15_000) -> str:
    """Click a button (e.g. '#sysverb_insert') and wait for ServiceNow's
    'mandatory fields are not filled in' message, shown as a banner or an alert."""
    alerts = []
    page.on("dialog", lambda d: (alerts.append(d.message), d.accept()))
    frame.click(button)
    for _ in range(timeout_ms // 500):
        for text in alerts:
            if MANDATORY_MSG in text.lower():
                return text
        banner = frame.get_by_text(MANDATORY_MSG, exact=False)
        if banner.count():
            return banner.first.inner_text()
        page.wait_for_timeout(500)
    raise AssertionError("No 'mandatory fields are not filled in' message appeared")
