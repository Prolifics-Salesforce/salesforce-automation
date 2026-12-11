"""Volume: many records at once, the way data loads and integrations work.

- sObject Collections: 200 records in one call, all-or-none.
- Bulk API 2.0: an ingest job of 1,000 records, then a bulk query.
- Triggers handle 200 records in one save without hitting governor limits
  (the org's automation must be "bulkified").
"""

import csv
import io
import time

import pytest

from framework.utilities.records import PREFIX, run_tag, unique_name

pytestmark = pytest.mark.bulk


def wait_for_job(sf_client, path, timeout=180):
    deadline = time.monotonic() + timeout
    while True:
        response = sf_client.get(path)
        assert response.status_code == 200, response.text
        job = response.json()
        if job["state"] in ("JobComplete", "Failed", "Aborted"):
            return job
        assert time.monotonic() < deadline, f"Bulk job still {job['state']} after {timeout} s"
        time.sleep(3)


def delete_in_chunks(sf_client, ids):
    for i in range(0, len(ids), 200):
        sf_client.delete_many(ids[i:i + 200])


@pytest.mark.regression
def test_200_records_in_one_call(sf_client, records, tag):
    rows = [{"Name": unique_name(f"Bulk {i:03d}", tag)} for i in range(200)]
    results = sf_client.create_many("Account", rows)
    ids = [r["id"] for r in results if r.get("success")]
    for i in ids:
        records.add("Account", i)
    assert len(ids) == 200, [r.get("errors") for r in results if not r.get("success")][:3]
    count = sf_client.query(f"SELECT COUNT(Id) n FROM Account WHERE Name LIKE '{PREFIX} Bulk % {tag}'")[0]["n"]
    assert count == 200


@pytest.mark.regression
@pytest.mark.negative
def test_one_bad_record_rolls_back_the_whole_call(sf_client, records, tag):
    """allOrNone: a single invalid record means none are saved."""
    rows = [{"Name": unique_name(f"Atomic {i}", tag)} for i in range(5)] + [{"Name": ""}]
    response = sf_client.post(f"{sf_client.api}/composite/sobjects", {
        "allOrNone": True, "records": [{"attributes": {"type": "Account"}, **r} for r in rows]})
    results = response.json()
    for r in results:
        if r.get("success"):
            records.add("Account", r["id"])
    assert not any(r.get("success") for r in results)
    assert sf_client.query(f"SELECT COUNT(Id) n FROM Account WHERE Name LIKE '{PREFIX} Atomic % {tag}'")[0]["n"] == 0


@pytest.mark.regression
def test_bulk_api_ingest_and_query(sf_client, tag):
    """Bulk API 2.0: load 1,000 accounts, read them back with a bulk query, delete them."""
    rows = 1000
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["Name", "Description"])
    for i in range(rows):
        writer.writerow([unique_name(f"BulkLoad {i:04d}", tag), "Loaded by the TestHub bulk test"])

    jobs = f"{sf_client.api}/jobs/ingest"
    response = sf_client.post(jobs, {"object": "Account", "operation": "insert", "lineEnding": "LF",
                                     "contentType": "CSV"})
    assert response.status_code == 200, response.text
    job_id = response.json()["id"]
    created = []
    try:
        upload = sf_client.session.put(f"{sf_client.base_url}{jobs}/{job_id}/batches", data=out.getvalue().encode(),
                                       headers={"Content-Type": "text/csv"}, timeout=120)
        assert upload.status_code == 201, upload.text
        assert sf_client.patch(f"{jobs}/{job_id}", {"state": "UploadComplete"}).status_code == 200
        job = wait_for_job(sf_client, f"{jobs}/{job_id}")
        results = sf_client.session.get(f"{sf_client.base_url}{jobs}/{job_id}/successfulResults", timeout=120)
        created = [row["sf__Id"] for row in csv.DictReader(io.StringIO(results.text))]
        assert job["state"] == "JobComplete", job.get("errorMessage")
        assert (job["numberRecordsProcessed"], job["numberRecordsFailed"]) == (rows, 0)
        assert len(created) == rows

        query = sf_client.post(f"{sf_client.api}/jobs/query", {
            "operation": "query", "query": f"SELECT Id FROM Account WHERE Name LIKE '{PREFIX} BulkLoad % {tag}'"})
        assert query.status_code == 200, query.text
        qjob = wait_for_job(sf_client, f"{sf_client.api}/jobs/query/{query.json()['id']}")
        assert qjob["state"] == "JobComplete" and qjob["numberRecordsProcessed"] == rows
    finally:
        if created:
            delete_in_chunks(sf_client, created)
        else:
            leftover = [r["Id"] for r in sf_client.query(
                f"SELECT Id FROM Account WHERE Name LIKE '{PREFIX} BulkLoad % {tag}'")]
            delete_in_chunks(sf_client, leftover)


@pytest.mark.regression
def test_lead_automation_handles_200_leads_in_one_save(sf_client, records, org_objects):
    """Triggers must be bulkified: 200 leads in one save each get their history row and tasks."""
    if "Lead_Stage_History__c" not in org_objects:
        pytest.skip("This org has no Lead stage-history automation")
    tag = run_tag()
    rows = [{"LastName": f"Bulk {i:03d}", "Company": unique_name(f"Bulk Lead {i:03d}", tag),
             "Email": f"testhub.bulk{i}.{tag}@example.com"} for i in range(200)]
    response = sf_client.post(f"{sf_client.api}/composite/sobjects", {
        "allOrNone": True, "records": [{"attributes": {"type": "Lead"}, **r} for r in rows]},
        headers={"Sforce-Duplicate-Rule-Header": "allowSave=true"})
    results = response.json()
    ids = [r["id"] for r in results if isinstance(r, dict) and r.get("success")]
    for i in ids:
        records.add("Lead", i)
    assert len(ids) == 200, f"Saving 200 leads at once failed (governor limit?): {results[:2]}"
    id_list = ", ".join(f"'{i}'" for i in ids)
    history = sf_client.query(f"SELECT COUNT(Id) n FROM Lead_Stage_History__c WHERE Lead__c IN ({id_list})")[0]["n"]
    assert history == 200
