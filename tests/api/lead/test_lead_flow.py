"""The "Lead Auto Update Status" flow (a before-save record-triggered flow).

It moves a lead along by itself:
- a Disqualification Reason -> Disqualified
- a Service Interest and a Hot rating (while New, Contacted or Nurturing) -> MQL
- a Service Interest (while New or Contacted) -> Nurturing
Skipped on orgs without the flow.
"""

import pytest

from framework.utilities.records import unique_name

FLOW = "Lead Auto Update Status"


@pytest.fixture(scope="module")
def flow_active(sf_client):
    rows = sf_client.query(
        f"SELECT ApiName, IsActive FROM FlowDefinitionView WHERE Label = '{FLOW}' AND IsActive = true")
    if not rows:
        pytest.skip(f"This org has no active '{FLOW}' flow")


def status_of(sf_client, lead_id):
    return sf_client.get_record("Lead", lead_id, ["Status"])["Status"]


@pytest.mark.regression
@pytest.mark.positive
def test_service_interest_moves_a_new_lead_to_nurturing(sf_client, records, flow_active, tag):
    lead_id = records.create("Lead", {"LastName": "Flow", "Company": unique_name("Flow Nurture", tag),
                                      "Service_Interest__c": "AI", "LeadSource": "Webinar"})
    assert status_of(sf_client, lead_id) == "Nurturing"


@pytest.mark.regression
@pytest.mark.positive
def test_hot_rating_with_interest_makes_an_mql(sf_client, records, flow_active, tag):
    lead_id = records.create("Lead", {"LastName": "Flow", "Company": unique_name("Flow MQL", tag),
                                      "Service_Interest__c": "Data", "Rating": "Hot", "Industry": "Banking",
                                      "Phone": "+1 415 555 0177", "LeadSource": "Webinar"})
    assert status_of(sf_client, lead_id) == "MQL"


@pytest.mark.regression
@pytest.mark.positive
def test_disqualification_reason_disqualifies(sf_client, records, flow_active, tag):
    lead_id = records.create("Lead", {"LastName": "Flow", "Company": unique_name("Flow DQ", tag)})
    sf_client.update("Lead", lead_id, {"Disqualification_Reason__c": "Went with a competitor"})
    assert status_of(sf_client, lead_id) == "Disqualified"


@pytest.mark.regression
@pytest.mark.negative
def test_a_lead_without_interest_stays_new(sf_client, records, flow_active, tag):
    lead_id = records.create("Lead", {"LastName": "Flow", "Company": unique_name("Flow Stay", tag), "Rating": "Hot"})
    assert status_of(sf_client, lead_id) == "New"


@pytest.mark.regression
def test_flow_never_moves_a_lead_backwards(sf_client, records, flow_active, tag):
    """An SQL lead that gains a service interest stays SQL (the flow only acts on early stages)."""
    lead_id = records.create("Lead", {
        "FirstName": "Sam", "LastName": "Flow", "Company": unique_name("Flow SQL", tag), "Title": "CTO",
        "Email": f"flow.{tag}@example.com", "Industry": "Energy", "Status": "SQL"})
    sf_client.update("Lead", lead_id, {"Service_Interest__c": "Cloud"})
    assert status_of(sf_client, lead_id) == "SQL"
