"""Test-data helpers: unique names and guaranteed cleanup.

Every record a test creates is registered with a RecordTracker and deleted
when the test ends (pass or fail), newest first so children go before
parents. Records are named with a "TestHub" prefix and a run tag so any
leftovers are easy to find:  SELECT Id FROM Account WHERE Name LIKE 'TestHub%'
"""

import random
import string
import time

from framework.utilities.logger import get_logger


logger = get_logger(__name__)

PREFIX = "TestHub"


def run_tag():
    """Short unique tag, e.g. 'k3f9x2', for record names in one run."""
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=6))


def unique_name(label, tag=None):
    return f"{PREFIX} {label} {tag or run_tag()}"


def unique_email(tag=None):
    # example.com is reserved for documentation: mail to it is never delivered.
    return f"testhub.{tag or run_tag()}.{int(time.time())}@example.com"


class RecordTracker:
    """children: {"Lead": [("Lead_Stage_History__c", "Lead__c")], ...}
    Records that org automation creates under a parent through a lookup
    (lookups are not cascade-deleted); removed before the parent."""

    def __init__(self, sf_client, children=None):
        self.sf_client = sf_client
        self.children = children or {}
        self._records = []  # (sobject, id)

    def add(self, sobject, record_id):
        self._records.append((sobject, record_id))
        return record_id

    def create(self, sobject, fields, allow_duplicates=False):
        """Create a record and register it for cleanup."""
        return self.add(sobject, self.sf_client.create(sobject, fields, allow_duplicates))

    def forget(self, record_id):
        self._records = [r for r in self._records if r[1] != record_id]

    def cleanup(self):
        """Delete everything created, newest first, in as few calls as possible."""
        if not self._records:
            return []
        failures = []

        by_type = {}
        for sobject, record_id in self._records:
            by_type.setdefault(sobject, []).append(record_id)

        # Records org automation hung under our parents (lookups don't cascade).
        child_ids = []
        for parent, pairs in self.children.items():
            parents = by_type.get(parent)
            if not parents:
                continue
            id_list = ", ".join(f"'{i}'" for i in parents)
            for child, field in pairs:
                try:
                    rows = self.sf_client.query(f"SELECT Id FROM {child} WHERE {field} IN ({id_list})")
                    child_ids.extend(r["Id"] for r in rows)
                except Exception as exc:
                    failures.append(f"{child} under {parent}: {exc}")

        pending = child_ids + [record_id for _, record_id in reversed(self._records)]
        # A batch is validated as a whole, so a parent can be refused while
        # its children are deleted in the same call; retry what is left.
        for attempt in range(3):
            retry, errors = [], {}
            for start in range(0, len(pending), 200):
                chunk = pending[start:start + 200]
                try:
                    results = self.sf_client.delete_many(chunk)
                except Exception as exc:
                    failures.append(f"{len(chunk)} records: {exc}")
                    continue
                for record_id, result in zip(chunk, results):
                    codes = {e.get("statusCode") for e in result.get("errors", [])}
                    # Already gone (e.g. cascade-deleted with its parent) is fine.
                    if result.get("success") or codes & {"ENTITY_IS_DELETED", "INVALID_CROSS_REFERENCE_KEY"}:
                        continue
                    retry.append(record_id)
                    errors[record_id] = result.get("errors")
            if not retry:
                break
            pending = retry
        else:
            failures.extend(f"{record_id}: {errors[record_id]}" for record_id in retry)

        self._records.clear()
        for failure in failures:
            logger.warning("Cleanup failed for %s", failure)
        return failures
