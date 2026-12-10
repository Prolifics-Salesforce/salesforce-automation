"""Object and field metadata (describe calls)."""

import pytest


@pytest.mark.metadata
@pytest.mark.smoke
@pytest.mark.parametrize("sobject, required", [
    ("Lead", {"LastName", "Company"}),
    ("Account", {"Name"}),
    ("Contact", {"LastName"}),
    ("Opportunity", {"Name", "StageName", "CloseDate"}),
])
def test_required_fields_on_standard_objects(metadata_service, sobject, required):
    """Standard objects require exactly the fields the API tests rely on."""
    fields = metadata_service.get_object_metadata(sobject)["fields"]
    actual = {
        f["name"] for f in fields
        if f["createable"] and not f["nillable"] and not f["defaultedOnCreate"]
    }
    assert required <= actual, f"{sobject} required fields: {sorted(actual)}"


@pytest.mark.metadata
def test_opportunity_has_won_and_lost_stages(metadata_service):
    """The sales process ends in Closed Won and Closed Lost."""
    stages = metadata_service.get_picklist_values("Opportunity", "StageName")
    assert {"Closed Won", "Closed Lost"} <= set(stages)


@pytest.mark.metadata
def test_get_lead_field_metadata(metadata_service):
    """Lead.Service_Interest__c exists and is a multi-select picklist (org-specific)."""
    field = metadata_service.get_field("Lead", "Service_Interest__c")
    assert field["name"] == "Service_Interest__c"
    assert field["type"] == "multipicklist"


@pytest.mark.metadata
def test_get_lead_service_interest_values(metadata_service):
    """Service Interest offers AI, Data, SAP, Salesforce, QE and Cloud (org-specific)."""
    values = metadata_service.get_picklist_values("Lead", "Service_Interest__c")
    assert {"AI", "Data", "SAP", "Salesforce", "QE", "Cloud"} <= set(values)


@pytest.mark.metadata
@pytest.mark.negative
def test_unknown_field_raises_clear_error(metadata_service):
    """Asking for a field that does not exist raises a clear error."""
    with pytest.raises(ValueError, match="not found"):
        metadata_service.get_field("Lead", "Does_Not_Exist__c")
