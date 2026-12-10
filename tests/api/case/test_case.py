"""Case: customer support cases from open to closed."""

import pytest

from framework.utilities.records import unique_name


@pytest.fixture
def contact(records, tag):
    account_id = records.create("Account", {"Name": unique_name("Support Customer", tag)})
    contact_id = records.create("Contact", {"AccountId": account_id, "LastName": "Customer"})
    return {"account_id": account_id, "contact_id": contact_id}


@pytest.mark.smoke
@pytest.mark.positive
def test_open_case_for_customer(sf_client, records, contact, tag):
    """A case opened for a contact gets a case number and is linked to the account."""
    case_id = records.create("Case", {
        "ContactId": contact["contact_id"], "AccountId": contact["account_id"],
        "Subject": unique_name("Cannot log in", tag), "Status": "New", "Origin": "Web", "Priority": "High",
    })

    case = sf_client.get_record("Case", case_id, ["CaseNumber", "Status", "IsClosed", "AccountId", "ContactId"])
    assert case["CaseNumber"]
    assert (case["Status"], case["IsClosed"]) == ("New", False)
    assert case["AccountId"] == contact["account_id"]


@pytest.mark.regression
@pytest.mark.positive
def test_closing_case_stamps_closed_date(sf_client, records, contact, tag):
    """Moving a case to Closed sets IsClosed and ClosedDate."""
    case_id = records.create("Case", {
        "ContactId": contact["contact_id"], "Subject": unique_name("Refund", tag), "Status": "Working",
    })

    sf_client.update("Case", case_id, {"Status": "Closed"})

    case = sf_client.get_record("Case", case_id, ["IsClosed", "ClosedDate"])
    assert case["IsClosed"] is True
    assert case["ClosedDate"]


@pytest.mark.regression
@pytest.mark.positive
def test_escalated_cases_are_queryable(sf_client, records, contact, tag):
    """Escalated cases for the customer are returned by SOQL."""
    subject = unique_name("Outage", tag)
    case_id = records.create("Case", {
        "ContactId": contact["contact_id"], "Subject": subject, "Status": "Escalated", "Priority": "High",
    })

    rows = sf_client.query(f"SELECT Id FROM Case WHERE Status = 'Escalated' AND Subject = '{subject}'")
    assert [r["Id"] for r in rows] == [case_id]
