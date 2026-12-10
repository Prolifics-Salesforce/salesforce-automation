
def test_get_lead_field_metadata(metadata_service):

    field = metadata_service.get_field(
        "Lead",
        "Service_Interest__c"
    )

    assert field["name"] == "Service_Interest__c"
    assert field["type"] == "multipicklist"

    print("\nLead Service Interest metadata validated.")
    print("Field:", field["name"])
    print("Type:", field["type"])


def test_get_lead_service_interest_values(metadata_service):

    values = metadata_service.get_picklist_values(
        "Lead",
        "Service_Interest__c"
    )

    expected_values = {
        "AI",
        "Data",
        "SAP",
        "Salesforce",
        "QE",
        "Cloud"
    }

    assert expected_values.issubset(set(values))

    print("\nService Interest picklist values validated.")
    print("Values:", values)

