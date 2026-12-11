"""Campaigns: members and their responses roll up to the campaign."""

import pytest

from framework.clients.salesforce_client import SalesforceApiError
from framework.utilities.records import unique_name


@pytest.fixture
def campaign(sf_client, records, tag):
    try:
        return records.create("Campaign", {"Name": unique_name("Webinar", tag), "Type": "Webinar",
                                           "Status": "Planned", "IsActive": True})
    except SalesforceApiError as exc:
        if "INSUFFICIENT_ACCESS" in str(exc) or "cannot be inserted" in str(exc):
            pytest.skip("The integration user is not a Marketing User (needed to create campaigns)")
        raise


@pytest.mark.smoke
@pytest.mark.positive
def test_campaign_counts_its_leads_and_responses(sf_client, records, campaign, tag):
    statuses = sf_client.query(
        f"SELECT Label, HasResponded FROM CampaignMemberStatus WHERE CampaignId = '{campaign}'")
    responded = next((s["Label"] for s in statuses if s["HasResponded"]), None)
    sent = next((s["Label"] for s in statuses if not s["HasResponded"]), None)
    leads = [records.create("Lead", {"LastName": f"Attendee {i}", "Company": unique_name(f"Attendee Co {i}", tag)})
             for i in range(3)]
    members = [records.create("CampaignMember", {"CampaignId": campaign, "LeadId": lead, "Status": sent})
               for lead in leads]
    sf_client.update("CampaignMember", members[0], {"Status": responded})

    c = sf_client.get_record("Campaign", campaign, ["NumberOfLeads", "NumberOfResponses"])
    assert (c["NumberOfLeads"], c["NumberOfResponses"]) == (3, 1)


@pytest.mark.regression
@pytest.mark.negative
def test_a_lead_joins_a_campaign_once(sf_client, records, campaign, tag):
    lead = records.create("Lead", {"LastName": "Twice", "Company": unique_name("Twice Co", tag)})
    records.create("CampaignMember", {"CampaignId": campaign, "LeadId": lead})
    response = sf_client.post(f"{sf_client.api}/sobjects/CampaignMember", {"CampaignId": campaign, "LeadId": lead})
    if response.status_code == 201:
        records.add("CampaignMember", response.json()["id"])
    assert response.status_code == 400
    assert response.json()[0]["errorCode"] == "DUPLICATE_VALUE"


@pytest.mark.regression
def test_child_campaigns_roll_up_to_the_parent(sf_client, records, campaign, tag):
    child = records.create("Campaign", {"Name": unique_name("Webinar Wave 2", tag), "ParentId": campaign,
                                        "IsActive": True})
    lead = records.create("Lead", {"LastName": "Child", "Company": unique_name("Child Co", tag)})
    records.create("CampaignMember", {"CampaignId": child, "LeadId": lead})
    parent = sf_client.get_record("Campaign", campaign, ["NumberOfLeads", "HierarchyNumberOfLeads"])
    assert (parent["NumberOfLeads"], parent["HierarchyNumberOfLeads"]) == (0, 1)
