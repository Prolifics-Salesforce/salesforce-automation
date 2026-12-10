"""Account: CRUD, relationships and bulk operations."""

import pytest

from framework.utilities.records import unique_name
from framework.validators.salesforce_assertions import assert_sf_error, assert_status


@pytest.mark.smoke
@pytest.mark.positive
def test_create_and_read_account(sf_client, records, tag):
    """An account is created and its fields read back."""
    name = unique_name("Account", tag)
    account_id = records.create("Account", {"Name": name, "Industry": "Banking", "NumberOfEmployees": 250})

    account = sf_client.get_record("Account", account_id, ["Name", "Industry", "NumberOfEmployees"])
    assert (account["Name"], account["Industry"], account["NumberOfEmployees"]) == (name, "Banking", 250)


@pytest.mark.regression
@pytest.mark.positive
def test_update_account(sf_client, records, tag):
    """Updating an account changes only the fields sent."""
    account_id = records.create("Account", {"Name": unique_name("Account", tag), "Industry": "Banking"})

    sf_client.update("Account", account_id, {"Phone": "+44 20 7946 0000", "Website": "https://example.com"})

    account = sf_client.get_record("Account", account_id, ["Industry", "Phone", "Website"])
    assert account["Industry"] == "Banking"
    assert account["Phone"] == "+44 20 7946 0000"
    assert account["Website"] == "https://example.com"


@pytest.mark.regression
@pytest.mark.positive
def test_account_lists_its_contacts(sf_client, records, tag):
    """A parent-child SOQL query returns the account's contacts."""
    account_id = records.create("Account", {"Name": unique_name("Account", tag)})
    for last_name in ("Adams", "Baker"):
        records.create("Contact", {"AccountId": account_id, "LastName": last_name})

    account = sf_client.query(
        f"SELECT Name, (SELECT LastName FROM Contacts ORDER BY LastName) FROM Account WHERE Id = '{account_id}'"
    )[0]
    assert [c["LastName"] for c in account["Contacts"]["records"]] == ["Adams", "Baker"]


@pytest.mark.regression
@pytest.mark.positive
def test_deleting_account_deletes_its_contacts(sf_client, records, tag):
    """Contacts are deleted together with their account."""
    account_id = records.create("Account", {"Name": unique_name("Account", tag)})
    contact_id = records.create("Contact", {"AccountId": account_id, "LastName": "Cascade"})

    sf_client.delete_record("Account", account_id)

    assert_status(sf_client.get(f"{sf_client.api}/sobjects/Contact/{contact_id}"), 404, "Read contact")
    records.forget(account_id)
    records.forget(contact_id)


@pytest.mark.negative
def test_account_requires_name(sf_client):
    """Creating an account without a name is rejected."""
    response = sf_client.post(f"{sf_client.api}/sobjects/Account", {"Industry": "Banking"})
    assert_sf_error(response, 400, "REQUIRED_FIELD_MISSING", field="Name")


@pytest.mark.negative
def test_account_rejects_malformed_id(sf_client):
    """Reading an account with a malformed Id returns 404 NOT_FOUND."""
    response = sf_client.get(f"{sf_client.api}/sobjects/Account/not-an-id")
    assert_status(response, 404, "Read malformed id")


@pytest.mark.bulk
def test_bulk_create_and_delete_accounts(sf_client, tag):
    """25 accounts are created and deleted in one call each (sObject Collections)."""
    names = [unique_name(f"Bulk {i:02d}", tag) for i in range(25)]
    results = sf_client.create_many("Account", [{"Name": n} for n in names])
    ids = [r["id"] for r in results if r["success"]]
    try:
        assert len(ids) == 25, [r for r in results if not r["success"]]
        id_list = ", ".join(f"'{i}'" for i in ids)
        rows = sf_client.query(f"SELECT Id FROM Account WHERE Id IN ({id_list})")
        assert len(rows) == 25
    finally:
        deleted = sf_client.delete_many(ids)
    assert all(d["success"] for d in deleted)


@pytest.mark.bulk
@pytest.mark.negative
def test_bulk_create_is_all_or_none(sf_client, tag):
    """With allOrNone, one invalid record rolls back the whole batch."""
    batch = [{"Name": unique_name("Atomic", tag)}, {"Industry": "Banking"}, {"Name": unique_name("Atomic", tag)}]
    results = sf_client.create_many("Account", batch, all_or_none=True)

    assert not any(r["success"] for r in results)
    leftovers = sf_client.query(f"SELECT Id FROM Account WHERE Name LIKE 'TestHub Atomic {tag}'")
    assert leftovers == []
