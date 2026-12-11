
import os
import requests

from framework.config.settings import settings
from framework.utilities.logger import get_logger


logger = get_logger(__name__)


class SalesforceAuth:

    def __init__(self, client_id=None, client_secret=None, login_url=None):
        """Credentials default to SF_CLIENT_ID / SF_CLIENT_SECRET / SF_LOGIN_URL;
        the portal passes a saved org's credentials explicitly."""

        self.client_id = client_id or os.getenv("SF_CLIENT_ID")
        self.client_secret = client_secret or os.getenv("SF_CLIENT_SECRET")

        self.login_url = (login_url or settings.login_url).rstrip("/")

        self.access_token = None
        self.instance_url = None
        self.user_id = None

    def authenticate(self):

        if not self.client_id or not self.client_secret:
            raise ValueError(
                "Salesforce Client ID or Client Secret is missing."
            )

        token_url = (
            f"{self.login_url}/services/oauth2/token"
        )

        payload = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret
        }

        logger.info("Starting Salesforce authentication")

        try:

            response = requests.post(
                token_url,
                data=payload,
                timeout=settings.timeout
            )

            response.raise_for_status()

            token_data = response.json()

            self.access_token = token_data["access_token"]
            self.instance_url = token_data["instance_url"]
            # Identity URL .../id/<org id>/<user id>: the user tests run as.
            self.user_id = (token_data.get("id") or "").rstrip("/").split("/")[-1] or None

            logger.info(
                "Salesforce authentication successful"
            )

            return {
                "access_token": self.access_token,
                "instance_url": self.instance_url
            }

        except requests.RequestException:

            logger.exception(
                "Salesforce authentication request failed"
            )

            raise

        except (ValueError, KeyError):

            logger.exception(
                "Invalid Salesforce authentication response"
            )

            raise


if __name__ == "__main__":

    auth = SalesforceAuth()

    result = auth.authenticate()

    print("Authentication successful!")
    print("Instance URL:", result["instance_url"])
    print("Access token received:", bool(result["access_token"]))
