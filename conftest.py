import os

import pytest

from framework.clients.salesforce_client import SalesforceClient, WritesBlocked
from framework.services.metadata_service import MetadataService
from framework.utilities.logger import get_logger
from framework.utilities.records import RecordTracker, run_tag


logger = get_logger(__name__)

# Records the org's own automation (Apex triggers) creates under test data
# through lookup fields. Only objects that exist in the org are used.
AUTOMATION_CHILDREN = {
    "Lead": [("Lead_Stage_History__c", "Lead__c")],
    "Opportunity": [("Pursuit__c", "Opportunity__c")],
}

PRODUCTION_WRITES_OFF = (
    "Production org: tests that create or change records are off. To run them, turn on "
    "'Allow tests that create records' for this org in Settings (or set SF_ALLOW_PRODUCTION_WRITES=1)."
)


def is_production(sf_client):
    """A live production org: not a sandbox and not a Developer Edition org."""
    org = sf_client.query("SELECT OrganizationType, IsSandbox FROM Organization")[0]
    return not org["IsSandbox"] and org["OrganizationType"] != "Developer Edition"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """A test stopped by the production guard is reported as skipped, with the reason."""
    outcome = yield
    if call.excinfo is not None and call.excinfo.errisinstance(WritesBlocked):
        report = outcome.get_result()
        report.outcome = "skipped"
        report.longrepr = (str(item.path), item.location[1] or 0, f"Skipped: {call.excinfo.value}")


@pytest.fixture(scope="session")
def sf_client():
    """Signed-in Salesforce REST client shared by the whole run."""

    if not (os.getenv("SF_CLIENT_ID") and os.getenv("SF_CLIENT_SECRET") and os.getenv("SF_LOGIN_URL")):
        pytest.fail(
            "No Salesforce org is configured. Add one in the portal under "
            "Settings > Salesforce orgs, or set SF_CLIENT_ID / SF_CLIENT_SECRET / "
            "SF_LOGIN_URL / SF_API_VERSION in .env.",
            pytrace=False,
        )

    logger.info("Initializing shared Salesforce API client")
    client = SalesforceClient()

    try:
        client.connect()
        logger.info("Shared Salesforce API client is ready")
        if os.getenv("SF_ALLOW_PRODUCTION_WRITES") != "1" and is_production(client):
            logger.info("Production org: requests that change data are blocked")
            client.block_writes(PRODUCTION_WRITES_OFF)
        yield client
    finally:
        client.close()
        logger.info("Shared Salesforce API client session ended")


@pytest.fixture(scope="session")
def metadata_service(sf_client):
    logger.info("Initializing shared metadata service")
    return MetadataService(sf_client)


@pytest.fixture(scope="session")
def org_objects(sf_client):
    """API names of every object in the org."""
    response = sf_client.get(f"{sf_client.api}/sobjects")
    response.raise_for_status()
    return {o["name"] for o in response.json()["sobjects"]}


@pytest.fixture
def records(sf_client, org_objects):
    """Create records through this; they are deleted when the test ends."""
    children = {
        parent: [(c, f) for c, f in pairs if c in org_objects]
        for parent, pairs in AUTOMATION_CHILDREN.items()
    }
    tracker = RecordTracker(sf_client, children)
    yield tracker
    failures = tracker.cleanup()
    if failures:
        logger.warning("%d record(s) could not be cleaned up", len(failures))


@pytest.fixture
def tag():
    """Unique tag for names in this test, e.g. 'TestHub Lead k3f9x2'."""
    return run_tag()


class LeadStatuses:
    """This org's lead process, read from its Lead Status setup."""

    def __init__(self, rows):
        self.rows = rows
        self.all = [r["ApiName"] for r in rows]
        self.open = [r["ApiName"] for r in rows if not r["IsConverted"]]
        self.converted = next((r["ApiName"] for r in rows if r["IsConverted"]), None)
        self.default = next((r["ApiName"] for r in rows if r["IsDefault"]), None)


@pytest.fixture(scope="session")
def lead_statuses(sf_client):
    """The org's lead statuses in process order: .open, .converted, .default."""
    return LeadStatuses(sf_client.query(
        "SELECT ApiName, MasterLabel, IsConverted, IsDefault, SortOrder FROM LeadStatus ORDER BY SortOrder"
    ))


@pytest.fixture
def convert_lead(sf_client, records, lead_statuses):
    """Convert a lead to the org's converted status; the account, contact and
    opportunity it creates are deleted when the test ends."""
    if not lead_statuses.converted:
        pytest.skip("This org has no converted lead status")

    def convert(lead_id, opportunity_name=None, create_opportunity=True):
        # Converted records must be owned by a user; when the org's automation
        # has handed the lead to a queue, give them to the user running the tests.
        lead = sf_client.get_record("Lead", lead_id, ["OwnerId", "CreatedById"])
        owner = None if lead["OwnerId"].startswith("005") else lead["CreatedById"]
        result = sf_client.convert_lead(
            lead_id, lead_statuses.converted, opportunity_name, create_opportunity, owner_id=owner)
        for sobject, key in (("Account", "account_id"), ("Contact", "contact_id"), ("Opportunity", "opportunity_id")):
            if result[key]:
                records.add(sobject, result[key])
        return result

    return convert


# What sales knows about a lead by the time it is qualified. Service Interest
# is a custom field some orgs have; their conversion rules require it.
QUALIFIED_LEAD = {
    "FirstName": "Priya", "Title": "Head of IT", "Phone": "+1 415 555 0100",
    "Industry": "Consulting", "Rating": "Hot", "AnnualRevenue": 2500000, "LeadSource": "Web",
    "Service_Interest__c": "Salesforce;QE",
}


@pytest.fixture
def qualified_details(metadata_service):
    """QUALIFIED_LEAD limited to the fields and picklist values this org has."""
    fields = {f["name"]: f for f in metadata_service.get_object_metadata("Lead")["fields"]}
    details = {}
    for name, value in QUALIFIED_LEAD.items():
        field = fields.get(name)
        if not field or not field["updateable"]:
            continue
        if field["type"] in ("picklist", "multipicklist"):
            offered = {p["value"] for p in field.get("picklistValues", []) if p.get("active")}
            value = ";".join(v for v in value.split(";") if v in offered)
            if not value:
                continue
        details[name] = value
    return details
