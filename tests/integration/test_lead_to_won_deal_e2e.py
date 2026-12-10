"""End-to-end use case: a new web lead is qualified, converted and won.

Business flow, checked against the org's own lead process:

  1. Marketing captures a Lead from the website; it starts in the org's
     default status
  2. Sales qualifies it through the org's statuses. Where the org guards
     its stages with validation rules (Contacted, Nurturing, MQL, SQL,
     Opportunity), each stage gets the data its rule demands and the first
     gate is shown to block a lead without it
  3. Sales converts the lead: Salesforce creates the customer Account, the
     Contact (as the deal's contact role) and the Opportunity
  4. The Opportunity reaches Qualification
  5. The Opportunity is Closed Won

Where the org has this project's custom automation it is checked too:
LeadTrigger's stage history and follow-up task (Lead_Stage_History__c) and
PursuitOpportunityTrigger's pursuit (Pursuit__c). Every record, including
those the conversion and automation created, is deleted afterwards.
"""

from datetime import date, timedelta

import pytest

from framework.utilities.records import unique_name
from framework.validators.salesforce_assertions import assert_sf_error


# The stage-gated qualification path and the data each stage's validation
# rule requires; used when the org has all of these statuses.
GATED_STAGES = [
    ("Contacted", {"Phone": "+1 415 555 0100"}),
    ("Nurturing", {"Service_Interest__c": "Salesforce;QE", "LeadSource": "Web"}),
    ("MQL", {"Industry": "Consulting"}),
    ("SQL", {"FirstName": "Priya", "Title": "Head of IT"}),
    ("Opportunity", {"Rating": "Hot", "AnnualRevenue": 2500000}),
]

def step(number, text):
    print(f"[step {number}] {text}")


@pytest.mark.integration
@pytest.mark.regression
def test_web_lead_is_qualified_converted_and_won(
    sf_client, records, org_objects, lead_statuses, convert_lead, qualified_details, tag,
):
    """New web lead -> qualified through the org's statuses -> converted -> Closed Won."""

    has_history = "Lead_Stage_History__c" in org_objects
    has_pursuit = "Pursuit__c" in org_objects
    gated = all(status in lead_statuses.all for status, _ in GATED_STAGES)
    company = unique_name("Northwind Labs", tag)

    # 1 ---------------------------------------------------------- capture
    step(1, "Capture a web lead")
    lead_id = records.create("Lead", {"LastName": "Sharma", "Company": company})
    lead = sf_client.get_record("Lead", lead_id, ["Status", "IsConverted"])
    assert (lead["Status"], lead["IsConverted"]) == (lead_statuses.default, False)
    print(f"  lead {lead_id} created in status {lead['Status']}")

    tasks = sf_client.query(f"SELECT Subject FROM Task WHERE WhoId = '{lead_id}'")
    subjects = {t["Subject"] for t in tasks}
    print(f"  follow-up tasks: {sorted(subjects) or 'none'}")
    if has_history:
        assert "Initial Lead Contact" in subjects, "LeadTrigger should create the first follow-up task"

    # 2 ---------------------------------------------------------- qualify
    if gated:
        step(2, "Qualify through the stage gates")
        first, _ = GATED_STAGES[0]
        response = sf_client.patch(f"{sf_client.api}/sobjects/Lead/{lead_id}", {"Status": first})
        assert_sf_error(response, 400, "FIELD_CUSTOM_VALIDATION_EXCEPTION")
        print(f"  {first} is blocked without the data its rule needs")
        path = GATED_STAGES
    else:
        step(2, "Qualify through the org's lead statuses")
        sf_client.update("Lead", lead_id, qualified_details)
        open_statuses = lead_statuses.open
        start = open_statuses.index(lead_statuses.default) if lead_statuses.default in open_statuses else -1
        path = [(status, {}) for status in open_statuses[start + 1:]]

    for status, required in path:
        sf_client.update("Lead", lead_id, {"Status": status, **required})
        assert sf_client.get_record("Lead", lead_id, ["Status"])["Status"] == status
        print(f"  -> {status}")

    if has_history and gated:
        history = sf_client.query(
            "SELECT Stage__c, Is_Current_Stage__c, Stage_Exit_Date__c FROM Lead_Stage_History__c "
            f"WHERE Lead__c = '{lead_id}' ORDER BY Stage_Entry_Date__c, CreatedDate"
        )
        stages = [h["Stage__c"] for h in history]
        visited = [s for i, s in enumerate(stages) if i == 0 or s != stages[i - 1]]
        print(f"  stage history: {' > '.join(visited)}")
        if len(visited) != len(stages):
            print(f"  note: {len(stages) - len(visited)} duplicate history row(s); "
                  "see tests/api/lead/test_lead_automation.py")
        assert visited == [lead_statuses.default] + [s for s, _ in GATED_STAGES]
        current = [h["Stage__c"] for h in history if h["Is_Current_Stage__c"]]
        assert current == [GATED_STAGES[-1][0]], f"exactly one current stage expected, got {current}"
        assert all(h["Stage_Exit_Date__c"] for h in history[:-1]), "closed stages need an exit date"

    # Fields conversion copies to the contact / account, where this org lets
    # the test user see them (field-level security differs between orgs).
    to_contact = ["LastName"] + [f for f in ("FirstName", "Title", "Phone") if f in qualified_details]
    to_account = [f for f in ("AnnualRevenue", "Industry") if f in qualified_details]
    lead = sf_client.get_record("Lead", lead_id, to_contact + to_account)

    # 3 ---------------------------------------------------------- convert
    step(3, f"Convert the lead (status {lead_statuses.converted})")
    deal_name = f"{company} - Salesforce QE rollout"
    converted = convert_lead(lead_id, opportunity_name=deal_name)
    account_id, contact_id, opportunity_id = (
        converted["account_id"], converted["contact_id"], converted["opportunity_id"])

    assert sf_client.get_record("Lead", lead_id, ["IsConverted"])["IsConverted"] is True
    account = sf_client.get_record("Account", account_id, ["Name"] + to_account)
    contact = sf_client.get_record("Contact", contact_id, ["AccountId"] + to_contact)
    assert account["Name"] == company
    assert {f: account[f] for f in to_account} == {f: lead[f] for f in to_account}
    assert contact["AccountId"] == account_id
    assert {f: contact[f] for f in to_contact} == {f: lead[f] for f in to_contact}

    sf_client.update("Opportunity", opportunity_id, {
        "CloseDate": (date.today() + timedelta(days=45)).isoformat(), "Amount": 180000,
    })
    deal = sf_client.query(
        "SELECT Name, AccountId, StageName, IsClosed, "
        "(SELECT ContactId, IsPrimary FROM OpportunityContactRoles) "
        f"FROM Opportunity WHERE Id = '{opportunity_id}'"
    )[0]
    assert (deal["Name"], deal["AccountId"], deal["IsClosed"]) == (deal_name, account_id, False)
    roles = (deal.get("OpportunityContactRoles") or {}).get("records", [])
    assert [r["ContactId"] for r in roles] == [contact_id], "the contact should be the deal's contact role"
    print(f"  account {account_id}, contact {contact_id}, opportunity {opportunity_id} in {deal['StageName']}")

    # 4 ---------------------------------------------------------- pursuit
    step(4, "Move the opportunity to Qualification")
    sf_client.update("Opportunity", opportunity_id, {"StageName": "Qualification"})
    assert sf_client.get_record("Opportunity", opportunity_id, ["StageName"])["StageName"] == "Qualification"
    if has_pursuit:
        pursuits = sf_client.query(
            f"SELECT Id, Stage__c, Account__c FROM Pursuit__c WHERE Opportunity__c = '{opportunity_id}'"
        )
        assert len(pursuits) == 1, f"PursuitOpportunityTrigger should open one pursuit, found {len(pursuits)}"
        assert pursuits[0]["Account__c"] == account_id
        print(f"  pursuit {pursuits[0]['Id']} opened in stage {pursuits[0]['Stage__c']}")

    # 5 ---------------------------------------------------------- won
    step(5, "Close the deal as won")
    sf_client.update("Opportunity", opportunity_id, {"StageName": "Closed Won"})
    won = sf_client.get_record("Opportunity", opportunity_id, ["IsClosed", "IsWon", "Probability"])
    assert won["IsClosed"] and won["IsWon"]
    assert won["Probability"] == 100
    if has_pursuit:
        pursuit = sf_client.query(
            f"SELECT Stage__c, Outcome__c, Handover_Date__c FROM Pursuit__c WHERE Opportunity__c = '{opportunity_id}'"
        )[0]
        assert pursuit["Stage__c"] == "Won/Handover"
        assert pursuit["Outcome__c"] == "Won"
        assert pursuit["Handover_Date__c"], "handover date should be stamped"
        print(f"  pursuit handed over on {pursuit['Handover_Date__c']}")
    print("Deal won. Cleaning up all records created by the test, the conversion and the org's automation.")
