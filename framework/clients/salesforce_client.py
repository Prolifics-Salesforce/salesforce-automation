import requests

from framework.config.settings import settings
from framework.authentication.salesforce_auth import SalesforceAuth
from framework.utilities.logger import get_logger


logger = get_logger(__name__)


class SalesforceApiError(AssertionError):
    """A Salesforce call that was expected to succeed did not.

    Subclasses AssertionError so pytest reports it as a test failure with
    the Salesforce error code and message, not as a crash.
    """

    def __init__(self, response, action):
        self.response = response
        self.status_code = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = response.text[:500]
        self.body = body
        detail = body
        if isinstance(body, list) and body and isinstance(body[0], dict):
            detail = "; ".join(
                f"{e.get('errorCode')}: {e.get('message')}" for e in body
            )
        super().__init__(f"{action} failed with HTTP {response.status_code}: {detail}")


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

    def set_connection(self, instance_url, access_token):

        self.base_url = instance_url.rstrip("/")

        self.session.headers.update({
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json"
        })

        logger.info("Salesforce API connection configured")

    @property
    def api(self):
        """REST base path for the configured API version."""
        return f"/services/data/{settings.api_version}"

    # --------------------------------------------------
    # HTTP methods (return the raw response)
    # --------------------------------------------------

    def get(self, endpoint, params=None):
        return self._request("GET", endpoint, params=params)

    def post(self, endpoint, data=None, headers=None):
        return self._request("POST", endpoint, json=data, headers=headers)

    def patch(self, endpoint, data=None):
        return self._request("PATCH", endpoint, json=data)

    def delete(self, endpoint, params=None):
        return self._request("DELETE", endpoint, params=params)

    # --------------------------------------------------
    # Record helpers (raise SalesforceApiError on failure)
    # --------------------------------------------------

    def create(self, sobject, fields, allow_duplicates=False):
        """Create a record and return its Id.

        allow_duplicates: save even when a duplicate rule warns (like
        "Save anyway" in the UI); rules that block still block.
        """
        headers = {"Sforce-Duplicate-Rule-Header": "allowSave=true"} if allow_duplicates else None
        response = self.post(f"{self.api}/sobjects/{sobject}", fields, headers=headers)
        if response.status_code != 201:
            raise SalesforceApiError(response, f"Create {sobject}")
        return response.json()["id"]

    def get_record(self, sobject, record_id, fields=None):
        params = {"fields": ",".join(fields)} if fields else None
        response = self.get(f"{self.api}/sobjects/{sobject}/{record_id}", params)
        if response.status_code != 200:
            raise SalesforceApiError(response, f"Read {sobject} {record_id}")
        return response.json()

    def update(self, sobject, record_id, fields):
        response = self.patch(f"{self.api}/sobjects/{sobject}/{record_id}", fields)
        if response.status_code != 204:
            raise SalesforceApiError(response, f"Update {sobject} {record_id}")

    def delete_record(self, sobject, record_id):
        response = self.delete(f"{self.api}/sobjects/{sobject}/{record_id}")
        if response.status_code not in (204, 404):
            raise SalesforceApiError(response, f"Delete {sobject} {record_id}")

    def query(self, soql):
        """Run SOQL and return every record (follows pagination)."""
        response = self.get(f"{self.api}/query", {"q": soql})
        if response.status_code != 200:
            raise SalesforceApiError(response, "SOQL query")
        data = response.json()
        records = data["records"]
        while not data.get("done", True) and data.get("nextRecordsUrl"):
            response = self.get(data["nextRecordsUrl"])
            if response.status_code != 200:
                raise SalesforceApiError(response, "SOQL query (next page)")
            data = response.json()
            records.extend(data["records"])
        return records

    def create_many(self, sobject, records, all_or_none=True):
        """Create up to 200 records in one sObject Collections call."""
        payload = {
            "allOrNone": all_or_none,
            "records": [{"attributes": {"type": sobject}, **r} for r in records],
        }
        response = self.post(f"{self.api}/composite/sobjects", payload)
        if response.status_code != 200:
            raise SalesforceApiError(response, f"Create {len(records)} {sobject}")
        return response.json()

    def delete_many(self, record_ids):
        """Delete up to 200 records in one sObject Collections call."""
        if not record_ids:
            return []
        response = self.delete(
            f"{self.api}/composite/sobjects",
            {"ids": ",".join(record_ids), "allOrNone": "false"},
        )
        if response.status_code != 200:
            raise SalesforceApiError(response, f"Delete {len(record_ids)} records")
        return response.json()

    # --------------------------------------------------
    # Common request handler
    # --------------------------------------------------

    def _request(self, method, endpoint, **kwargs):

        if not self.base_url:
            raise RuntimeError(
                "Salesforce connection is not configured. "
                "Call connect() first."
            )

        url = endpoint if endpoint.startswith("http") else f"{self.base_url}{endpoint}"

        logger.info("Sending %s request to %s", method, endpoint)

        try:
            response = self.session.request(
                method=method, url=url, timeout=self.timeout, **kwargs
            )

            # Access tokens expire; sign in again once and retry.
            if response.status_code == 401 and self.auth.client_id:
                logger.info("Access token rejected; re-authenticating")
                self.connect()
                response = self.session.request(
                    method=method, url=url, timeout=self.timeout, **kwargs
                )

            logger.info("Received response with status code: %s", response.status_code)
            return response

        except requests.RequestException:
            logger.exception("Salesforce API request failed: %s", endpoint)
            raise

    def close(self):

        self.session.close()

        logger.info("Salesforce API client session closed")
