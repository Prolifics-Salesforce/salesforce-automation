"""Opportunity: lifecycle (open, won, lost) and required fields."""

from datetime import date, timedelta

import pytest

from framework.utilities.records import unique_name
from framework.validators.salesforce_assertions import assert_sf_error


def close_date(days=30):
    return (date.today() + timedelta(days=days)).isoformat()


@pytest.fixture
def account_id(records, tag):
    return records.create("Account", {"Name": unique_name("Opp Account", tag)})


@pytest.mark.smoke
@pytest.mark.positive
def test_create_open_opportunity(sf_client, records, account_id, tag):
    """A new opportunity in Prospecting is open and not won."""
    opp_id = records.create("Opportunity", {
        "Name": unique_name("Deal", tag), "AccountId": account_id,
        "StageName": "Prospecting", "CloseDate": close_date(), "Amount": 50000,
    })

    opp = sf_client.get_record("Opportunity", opp_id, ["StageName", "IsClosed", "IsWon", "Amount", "Probability"])
    assert opp["StageName"] == "Prospecting"
    assert (opp["IsClosed"], opp["IsWon"]) == (False, False)
    assert opp["Amount"] == 50000
    assert 0 <= opp["Probability"] < 100


@pytest.mark.regression
@pytest.mark.positive
def test_closed_won_sets_won_and_full_probability(sf_client, records, account_id, tag):
    """Closed Won marks the opportunity closed, won, 100% probability."""
    opp_id = records.create("Opportunity", {
        "Name": unique_name("Deal", tag), "AccountId": account_id,
        "StageName": "Proposal/Price Quote", "CloseDate": close_date(),
    })

    sf_client.update("Opportunity", opp_id, {"StageName": "Closed Won"})

    opp = sf_client.get_record("Opportunity", opp_id, ["IsClosed", "IsWon", "Probability", "ForecastCategory"])
    assert (opp["IsClosed"], opp["IsWon"], opp["Probability"]) == (True, True, 100)
    assert opp["ForecastCategory"] == "Closed"


@pytest.mark.regression
@pytest.mark.positive
def test_closed_lost_sets_zero_probability(sf_client, records, account_id, tag):
    """Closed Lost marks the opportunity closed, not won, 0% probability."""
    opp_id = records.create("Opportunity", {
        "Name": unique_name("Deal", tag), "AccountId": account_id,
        "StageName": "Negotiation/Review", "CloseDate": close_date(),
    })

    sf_client.update("Opportunity", opp_id, {"StageName": "Closed Lost"})

    opp = sf_client.get_record("Opportunity", opp_id, ["IsClosed", "IsWon", "Probability", "ForecastCategory"])
    assert (opp["IsClosed"], opp["IsWon"], opp["Probability"]) == (True, False, 0)
    assert opp["ForecastCategory"] == "Omitted"


@pytest.mark.regression
@pytest.mark.positive
def test_pipeline_amount_by_stage(sf_client, records, account_id, tag):
    """An aggregate SOQL query sums amounts per stage for the account."""
    for stage, amount in (("Prospecting", 1000), ("Prospecting", 2500), ("Qualification", 4000)):
        records.create("Opportunity", {
            "Name": unique_name("Pipe", tag), "AccountId": account_id,
            "StageName": stage, "CloseDate": close_date(), "Amount": amount,
        })

    rows = sf_client.query(
        f"SELECT StageName, SUM(Amount) total FROM Opportunity WHERE AccountId = '{account_id}' GROUP BY StageName"
    )
    assert {r["StageName"]: r["total"] for r in rows} == {"Prospecting": 3500, "Qualification": 4000}


@pytest.mark.negative
def test_opportunity_requires_stage(sf_client, tag):
    """Creating an opportunity without a stage is rejected."""
    response = sf_client.post(
        f"{sf_client.api}/sobjects/Opportunity", {"Name": unique_name("Deal", tag), "CloseDate": close_date()}
    )
    assert_sf_error(response, 400, "REQUIRED_FIELD_MISSING", field="StageName")


@pytest.mark.negative
def test_opportunity_requires_close_date(sf_client, tag):
    """Creating an opportunity without a close date is rejected."""
    response = sf_client.post(
        f"{sf_client.api}/sobjects/Opportunity", {"Name": unique_name("Deal", tag), "StageName": "Prospecting"}
    )
    assert_sf_error(response, 400, "REQUIRED_FIELD_MISSING", field="CloseDate")


@pytest.mark.negative
def test_opportunity_rejects_invalid_date(sf_client, tag):
    """A close date that is not a date is rejected."""
    response = sf_client.post(
        f"{sf_client.api}/sobjects/Opportunity",
        {"Name": unique_name("Deal", tag), "StageName": "Prospecting", "CloseDate": "next week"},
    )
    assert response.status_code == 400
    assert response.json()[0]["errorCode"] in ("JSON_PARSER_ERROR", "INVALID_TYPE_ON_FIELD_IN_RECORD")
