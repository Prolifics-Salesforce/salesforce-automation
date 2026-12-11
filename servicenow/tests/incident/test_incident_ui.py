"""Browser tests for the Incident form and list (classic UI inside Next Experience or UI16)."""
import re

import pytest

from snow.settings import TEST_PREFIX, UI_USER
from snow.client import wait_for
from snow.ui import (click_expecting_mandatory_error, field, get_value, open_form,
                     open_list, save, set_reference, set_value, submit, unique_text)

pytestmark = pytest.mark.ui


@pytest.fixture
def incident(sn, cleanup, caller):
    """An existing New incident (created through the API) for the form tests to work on."""
    inc = sn.create("incident", {"short_description": f"{TEST_PREFIX} UI form test",
                                 "caller_id": caller["sys_id"]})
    cleanup("incident", inc["sys_id"])
    return inc


# Codes that need a linked record (KB article, parent incident, problem) to resolve
NEEDS_LINKED_RECORD = {"Known error", "Duplicate", "Resolved by problem"}
PREFERRED_CLOSE_CODES = ["Resolved by caller", "Solution provided"]


@pytest.fixture(scope="session")
def close_code(sn):
    """A resolution code that exists on this instance and needs no linked record."""
    rows = sn.query("sys_choice",
                    "name=incident^element=close_code^inactive=false^language=en^ORDERBYsequence",
                    limit=50, fields="value")
    values = [r["value"] for r in rows]
    for code in PREFERRED_CLOSE_CODES:
        if code in values:
            return code
    usable = [v for v in values if v not in NEEDS_LINKED_RECORD]
    return usable[0] if usable else "Solution provided"


# ---------------- List ----------------
def test_incident_list_opens(page):
    frame = open_list(page, "incident")
    assert "incident_list.do" in frame.url


@pytest.mark.writes
def test_list_filter_shows_only_matching_record(page, incident):
    frame = open_list(page, "incident", f"number={incident['number']}")
    frame.get_by_text(incident["number"], exact=True).first.wait_for(timeout=30_000)
    assert frame.locator("#incident_table tr.list_row").count() == 1


# ---------------- Create ----------------
@pytest.mark.writes
def test_create_incident_from_form(page, sn, cleanup, caller):
    frame = open_form(page, "incident")
    number = get_value(frame, "number")
    assert number.startswith("INC")
    text = unique_text("created from UI")

    set_reference(frame, "incident", "caller_id", caller["sys_id"], caller["name"])
    frame.fill(field("incident", "short_description"), text)
    submit(frame)

    # Find it by number AND our unique text: numbers can be duplicated on an instance
    rows = wait_for(lambda: sn.query("incident", f"number={number}^short_description={text}",
                                     limit=1),
                    timeout=60, message=f"Incident {number} was not created")
    cleanup("incident", rows[0]["sys_id"])


@pytest.mark.writes
def test_submit_without_caller_is_blocked(page, sn, cleanup):
    frame = open_form(page, "incident")
    text = unique_text("no caller")
    frame.fill(field("incident", "short_description"), text)

    message = click_expecting_mandatory_error(page, frame, "#sysverb_insert")
    assert "Caller" in message

    page.wait_for_timeout(3000)
    leftovers = sn.query("incident", f"short_description={text}", limit=1)
    for row in leftovers:
        cleanup("incident", row["sys_id"])
    assert not leftovers, "Incident was saved even though Caller was empty"


def test_caller_is_mandatory_on_form(page):
    frame = open_form(page, "incident")
    assert frame.evaluate("() => g_form.isMandatory('caller_id')"), "Caller is not mandatory"
    # The red mandatory marker (*) next to the label is shown while the field is empty
    marker = frame.locator("#status\\.incident\\.caller_id")
    assert marker.count() and marker.first.is_visible(), "No mandatory marker next to Caller"
    assert re.search(r"required-marker|mandatory", marker.first.get_attribute("class") or "")


@pytest.mark.writes
def test_submit_without_short_description_is_blocked(page, sn, cleanup, caller):
    frame = open_form(page, "incident")
    number = get_value(frame, "number")
    set_reference(frame, "incident", "caller_id", caller["sys_id"], caller["name"])

    message = click_expecting_mandatory_error(page, frame, "#sysverb_insert")
    assert "Short description" in message

    page.wait_for_timeout(3000)
    leftovers = sn.query("incident", f"number={number}^sys_created_by={UI_USER}", limit=1)
    for row in leftovers:
        cleanup("incident", row["sys_id"])
    assert not leftovers, "Incident was saved even though Short description was empty"


@pytest.mark.writes
def test_resolve_as_known_error_needs_article(page, sn, incident):
    frame = open_form(page, "incident", incident["sys_id"])
    frame.select_option(field("incident", "state"), "6")  # 6 = Resolved
    set_value(frame, "close_code", "Known error")
    set_value(frame, "close_notes", f"{TEST_PREFIX} known error without article")
    save(frame)

    frame.get_by_text("Known error article", exact=False).first.wait_for(timeout=30_000)
    assert sn.get("incident", incident["sys_id"])["state"] == "1", "Incident was resolved anyway"


def test_priority_calculated_on_form(page):
    frame = open_form(page, "incident")
    frame.select_option(field("incident", "impact"), "1")   # 1 - High
    frame.select_option(field("incident", "urgency"), "1")  # 1 - High
    frame.wait_for_function("() => g_form.getValue('priority') === '1'", timeout=15_000)


# ---------------- Update ----------------
@pytest.mark.writes
def test_update_state_to_in_progress(page, sn, incident):
    frame = open_form(page, "incident", incident["sys_id"])
    assert get_value(frame, "short_description") == incident["short_description"]

    frame.select_option(field("incident", "state"), "2")  # 2 = In Progress
    save(frame)
    wait_for(lambda: sn.get("incident", incident["sys_id"])["state"] == "2",
             timeout=30, message="State did not change to In Progress")


@pytest.mark.writes
def test_resolve_without_resolution_info_is_blocked(page, sn, incident):
    frame = open_form(page, "incident", incident["sys_id"])
    frame.select_option(field("incident", "state"), "6")  # 6 = Resolved

    click_expecting_mandatory_error(page, frame, "#sysverb_update")
    page.wait_for_timeout(3000)
    assert sn.get("incident", incident["sys_id"])["state"] == "1", "Incident was resolved anyway"


@pytest.mark.writes
def test_resolve_incident(page, sn, incident, close_code):
    frame = open_form(page, "incident", incident["sys_id"])
    frame.select_option(field("incident", "state"), "6")  # 6 = Resolved
    set_value(frame, "close_code", close_code)            # on the Resolution tab
    set_value(frame, "close_notes", f"{TEST_PREFIX} resolved by UI test")
    save(frame)

    wait_for(lambda: sn.get("incident", incident["sys_id"])["state"] == "6",
             timeout=30, message="Incident was not resolved")
