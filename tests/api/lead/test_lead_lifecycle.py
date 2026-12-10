"""Lead lifecycle on this org's own lead process: statuses and conversion.

Nothing here assumes a particular org. The statuses come from the org's
Lead Status setup and conversion uses its converted status, so the same
tests check any org's lead process.
"""

import pytest

from framework.utilities.records import unique_email, unique_name
from framework.validators.salesforce_assertions import assert_sf_error


@pytest.fixture
def qualified_lead(qualified_details, tag):
    """Fields of a lead sales has qualified, using what this org offers."""
    return {"LastName": "Lopez", "Company": unique_name("Convert Co", tag), "Email": unique_email(tag),
            **qualified_details}


@pytest.mark.smoke
def test_lead_status_setup_matches_the_status_picklist(metadata_service, lead_statuses):
    """Lead Status setup and the Status picklist agree, with one default and a converted status."""
    picklist = metadata_service.get_picklist_values("Lead", "Status")
    assert set(lead_statuses.all) == set(picklist)
    assert sum(r["IsDefault"] for r in lead_statuses.rows) == 1, "exactly one default lead status expected"
    assert lead_statuses.converted, "the org needs at least one converted status to convert leads"
    assert lead_statuses.open, "the org needs at least one open (not converted) status"


@pytest.mark.smoke
@pytest.mark.positive
def test_new_lead_gets_the_default_status(sf_client, records, lead_statuses, tag):
    """A lead created without a status starts in the org's default status."""
    lead_id = records.create("Lead", {"LastName": "Default", "Company": unique_name("Lead Co", tag)})
    lead = sf_client.get_record("Lead", lead_id, ["Status", "IsConverted"])
    assert (lead["Status"], lead["IsConverted"]) == (lead_statuses.default, False)


@pytest.mark.regression
def test_every_open_status_can_be_set_or_is_guarded(sf_client, records, lead_statuses, tag):
    """Each open status can be set on a lead, or is guarded by a validation rule with a message.

    Any other refusal (an unknown picklist value, a crashing automation) fails.
    """
    lead_id = records.create("Lead", {"LastName": "Walk", "Company": unique_name("Status Walk", tag)})
    reached, guarded = [], []
    for status in lead_statuses.open:
        response = sf_client.patch(f"{sf_client.api}/sobjects/Lead/{lead_id}", {"Status": status})
        if response.status_code == 204:
            assert sf_client.get_record("Lead", lead_id, ["Status"])["Status"] == status
            reached.append(status)
            continue
        assert_sf_error(response, 400, "FIELD_CUSTOM_VALIDATION_EXCEPTION")
        guarded.append(f"{status} ({response.json()[0]['message']})")

    print("set:", ", ".join(reached) or "none")
    print("guarded by validation rules:", "; ".join(guarded) or "none")
    assert reached or guarded


@pytest.mark.regression
@pytest.mark.positive
def test_converting_a_lead_creates_account_contact_and_opportunity(sf_client, records, convert_lead, lead_statuses, qualified_lead, tag):
    """Conversion creates a linked account, contact and opportunity and closes the lead."""
    fields = qualified_lead
    lead_id = records.create("Lead", fields, allow_duplicates=True)

    result = convert_lead(lead_id, opportunity_name=unique_name("Converted Deal", tag))

    lead = sf_client.get_record("Lead", lead_id, [
        "IsConverted", "Status", "ConvertedAccountId", "ConvertedContactId", "ConvertedOpportunityId",
    ])
    assert lead["IsConverted"] is True
    assert lead["Status"] == lead_statuses.converted
    assert (lead["ConvertedAccountId"], lead["ConvertedContactId"], lead["ConvertedOpportunityId"]) == (
        result["account_id"], result["contact_id"], result["opportunity_id"])

    account = sf_client.get_record("Account", result["account_id"], ["Name"])
    contact = sf_client.get_record("Contact", result["contact_id"], ["AccountId", "FirstName", "LastName", "Email", "Title"])
    opportunity = sf_client.get_record("Opportunity", result["opportunity_id"], ["AccountId", "Name", "IsClosed"])
    assert account["Name"] == fields["Company"]
    assert contact["AccountId"] == result["account_id"]
    for name in ("FirstName", "LastName", "Email", "Title"):
        assert contact[name] == fields.get(name), f"Contact.{name} should come from the lead"
    assert opportunity["AccountId"] == result["account_id"]
    assert opportunity["Name"] == unique_name("Converted Deal", tag)
    assert opportunity["IsClosed"] is False


@pytest.mark.regression
@pytest.mark.positive
def test_converting_without_an_opportunity(sf_client, records, convert_lead, qualified_lead):
    """Sales can convert a lead to an account and contact only."""
    lead_id = records.create("Lead", qualified_lead, allow_duplicates=True)

    result = convert_lead(lead_id, create_opportunity=False)

    assert result["account_id"] and result["contact_id"]
    assert result["opportunity_id"] is None
    lead = sf_client.get_record("Lead", lead_id, ["IsConverted", "ConvertedOpportunityId"])
    assert (lead["IsConverted"], lead["ConvertedOpportunityId"]) == (True, None)


@pytest.mark.regression
@pytest.mark.negative
def test_converted_lead_can_no_longer_be_edited(sf_client, records, convert_lead, qualified_lead):
    """Once converted, the lead is read-only."""
    lead_id = records.create("Lead", qualified_lead, allow_duplicates=True)
    convert_lead(lead_id, create_opportunity=False)

    response = sf_client.patch(f"{sf_client.api}/sobjects/Lead/{lead_id}", {"Title": "Changed"})
    assert_sf_error(response, 400, "CANNOT_UPDATE_CONVERTED_LEAD")
