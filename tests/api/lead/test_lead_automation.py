"""Lead automation (this org's LeadTrigger): stage history and follow-up tasks.

Each status change should add exactly one stage-history row and create each
follow-up task once. These tests skip on orgs without that automation.
"""

import pytest

from framework.utilities.records import unique_name


@pytest.fixture
def automation(org_objects):
    if "Lead_Stage_History__c" not in org_objects:
        pytest.skip("This org has no Lead stage-history automation")


def history_of(sf_client, lead_id):
    return sf_client.query(
        "SELECT Stage__c, Is_Current_Stage__c, Stage_Exit_Date__c FROM Lead_Stage_History__c "
        f"WHERE Lead__c = '{lead_id}' ORDER BY Stage_Entry_Date__c, CreatedDate"
    )


@pytest.mark.regression
@pytest.mark.positive
def test_new_lead_starts_stage_history(sf_client, records, automation, tag):
    """Creating a lead opens one current history row for its first stage."""
    lead_id = records.create("Lead", {"LastName": "History", "Company": unique_name("Auto", tag)})

    history = history_of(sf_client, lead_id)
    assert [(h["Stage__c"], h["Is_Current_Stage__c"]) for h in history] == [("New", True)]


@pytest.mark.regression
@pytest.mark.positive
def test_new_lead_gets_initial_contact_task(sf_client, records, automation, tag):
    """Creating a lead creates the 'Initial Lead Contact' task for its owner."""
    lead_id = records.create("Lead", {"LastName": "Task", "Company": unique_name("Auto", tag)})

    tasks = sf_client.query(f"SELECT Subject, Priority FROM Task WHERE WhoId = '{lead_id}'")
    initial = [t for t in tasks if t["Subject"] == "Initial Lead Contact"]
    assert len(initial) == 1
    assert initial[0]["Priority"] == "High"


@pytest.mark.regression
@pytest.mark.parametrize("path", [
    [("Contacted", {"Phone": "+1 415 555 0120"})],
    [("Contacted", {"Phone": "+1 415 555 0121"}),
     ("Nurturing", {"Service_Interest__c": "SAP", "LeadSource": "Webinar"})],
    [("MQL", {"Service_Interest__c": "AI", "Industry": "Education", "Phone": "+1 415 555 0122"})],
], ids=["to-Contacted", "to-Nurturing", "to-MQL"])
def test_each_stage_change_adds_exactly_one_history_row(sf_client, records, automation, tag, path):
    """Every status change adds one history row; the previous one is closed."""
    lead_id = records.create("Lead", {"LastName": "Path", "Company": unique_name("Auto", tag)})
    for status, fields in path:
        sf_client.update("Lead", lead_id, {"Status": status, **fields})

    history = history_of(sf_client, lead_id)
    stages = [h["Stage__c"] for h in history]
    expected = ["New"] + [status for status, _ in path]
    assert stages == expected, (
        f"Stage history should be {' > '.join(expected)} but is {' > '.join(stages)} "
        "(duplicate rows mean the Lead automation ran twice for one change)"
    )
    assert [h["Is_Current_Stage__c"] for h in history] == [False] * (len(history) - 1) + [True]


@pytest.mark.regression
def test_contacted_creates_discussion_task_once(sf_client, records, automation, tag):
    """Moving New -> Contacted creates one 'Complete Initial Discussion' task."""
    lead_id = records.create("Lead", {"LastName": "Once", "Company": unique_name("Auto", tag)})
    sf_client.update("Lead", lead_id, {"Status": "Contacted", "Email": f"once.{tag}@example.com"})

    tasks = sf_client.query(
        f"SELECT Id FROM Task WHERE WhoId = '{lead_id}' AND Subject = 'Complete Initial Discussion'"
    )
    assert len(tasks) == 1, f"expected 1 'Complete Initial Discussion' task, found {len(tasks)}"
