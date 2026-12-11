"""Deletes test records left behind in Salesforce.

Tests delete what they create when they end. When a test is stopped
partway (its batch ran out of time, or the run was aborted) that cleanup
never runs, so the worker sweeps each org about once an hour: records
named with the test prefix ("TestHub ..."), created by the integration
user the tests run as, more than an hour ago. Nothing a person created
is touched, and nothing is swept while a run is using the org.
"""

from backend import appsettings, connections, db
from framework.clients.salesforce_client import SalesforceClient
from framework.utilities.logger import get_logger
from framework.utilities.records import PREFIX


logger = get_logger(__name__)

SWEEP_EVERY_S = 3600
MIN_AGE_HOURS = 1

# Object -> field holding the test name. Children first (deleted first).
TARGETS = [
    ("OpportunityLineItem", None),
    ("QuoteLineItem", None),
    ("Quote", "Name"),
    ("CampaignMember", None),
    ("Task", "Subject"),
    ("Case", "Subject"),
    ("Opportunity", "Name"),
    ("Contact", "Name"),
    ("Lead", "Name"),
    ("Campaign", "Name"),
    ("PricebookEntry", None),
    ("Product2", "Name"),
    ("Pricebook2", "Name"),
    ("Account", "Name"),
]


def _orgs():
    for conn in connections.list_connections():
        if conn.get("is_production") and not conn.get("allow_writes"):
            continue  # tests never write there
        yield conn


def sweep_org(conn_id, min_age_hours=MIN_AGE_HOURS):
    """Delete leftover test records in one org. Returns {object: count}."""
    creds = connections.resolve(conn_id)
    sf = SalesforceClient(credentials=creds)
    sf.connect()
    user_id = sf.user_id
    if not user_id:
        raise RuntimeError("Could not tell which Salesforce user the tests run as")
    available = {o["name"] for o in sf.get(f"{sf.api}/sobjects").json().get("sobjects", [])}
    deleted = {}
    for sobject, field in TARGETS:
        if sobject not in available or not field:
            continue
        soql = (
            f"SELECT Id FROM {sobject} WHERE {field} LIKE '{PREFIX} %' "
            f"AND CreatedById = '{user_id}' "
            f"AND CreatedDate < {_hours_ago(min_age_hours)} LIMIT 2000"
        )
        try:
            ids = [r["Id"] for r in sf.query(soql)]
        except Exception as exc:
            logger.warning("Sweeper could not query %s: %s", sobject, exc)
            continue
        removed = 0
        for start in range(0, len(ids), 200):
            chunk = ids[start:start + 200]
            try:
                results = sf.delete_many(chunk)
            except Exception as exc:
                logger.warning("Sweeper could not delete %s records: %s", sobject, exc)
                continue
            removed += sum(1 for r in results if r.get("success"))
        if removed:
            deleted[sobject] = removed
    return deleted


def _hours_ago(hours):
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def sweep_all(min_age_hours=MIN_AGE_HOURS):
    report = {}
    for conn in _orgs():
        try:
            report[conn["name"]] = sweep_org(conn["id"], min_age_hours)
        except Exception as exc:
            logger.warning("Sweeper skipped %s: %s", conn["name"], exc)
            report[conn["name"]] = f"error: {exc}"
    return report


def maybe_sweep():
    """Sweep at most once an hour, and never while a run is using an org."""
    if db.running_runs():
        return "a run is in progress"
    if not appsettings.claim_interval("sweeper_last", SWEEP_EVERY_S):
        return "not due"
    report = sweep_all()
    try:
        from backend import sn_instances
        report.update(sn_instances.sweep_all())
    except Exception as exc:
        logger.exception("ServiceNow sweep failed")
        report["ServiceNow"] = f"error: {exc}"
    try:
        from backend import activity
        activity.prune()
    except Exception:
        logger.exception("Could not prune the activity log")
    removed = {k: v for k, v in report.items() if v}
    if removed:
        from backend import activity
        activity.record_system("sweeper.cleaned", detail=removed)
    return report
