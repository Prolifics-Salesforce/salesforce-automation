
import pytest

from framework.clients.salesforce_client import SalesforceClient
from framework.services.metadata_service import MetadataService
from framework.utilities.logger import get_logger


logger = get_logger(__name__)


@pytest.fixture(scope="session")
def sf_client():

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
