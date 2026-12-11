"""API tests for the Incident table."""
import pytest

from snow.settings import TEST_PREFIX
from snow.client import wait_for

pytestmark = [pytest.mark.api, pytest.mark.writes]


def test_create_incident(sn, cleanup):
    inc = sn.create("incident", {"short_description": f"{TEST_PREFIX} create test"})
    cleanup("incident", inc["sys_id"])

    assert inc["number"].startswith("INC")
    rec = sn.get("incident", inc["sys_id"])
    assert rec["state"] == "1"  # 1 = New
    assert rec["short_description"] == f"{TEST_PREFIX} create test"


def test_update_incident_to_in_progress(sn, cleanup):
    inc = sn.create("incident", {"short_description": f"{TEST_PREFIX} update test"})
    cleanup("incident", inc["sys_id"])

    sn.update("incident", inc["sys_id"], {"state": "2"})  # 2 = In Progress
    assert sn.get("incident", inc["sys_id"])["state"] == "2"


# Out-of-box priority lookup. Change the expected values if your instance is customised.
@pytest.mark.parametrize(
    "impact, urgency, expected_priority",
    [
        ("1", "1", "1"),
        ("1", "2", "2"),
        ("2", "2", "3"),
        ("2", "3", "4"),
        ("3", "3", "4"),
    ],
)
def test_priority_matrix(sn, cleanup, impact, urgency, expected_priority):
    inc = sn.create(
        "incident",
        {"short_description": f"{TEST_PREFIX} priority {impact}/{urgency}",
         "impact": impact, "urgency": urgency},
    )
    cleanup("incident", inc["sys_id"])
    assert sn.get("incident", inc["sys_id"])["priority"] == expected_priority


@pytest.mark.skip(reason="Enable once you know which group your assignment rule sets")
def test_p1_gets_assignment_group(sn, cleanup):
    inc = sn.create(
        "incident",
        {"short_description": f"{TEST_PREFIX} assignment", "impact": "1", "urgency": "1"},
    )
    cleanup("incident", inc["sys_id"])

    # Async logic: poll until the field is filled
    group = wait_for(
        lambda: sn.get("incident", inc["sys_id"])["assignment_group"],
        timeout=60,
        message="Assignment group was never set",
    )
    assert group