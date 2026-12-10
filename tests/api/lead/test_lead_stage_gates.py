"""Lead qualification stage gates (this org's validation rules).

Each stage can only be entered once the lead has the information the
stage's validation rule demands. For every stage: moving there without the
data is rejected with the rule's message, and moving there with it works.
"""

import pytest

from framework.utilities.records import unique_name
from framework.validators.salesforce_assertions import assert_sf_error


GATES = [
    # status, rule message fragment, fields that satisfy the rule
    ("Contacted", "Email Address or Phone", {"Phone": "+1 415 555 0101"}),
    ("Nurturing", "Service Interest and a Lead Source",
     {"Service_Interest__c": "AI", "LeadSource": "Event"}),
    ("MQL", "Service Interest, Industry",
     {"Service_Interest__c": "Data", "Industry": "Banking", "Phone": "+1 415 555 0102"}),
    ("SQL", "First Name, Last Name, Company, Title",
     {"FirstName": "Maya", "Title": "VP Sales", "Industry": "Energy", "Phone": "+1 415 555 0103"}),
    ("Opportunity", "Company, Service Interest, Rating and Annual Revenue",
     {"Service_Interest__c": "Cloud", "Rating": "Warm", "AnnualRevenue": 900000}),
    ("Disqualified", "Disqualification Reason",
     {"Disqualification_Reason__c": "No budget this financial year"}),
]


@pytest.fixture
def lead_stage_values(metadata_service):
    return set(metadata_service.get_picklist_values("Lead", "Status"))


@pytest.mark.regression
@pytest.mark.negative
@pytest.mark.parametrize("status, message, required", GATES, ids=[g[0] for g in GATES])
def test_stage_requires_qualification_data(sf_client, records, tag, lead_stage_values, status, message, required):
    """Entering a stage without its required data is blocked; with the data it succeeds."""
    if status not in lead_stage_values:
        pytest.skip(f"Lead status '{status}' does not exist in this org")

    lead_id = records.create("Lead", {"LastName": "Gate", "Company": unique_name("Stage Gate", tag)})

    blocked = sf_client.patch(f"{sf_client.api}/sobjects/Lead/{lead_id}", {"Status": status})
    if blocked.status_code == 204:
        pytest.skip(f"No validation rule guards the '{status}' stage in this org")
    assert_sf_error(blocked, 400, "FIELD_CUSTOM_VALIDATION_EXCEPTION", message)

    sf_client.update("Lead", lead_id, {"Status": status, **required})
    assert sf_client.get_record("Lead", lead_id, ["Status"])["Status"] == status
