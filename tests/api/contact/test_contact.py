"""Contact: CRUD, account relationship and field validation."""

import pytest

from framework.utilities.records import unique_email, unique_name
from framework.validators.salesforce_assertions import assert_sf_error


@pytest.mark.smoke
@pytest.mark.positive
def test_create_contact_under_account(sf_client, records, tag):
    """A contact created under an account is linked to it."""
    account_name = unique_name("Contact Parent", tag)
    account_id = records.create("Account", {"Name": account_name})
    email = unique_email(tag)
    contact_id = records.create("Contact", {
        "AccountId": account_id, "FirstName": "Lena", "LastName": "Park", "Email": email,
    })

    contact = sf_client.query(
        f"SELECT Name, Email, Account.Name FROM Contact WHERE Id = '{contact_id}'"
    )[0]
    assert contact["Name"] == "Lena Park"
    assert contact["Email"] == email
    assert contact["Account"]["Name"] == account_name


@pytest.mark.regression
@pytest.mark.positive
def test_move_contact_to_another_account(sf_client, records, tag):
    """Re-parenting a contact updates its AccountId."""
    first = records.create("Account", {"Name": unique_name("From", tag)})
    second = records.create("Account", {"Name": unique_name("To", tag)})
    contact_id = records.create("Contact", {"AccountId": first, "LastName": "Mover"})

    sf_client.update("Contact", contact_id, {"AccountId": second})

    assert sf_client.get_record("Contact", contact_id, ["AccountId"])["AccountId"] == second


@pytest.mark.regression
@pytest.mark.positive
def test_private_contact_without_account(sf_client, records):
    """A contact can exist without an account."""
    contact_id = records.create("Contact", {"LastName": "Independent"})
    assert sf_client.get_record("Contact", contact_id, ["AccountId"])["AccountId"] is None


@pytest.mark.negative
def test_contact_requires_last_name(sf_client):
    """Creating a contact without Last Name is rejected."""
    response = sf_client.post(f"{sf_client.api}/sobjects/Contact", {"FirstName": "Only"})
    assert_sf_error(response, 400, "REQUIRED_FIELD_MISSING", field="LastName")


@pytest.mark.negative
def test_contact_rejects_invalid_email(sf_client):
    """An invalid email address is rejected."""
    response = sf_client.post(f"{sf_client.api}/sobjects/Contact", {"LastName": "X", "Email": "x@"})
    assert_sf_error(response, 400, "INVALID_EMAIL_ADDRESS", field="Email")


@pytest.mark.negative
def test_contact_rejects_wrong_parent_type(sf_client, records, tag):
    """AccountId must point to an account, not to another object."""
    other_contact = records.create("Contact", {"LastName": "Not An Account"})
    response = sf_client.post(
        f"{sf_client.api}/sobjects/Contact", {"LastName": "Child", "AccountId": other_contact}
    )
    assert_sf_error(response, 400, "FIELD_INTEGRITY_EXCEPTION", field="AccountId")
