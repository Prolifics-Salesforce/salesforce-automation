"""Authentication and API access (OAuth 2.0 client credentials)."""

import os

import pytest
import requests

from framework.authentication.salesforce_auth import SalesforceAuth
from framework.config.settings import settings


@pytest.mark.smoke
@pytest.mark.security
def test_client_credentials_issue_access_token():
    """The Connected App signs in and receives a token and an https instance URL."""
    result = SalesforceAuth().authenticate()
    assert result["access_token"]
    assert result["instance_url"].startswith("https://")


@pytest.mark.negative
@pytest.mark.security
def test_wrong_client_secret_is_rejected():
    """A wrong client secret does not get a token."""
    response = requests.post(
        f"{settings.login_url.rstrip('/')}/services/oauth2/token",
        data={
            "grant_type": "client_credentials",
            "client_id": os.environ["SF_CLIENT_ID"],
            "client_secret": "definitely-not-the-secret",
        },
        timeout=settings.timeout,
    )
    assert response.status_code in (400, 401)
    assert "access_token" not in response.text
    assert response.json().get("error") in ("invalid_client", "invalid_grant")


@pytest.mark.negative
@pytest.mark.security
def test_api_call_without_token_is_rejected(sf_client):
    """REST calls without a bearer token get 401 INVALID_SESSION_ID."""
    response = requests.get(f"{sf_client.base_url}{sf_client.api}/sobjects", timeout=settings.timeout)
    assert response.status_code == 401
    assert response.json()[0]["errorCode"] == "INVALID_SESSION_ID"


@pytest.mark.negative
@pytest.mark.security
def test_api_call_with_forged_token_is_rejected(sf_client):
    """A made-up bearer token is rejected."""
    response = requests.get(
        f"{sf_client.base_url}{sf_client.api}/sobjects",
        headers={"Authorization": "Bearer 00Dforged!token"},
        timeout=settings.timeout,
    )
    assert response.status_code == 401


@pytest.mark.smoke
def test_configured_api_version_is_supported(sf_client):
    """The org supports the API version the tests use."""
    versions = [f"v{v['version']}" for v in sf_client.get("/services/data").json()]
    assert settings.api_version in versions, f"{settings.api_version} not in {versions[-5:]}"


@pytest.mark.smoke
def test_daily_api_requests_remaining(sf_client):
    """The org has daily API requests left (at least 5%)."""
    limits = sf_client.get(f"{sf_client.api}/limits").json()["DailyApiRequests"]
    print(f"Daily API requests: {limits['Remaining']} of {limits['Max']} remaining")
    assert limits["Remaining"] >= limits["Max"] * 0.05
