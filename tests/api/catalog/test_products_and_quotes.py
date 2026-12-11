"""Products, price books and quotes: what a deal is made of.

A product needs a standard price before it can go in a custom price book;
opportunity amount and quote totals add up from their line items.
"""

import pytest

from framework.utilities.records import unique_name


@pytest.fixture(scope="module")
def standard_book(sf_client):
    rows = sf_client.query("SELECT Id, IsActive FROM Pricebook2 WHERE IsStandard = true")
    if not rows:
        pytest.skip("No standard price book")
    return rows[0]["Id"]


@pytest.fixture
def product(sf_client, records, standard_book, tag):
    """A product priced 1,000 in the standard price book and 900 in a TestHub price book."""
    product_id = records.create("Product2", {"Name": unique_name("Consulting Day", tag), "ProductCode": f"TH-{tag}",
                                             "IsActive": True, "Family": None})
    # Price book entries go with their product (deleting the product removes
    # them), so only the product and the price book are registered for cleanup.
    standard_entry = sf_client.create("PricebookEntry", {"Pricebook2Id": standard_book, "Product2Id": product_id,
                                                        "UnitPrice": 1000, "IsActive": True})
    book_id = records.create("Pricebook2", {"Name": unique_name("Partner Prices", tag), "IsActive": True})
    entry_id = sf_client.create("PricebookEntry", {"Pricebook2Id": book_id, "Product2Id": product_id,
                                                 "UnitPrice": 900, "IsActive": True, "UseStandardPrice": False})
    return {"product_id": product_id, "book_id": book_id, "entry_id": entry_id, "standard_entry": standard_entry}


@pytest.mark.regression
@pytest.mark.negative
def test_custom_price_needs_a_standard_price_first(sf_client, records, tag):
    product_id = records.create("Product2", {"Name": unique_name("No Std Price", tag), "IsActive": True})
    book_id = records.create("Pricebook2", {"Name": unique_name("Lonely Book", tag), "IsActive": True})
    response = sf_client.post(f"{sf_client.api}/sobjects/PricebookEntry",
                              {"Pricebook2Id": book_id, "Product2Id": product_id, "UnitPrice": 10, "IsActive": True})
    assert response.status_code == 400
    assert response.json()[0]["errorCode"] == "STANDARD_PRICE_NOT_DEFINED"


@pytest.mark.regression
@pytest.mark.positive
def test_opportunity_amount_adds_up_from_products(sf_client, records, product, tag):
    account_id = records.create("Account", {"Name": unique_name("Buyer", tag)})
    opp_id = records.create("Opportunity", {"Name": unique_name("Product Deal", tag), "AccountId": account_id,
                                            "StageName": "Prospecting", "CloseDate": "2030-01-31",
                                            "Pricebook2Id": product["book_id"]})
    records.create("OpportunityLineItem", {"OpportunityId": opp_id, "PricebookEntryId": product["entry_id"],
                                           "Quantity": 3, "UnitPrice": 900})
    records.create("OpportunityLineItem", {"OpportunityId": opp_id, "PricebookEntryId": product["entry_id"],
                                           "Quantity": 2, "UnitPrice": 810})
    opp = sf_client.get_record("Opportunity", opp_id, ["Amount", "HasOpportunityLineItem"])
    assert opp["HasOpportunityLineItem"] is True
    assert opp["Amount"] == pytest.approx(3 * 900 + 2 * 810)


@pytest.mark.regression
@pytest.mark.negative
def test_products_must_come_from_the_opportunitys_price_book(sf_client, records, product, standard_book, tag):
    opp_id = records.create("Opportunity", {"Name": unique_name("Wrong Book", tag), "StageName": "Prospecting",
                                            "CloseDate": "2030-01-31", "Pricebook2Id": product["book_id"]})
    response = sf_client.post(f"{sf_client.api}/sobjects/OpportunityLineItem", {
        "OpportunityId": opp_id, "PricebookEntryId": product["standard_entry"], "Quantity": 1, "UnitPrice": 1000})
    if response.status_code == 201:
        records.add("OpportunityLineItem", response.json()["id"])
    assert response.status_code == 400, "A product from another price book was added to the opportunity"


@pytest.mark.regression
@pytest.mark.positive
def test_quote_totals_add_up(sf_client, records, product, org_objects, tag):
    if "Quote" not in org_objects:
        pytest.skip("Quotes are not enabled in this org (Setup > Quote Settings)")
    opp_id = records.create("Opportunity", {"Name": unique_name("Quoted Deal", tag), "StageName": "Proposal/Price Quote",
                                            "CloseDate": "2030-01-31", "Pricebook2Id": product["book_id"]})
    quote_id = records.create("Quote", {"Name": unique_name("Quote", tag), "OpportunityId": opp_id,
                                        "Pricebook2Id": product["book_id"], "Status": "Draft"})
    records.create("QuoteLineItem", {"QuoteId": quote_id, "PricebookEntryId": product["entry_id"],
                                     "Product2Id": product["product_id"], "Quantity": 4, "UnitPrice": 900})
    quote = sf_client.get_record("Quote", quote_id, ["Subtotal", "TotalPrice", "LineItemCount", "QuoteNumber"])
    assert quote["QuoteNumber"]
    assert (quote["LineItemCount"], quote["Subtotal"], quote["TotalPrice"]) == (1, 3600, 3600)
