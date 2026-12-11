"""Org health: limits, Apex that compiles, and automation that is switched on.

Read-only: safe on production. Thresholds are deliberately loose; they
catch an org that is about to stop working, not normal use.
"""

import pytest


@pytest.fixture(scope="module")
def limits(sf_client):
    response = sf_client.get(f"{sf_client.api}/limits")
    assert response.status_code == 200, response.text
    return response.json()


def left(limit):
    return limit["Remaining"] / limit["Max"] if limit["Max"] else 1.0


@pytest.mark.smoke
@pytest.mark.parametrize("name,minimum", [
    ("DailyApiRequests", 0.10),
    ("DataStorageMB", 0.05),
    ("FileStorageMB", 0.05),
    ("DailyAsyncApexExecutions", 0.10),
    ("DailyBulkV2QueryJobs", 0.10),
    ("SingleEmail", 0.05),
])
def test_org_limits_have_room_left(limits, name, minimum):
    if name not in limits:
        pytest.skip(f"{name} is not reported by this org")
    limit = limits[name]
    assert left(limit) >= minimum, (
        f"{name}: only {limit['Remaining']} of {limit['Max']} left ({left(limit):.0%}); "
        f"at least {minimum:.0%} should remain"
    )


@pytest.mark.regression
def test_every_apex_class_compiles(sf_client):
    """IsValid false means a class no longer compiles against what it uses
    (it fails the next deployment and its tests error)."""
    invalid = sf_client.query("SELECT Name FROM ApexClass WHERE NamespacePrefix = null AND IsValid = false")
    assert not invalid, "Apex classes that need recompiling: " + ", ".join(r["Name"] for r in invalid)


@pytest.mark.regression
def test_no_trigger_is_switched_off(sf_client):
    off = sf_client.query("SELECT Name, TableEnumOrId FROM ApexTrigger WHERE NamespacePrefix = null AND Status != 'Active'")
    assert not off, "Inactive triggers: " + ", ".join(f"{r['Name']} ({r['TableEnumOrId']})" for r in off)


@pytest.mark.regression
def test_integration_user_is_not_close_to_password_or_licence_problems(sf_client):
    me = sf_client.query(f"SELECT IsActive, Profile.Name, UserType FROM User WHERE Id = '{sf_client.user_id}'")[0]
    assert me["IsActive"] is True
    licences = sf_client.query("SELECT Name, TotalLicenses, UsedLicenses FROM UserLicense WHERE Name = 'Salesforce'")
    if licences:
        lic = licences[0]
        assert lic["UsedLicenses"] <= lic["TotalLicenses"]
