import os

import pytest

from framework.clients.salesforce_client import SalesforceClient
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
