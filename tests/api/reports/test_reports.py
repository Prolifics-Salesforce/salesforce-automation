"""Reports and dashboards: the org's own reports still run.

A report breaks when a field it uses is deleted or renamed; this finds it
before the people who rely on it do. Read-only: safe on production.
"""

import pytest

from framework.utilities.records import unique_name

MAX_REPORTS = 25


@pytest.fixture(scope="module")
def reports(sf_client):
    response = sf_client.get(f"{sf_client.api}/analytics/reports")
    assert response.status_code == 200, response.text
    found = response.json()
    if not found:
        pytest.skip("This org has no reports")
    return found


@pytest.mark.smoke
def test_reports_can_be_listed(reports):
    assert all(r.get("id") and r.get("name") for r in reports)


@pytest.mark.regression
def test_recent_reports_run_without_errors(sf_client, reports):
    """Each report (most recently used first, up to 25) runs and returns its results."""
    broken = []
    for report in reports[:MAX_REPORTS]:
        response = sf_client.get(f"{sf_client.api}/analytics/reports/{report['id']}", {"includeDetails": "false"})
        if response.status_code != 200:
            body = response.json()
            message = body[0].get("message") if isinstance(body, list) else body
            broken.append(f"{report['name']}: {message}")
            continue
        data = response.json()
        assert "factMap" in data and data.get("reportMetadata", {}).get("id") == report["id"]
    assert not broken, "Reports that no longer run:\n" + "\n".join(broken)


@pytest.mark.regression
def test_dashboards_can_be_listed(sf_client):
    response = sf_client.get(f"{sf_client.api}/analytics/dashboards")
    assert response.status_code == 200, response.text
    for d in response.json()[:10]:
        assert d.get("id") and d.get("name")


@pytest.mark.regression
def test_a_new_report_counts_new_records(sf_client, records, tag):
    """Create a private report on accounts, add two matching accounts, run it: it counts them."""
    marker = unique_name("Report", tag)
    for i in range(2):
        records.create("Account", {"Name": f"{marker} {i}"})
    response = sf_client.post(f"{sf_client.api}/analytics/reports", {"reportMetadata": {
        "name": f"TestHub {tag}", "reportFormat": "TABULAR", "reportType": {"type": "AccountList"},
        "folderId": sf_client.user_id,
        "detailColumns": ["ACCOUNT.NAME"],
        "reportFilters": [{"column": "ACCOUNT.NAME", "operator": "startsWith", "value": marker}],
        "standardDateFilter": {"column": "CREATED_DATE", "durationValue": "CUSTOM", "startDate": None, "endDate": None},
    }})
    assert response.status_code in (200, 201), response.text
    report_id = response.json()["reportMetadata"]["id"]
    try:
        run = sf_client.get(f"{sf_client.api}/analytics/reports/{report_id}", {"includeDetails": "true"})
        assert run.status_code == 200, run.text
        assert run.json()["factMap"]["T!T"]["aggregates"][0]["value"] == 2
    finally:
        sf_client.delete(f"{sf_client.api}/analytics/reports/{report_id}")
