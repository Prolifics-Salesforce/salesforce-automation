"""What a sales rep sees: Lightning pages for leads and deals.

Each test opens a real page and checks what a person would look for, so a
broken page layout, a removed button or a failing Lightning component is
caught even when the API still works.
"""

import re

import pytest

from framework.utilities.records import unique_name


def visible_text(page):
    return page.locator("body").inner_text()


@pytest.mark.smoke
def test_home_page_loads_without_errors(open_page):
    page = open_page("/lightning/page/home")
    assert page.locator("one-appnav, one-app-nav-bar").first.is_visible()
    assert not page.errors, f"JavaScript errors on the home page: {page.errors[:3]}"


@pytest.mark.smoke
def test_lead_list_opens(open_page):
    page = open_page("/lightning/o/Lead/list")
    page.get_by_role("button", name=re.compile(r"^New$")).first.wait_for()
    assert "Leads" in page.title() or "Leads" in visible_text(page)


@pytest.mark.regression
def test_new_lead_form_asks_for_the_required_fields(open_page):
    page = open_page("/lightning/o/Lead/new")
    dialog = page.get_by_role("dialog").first
    dialog.wait_for()
    text = dialog.inner_text()
    for field in ("Last Name", "Company"):
        assert field in text, f"The New Lead form has no {field} field"
    dialog.get_by_role("button", name="Save", exact=True).click()
    # Saving empty: the form must stop and say what is missing.
    page.get_by_text(re.compile(r"(review the errors|Complete this field|required)", re.I)).first.wait_for()


@pytest.mark.regression
def test_lead_record_page_shows_the_sales_process(open_page, records, tag):
    lead_id = records.create("Lead", {"LastName": "Screen", "Company": unique_name("Screen Co", tag),
                                      "Service_Interest__c": "AI", "LeadSource": "Webinar"},
                             allow_duplicates=True)
    page = open_page(f"/lightning/r/Lead/{lead_id}/view")
    page.get_by_text(unique_name("Screen Co", tag)).first.wait_for()
    text = visible_text(page)
    assert "Convert" in text, "The Convert button is missing from the lead page"
    # The status path (New -> ... -> Converted) is on the page.
    assert page.locator("[class*='path'], records-path, force-path").count() > 0, "No status path on the lead page"
    assert not page.errors, f"JavaScript errors on the lead page: {page.errors[:3]}"


@pytest.mark.regression
def test_opportunity_page_shows_stage_and_amount(open_page, records, tag):
    opp_id = records.create("Opportunity", {"Name": unique_name("Screen Deal", tag), "StageName": "Prospecting",
                                            "CloseDate": "2030-01-31", "Amount": 12345})
    page = open_page(f"/lightning/r/Opportunity/{opp_id}/view")
    page.get_by_text(unique_name("Screen Deal", tag)).first.wait_for()
    text = visible_text(page)
    assert "Prospecting" in text
    assert re.search(r"12,345|12\.345|12 345", text), "The amount is not shown on the opportunity page"
