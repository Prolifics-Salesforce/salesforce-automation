
import requests

from framework.config.settings import settings
from framework.authentication.salesforce_auth import SalesforceAuth
from framework.utilities.logger import get_logger


logger = get_logger(__name__)


class SalesforceClient:

    def __init__(self):

        self.session = requests.Session()
        self.timeout = settings.timeout

        self.base_url = None
        self.auth = SalesforceAuth()

        logger.info("Salesforce API client initialized")

    # --------------------------------------------------
    # Salesforce connection
    # --------------------------------------------------

    def connect(self):

        auth_details = self.auth.authenticate()

        self.set_connection(
            instance_url=auth_details["instance_url"],
            access_token=auth_details["access_token"]
        )

        logger.info("Salesforce API client connected successfully")

    # --------------------------------------------------
    # Configure connection
    # --------------------------------------------------

    def set_connection(self, instance_url, access_token):

        self.base_url = instance_url.rstrip("/")

        self.session.headers.update({
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json"
        })

        logger.info("Salesforce API connection configured")

    # --------------------------------------------------
    # HTTP methods
    # --------------------------------------------------

    def get(self, endpoint, params=None):

        return self._request(
            method="GET",
            endpoint=endpoint,
            params=params
        )

    def post(self, endpoint, data=None):

        return self._request(
            method="POST",
            endpoint=endpoint,
            json=data
        )

    def patch(self, endpoint, data=None):

        return self._request(
            method="PATCH",
            endpoint=endpoint,
            json=data
        )

    def delete(self, endpoint):

        return self._request(
            method="DELETE",
            endpoint=endpoint
        )

    # --------------------------------------------------
    # Common request handler
    # --------------------------------------------------

    def _request(self, method, endpoint, **kwargs):

        if not self.base_url:
            raise RuntimeError(
                "Salesforce connection is not configured. "
                "Call connect() first."
            )

        url = f"{self.base_url}{endpoint}"

        logger.info(
            "Sending %s request to %s",
            method,
            endpoint
        )

        try:

            response = self.session.request(
                method=method,
                url=url,
                timeout=self.timeout,
                **kwargs
            )

            logger.info(
                "Received response with status code: %s",
                response.status_code
            )

            return response

        except requests.RequestException:

            logger.exception(
                "Salesforce API request failed: %s",
                endpoint
            )

            raise

    # --------------------------------------------------
    # Close session
    # --------------------------------------------------

    def close(self):

        self.session.close()

        logger.info("Salesforce API client session closed")
