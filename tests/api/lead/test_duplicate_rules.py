"""Duplicate management: the org's active duplicate rules catch duplicates.

With the Sforce-Duplicate-Rule-Header allowSave=false, Salesforce reports a
duplicate whatever the rule's action (block or alert), the way the UI shows
the "possible duplicate" warning. With allowSave=true an alert-only rule
lets the save through ("Save anyway").
"""

import pytest

from framework.utilities.records import unique_email, unique_name


@pytest.fixture(scope="module")
def lead_rules(sf_client):
    rules = sf_client.query(
        "SELECT DeveloperName, MasterLabel FROM DuplicateRule WHERE SobjectType = 'Lead' AND IsActive = true"
    )
    if not rules:
        pytest.skip("This org has no active Lead duplicate rule")
    return {r["DeveloperName"] for r in rules}


def try_create(sf_client, sobject, fields, allow_save):
    return sf_client.post(f"{sf_client.api}/sobjects/{sobject}", fields,
                          headers={"Sforce-Duplicate-Rule-Header": f"allowSave={'true' if allow_save else 'false'}",
                                   "Sforce-Auto-Assign": "FALSE"})


def duplicate_error(response):
    body = response.json()
    assert response.status_code == 400, f"expected the duplicate to be reported, got {response.status_code}: {body}"
    [error] = body
    assert error["errorCode"] == "DUPLICATES_DETECTED", error
    return error


@pytest.mark.regression
@pytest.mark.negative
def test_same_email_is_reported_as_duplicate(sf_client, records, lead_rules, tag):
    email = unique_email(tag)
    records.create("Lead", {"LastName": "Original", "Company": unique_name("Dup Email", tag), "Email": email})

    response = try_create(sf_client, "Lead", {"LastName": "Copy", "Company": unique_name("Other Co", tag), "Email": email},
                          allow_save=False)
    if response.status_code == 201:
        records.add("Lead", response.json()["id"])
        pytest.fail("A second lead with the same email was saved without any duplicate warning")
    error = duplicate_error(response)
    matched = [m for r in error.get("duplicateResult", {}).get("matchResults", []) for m in r.get("matchRecords", [])]
    assert matched, "The duplicate warning should name the existing lead"


@pytest.mark.regression
@pytest.mark.negative
def test_same_name_and_company_is_reported_as_duplicate(sf_client, records, lead_rules, tag):
    company = unique_name("Dup Co", tag)
    records.create("Lead", {"FirstName": "Rita", "LastName": f"Dup{tag}", "Company": company})
    response = try_create(sf_client, "Lead", {"FirstName": "Rita", "LastName": f"Dup{tag}", "Company": company},
                          allow_save=False)
    if response.status_code == 201:
        records.add("Lead", response.json()["id"])
        pytest.fail("A lead with the same name and company was saved without any duplicate warning")
    duplicate_error(response)


@pytest.mark.regression
def test_save_anyway_works_for_alert_only_rules(sf_client, records, lead_rules, tag):
    """'Save anyway': rules that only warn let the user keep the duplicate."""
    email = unique_email(tag)
    records.create("Lead", {"LastName": "First", "Company": unique_name("Save Anyway", tag), "Email": email})
    response = try_create(sf_client, "Lead", {"LastName": "Second", "Company": unique_name("Save Anyway 2", tag),
                                              "Email": email}, allow_save=True)
    if response.status_code == 400 and response.json()[0]["errorCode"] == "DUPLICATES_DETECTED":
        pytest.skip("The matching rule blocks duplicates (no 'save anyway' in this org)")
    assert response.status_code == 201, response.text
    records.add("Lead", response.json()["id"])


@pytest.mark.regression
@pytest.mark.positive
def test_different_people_are_not_duplicates(sf_client, records, lead_rules, tag):
    records.create("Lead", {"FirstName": "Ana", "LastName": f"Uniq{tag}", "Company": unique_name("Uniq A", tag),
                            "Email": unique_email(tag + "a")})
    response = try_create(sf_client, "Lead", {"FirstName": "Ben", "LastName": f"Other{tag}",
                                              "Company": unique_name("Uniq B", tag), "Email": unique_email(tag + "b")},
                          allow_save=False)
    assert response.status_code == 201, f"A clearly different lead was reported as a duplicate: {response.text}"
    records.add("Lead", response.json()["id"])
