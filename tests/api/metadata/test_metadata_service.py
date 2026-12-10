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


@pytest.fixture
def service_interest(metadata_service):
    """Lead.Service_Interest__c, a custom field only some orgs have."""
    try:
        return metadata_service.get_field("Lead", "Service_Interest__c")
    except ValueError:
        pytest.skip("This org has no Lead Service Interest field (Service_Interest__c)")


@pytest.mark.metadata
def test_get_lead_field_metadata(service_interest):
    """Lead.Service_Interest__c is a multi-select picklist (org-specific)."""
    field = service_interest
    assert field["name"] == "Service_Interest__c"
    assert field["type"] == "multipicklist"


@pytest.mark.metadata
def test_get_lead_service_interest_values(service_interest):
    """Service Interest offers AI, Data, SAP, Salesforce, QE and Cloud (org-specific)."""
    values = [v["value"] for v in service_interest.get("picklistValues", []) if v.get("active")]
    assert {"AI", "Data", "SAP", "Salesforce", "QE", "Cloud"} <= set(values)


@pytest.mark.metadata
@pytest.mark.negative
def test_unknown_field_raises_clear_error(metadata_service):
    """Asking for a field that does not exist raises a clear error."""
    with pytest.raises(ValueError, match="not found"):
        metadata_service.get_field("Lead", "Does_Not_Exist__c")
