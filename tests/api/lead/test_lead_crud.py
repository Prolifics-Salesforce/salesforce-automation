"""Lead: create, read, update, delete and field validation."""

import pytest

from framework.utilities.records import unique_email, unique_name
from framework.validators.salesforce_assertions import assert_sf_error, assert_status


@pytest.mark.smoke
@pytest.mark.positive
def test_create_lead_with_required_fields(sf_client, records, tag):
    """A lead with Last Name and Company is created and can be read back."""
    company = unique_name("Lead Co", tag)
    lead_id = records.create("Lead", {"LastName": "Rivera", "Company": company})

    lead = sf_client.get_record("Lead", lead_id, ["LastName", "Company", "Status", "IsConverted"])
    assert lead["LastName"] == "Rivera"
    assert lead["Company"] == company
    assert lead["Status"], "a default status should be set"
    assert lead["IsConverted"] is False


@pytest.mark.regression
@pytest.mark.positive
def test_update_lead_contact_details(sf_client, records, tag):
    """Email, phone and title can be updated on an existing lead."""
    lead_id = records.create("Lead", {"LastName": "Okafor", "Company": unique_name("Lead Co", tag)})
    email = unique_email(tag)

    sf_client.update("Lead", lead_id, {"Email": email, "Phone": "+1 212 555 0199", "Title": "CTO"})

    lead = sf_client.get_record("Lead", lead_id, ["Email", "Phone", "Title"])
    assert lead["Email"] == email
    assert lead["Phone"] == "+1 212 555 0199"
    assert lead["Title"] == "CTO"


@pytest.mark.regression
@pytest.mark.positive
def test_lead_is_found_by_soql(sf_client, records, tag):
    """A new lead is returned by a SOQL query on its company."""
    company = unique_name("Lead Query", tag)
    lead_id = records.create("Lead", {"LastName": "Chen", "Company": company})

    rows = sf_client.query(f"SELECT Id, Name FROM Lead WHERE Company = '{company}'")
    assert [r["Id"] for r in rows] == [lead_id]
    assert rows[0]["Name"] == "Chen"


@pytest.mark.regression
@pytest.mark.positive
def test_deleted_lead_is_no_longer_readable(sf_client, records, tag):
    """After delete, reading the lead returns 404."""
    lead_id = records.create("Lead", {"LastName": "Delete Me", "Company": unique_name("Lead Co", tag)})

    records.cleanup()  # deletes the lead and the stage history its trigger created

    response = sf_client.get(f"{sf_client.api}/sobjects/Lead/{lead_id}")
    assert_status(response, 404, "Read deleted lead")


@pytest.mark.negative
def test_lead_requires_last_name(sf_client, tag):
    """Creating a lead without Last Name is rejected."""
    response = sf_client.post(f"{sf_client.api}/sobjects/Lead", {"Company": unique_name("Lead Co", tag)})
    assert_sf_error(response, 400, "REQUIRED_FIELD_MISSING", field="LastName")


@pytest.mark.negative
def test_lead_requires_company(sf_client):
    """Creating a lead without Company is rejected."""
    response = sf_client.post(f"{sf_client.api}/sobjects/Lead", {"LastName": "No Company"})
    assert_sf_error(response, 400, "REQUIRED_FIELD_MISSING", field="Company")


@pytest.mark.negative
def test_lead_rejects_invalid_email(sf_client, tag):
    """An email address without a domain is rejected."""
    response = sf_client.post(
        f"{sf_client.api}/sobjects/Lead",
        {"LastName": "Bad Email", "Company": unique_name("Lead Co", tag), "Email": "not-an-email"},
    )
    assert_sf_error(response, 400, "INVALID_EMAIL_ADDRESS", field="Email")


@pytest.mark.negative
def test_lead_rejects_unknown_field(sf_client, tag):
    """A field that does not exist on Lead is rejected."""
    response = sf_client.post(
        f"{sf_client.api}/sobjects/Lead",
        {"LastName": "X", "Company": unique_name("Lead Co", tag), "Not_A_Field__c": "x"},
    )
    assert_sf_error(response, 400, "INVALID_FIELD", "Not_A_Field__c")
