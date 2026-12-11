from xml.etree import ElementTree
from xml.sax.saxutils import escape as xml_escape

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


_PARTNER = "{urn:partner.soap.sforce.com}"


class LeadConversionError(AssertionError):
    """Salesforce refused to convert a lead (reported as a test failure)."""


class WritesBlocked(Exception):
    """A request that would change data was refused (production safety)."""


# Requests that change nothing in the org's data even though they are not
# GETs: SOQL, starting / aborting Apex test runs and signing in.
_ALWAYS_ALLOWED = ("/query", "/tooling/runTestsAsynchronous", "/tooling/runTestsSynchronous",
                   "/sobjects/ApexTestQueueItem/", "/services/oauth2/")


class SalesforceClient:

    def __init__(self, credentials=None):
        """credentials: {"client_id", "client_secret", "login_url", "api_version"}
        for a specific org; without it, the SF_* settings (.env) are used."""

        self.session = requests.Session()
        self.timeout = settings.timeout

        self.base_url = None
        creds = credentials or {}
        self.api_version = creds.get("api_version") or settings.api_version
        self.auth = SalesforceAuth(creds.get("client_id"), creds.get("client_secret"), creds.get("login_url"))

        # Set (to a reason) to refuse requests that would change records,
        # e.g. on a production org; see block_writes().
        self.writes_blocked = None

        logger.info("Salesforce API client initialized")

    def block_writes(self, reason):
        """Refuse every request that could create, change or delete data."""
        self.writes_blocked = reason

    def _check_write(self, method, endpoint):
        if not self.writes_blocked or method == "GET":
            return
        if any(part in endpoint for part in _ALWAYS_ALLOWED):
            return
        raise WritesBlocked(self.writes_blocked)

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
        return f"/services/data/{self.api_version}"

    @property
    def user_id(self):
        """Id of the Salesforce user the API calls run as."""
        return self.auth.user_id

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

    def convert_lead(self, lead_id, converted_status, opportunity_name=None, create_opportunity=True,
                     owner_id=None):
        """Convert a lead as the "Convert" button does: returns the new
        account, contact and (unless create_opportunity is False) opportunity Ids.
        owner_id: user to own the new records (required when a queue owns the lead).

        The REST API has no lead conversion, so this uses the SOAP API's
        convertLead with the same OAuth session. A duplicate rule that only
        warns is saved through, as when sales clicks "Save anyway".
        Raises LeadConversionError with Salesforce's message when refused.
        """
        self._check_write("POST", "/services/Soap/convertLead")
        token = self.session.headers.get("Authorization", "").removeprefix("Bearer ")
        version = self.api_version.lstrip("v")
        fields = [
            ("convertedStatus", converted_status),
            ("doNotCreateOpportunity", "false" if create_opportunity else "true"),
            ("leadId", lead_id),
        ]
        if create_opportunity and opportunity_name:
            fields.append(("opportunityName", opportunity_name))
        if owner_id:
            fields.append(("ownerId", owner_id))
        fields.append(("sendNotificationEmail", "false"))
        body = "".join(f"<p:{k}>{xml_escape(str(v))}</p:{k}>" for k, v in fields)
        envelope = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            'xmlns:p="urn:partner.soap.sforce.com">'
            f"<s:Header><p:SessionHeader><p:sessionId>{xml_escape(token)}</p:sessionId></p:SessionHeader>"
            "<p:DuplicateRuleHeader><p:allowSave>true</p:allowSave></p:DuplicateRuleHeader></s:Header>"
            f"<s:Body><p:convertLead><p:leadConverts>{body}</p:leadConverts></p:convertLead></s:Body>"
            "</s:Envelope>"
        )
        logger.info("Converting lead %s to status %s", lead_id, converted_status)
        response = self.session.post(
            f"{self.base_url}/services/Soap/u/{version}",
            data=envelope.encode("utf-8"),
            headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": '""'},
            timeout=self.timeout,
        )
        try:
            root = ElementTree.fromstring(response.content)
        except ElementTree.ParseError:
            raise LeadConversionError(f"HTTP {response.status_code}: {response.text[:300]}") from None

        fault = root.find(".//faultstring")
        if fault is not None:
            raise LeadConversionError(fault.text or f"HTTP {response.status_code}")
        result = root.find(f".//{_PARTNER}result")
        if result is None:
            raise LeadConversionError(f"HTTP {response.status_code}: no result in the response")

        def text(name):
            node = result.find(f"{_PARTNER}{name}")
            return node.text if node is not None and node.text else None

        if text("success") != "true":
            errors = "; ".join(
                f"{e.findtext(f'{_PARTNER}statusCode') or ''}: {e.findtext(f'{_PARTNER}message') or ''}"
                for e in result.findall(f"{_PARTNER}errors")
            )
            raise LeadConversionError(errors or "Lead conversion was refused")
        return {
            "account_id": text("accountId"),
            "contact_id": text("contactId"),
            "opportunity_id": text("opportunityId"),
        }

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

        self._check_write(method, endpoint)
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
