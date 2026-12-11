"""Starting runs, the same way for a person, a schedule and a CI token."""

from backend import apex, catalog, connections, db, sn_instances, worker
from framework.config.settings import settings


def org_ref(creds):
    """The org itself (its id, or 'env'), not 'the default', so a run keeps
    using the same org even if the default changes while it runs."""
    if not creds:
        return None
    return creds.get("db_id") or connections.ENV_ID


def start_api_run(modules=None, nodeids=None, marker=None, connection_id=None,
                  trigger="Portal", started_by=None, schedule_id=None, platform="salesforce"):
    """Plan a test run in batches and record it as running.

    platform "salesforce" runs the API tests against a Salesforce org;
    "servicenow" runs the ServiceNow tests against an instance (run kind
    "sn"; connection_id is then the instance id).
    Raises ValueError for a bad selection, db.RunInProgress when another
    run is active. The caller hands the run to a worker (worker.kick).
    """
    platform = catalog.platform_of(platform)
    _, label, selection = catalog.build_selection(modules=modules, marker=marker, nodeids=nodeids,
                                                  platform=platform)
    tests = catalog.collect(platform=platform)["tests"]
    if platform == catalog.SERVICENOW:
        creds = sn_instances.resolve(connection_id)
        ids = worker.plan_nodeids(tests, selection["modules"], selection["nodeids"], selection["marker"])
        if not ids:
            raise ValueError("No tests match this selection")
        plan = worker.new_plan(ids, db.test_durations(ids))
        selection["connection_id"] = sn_instances.ref(creds)
        selection["platform"] = platform
        environment = creds.get("environment") or "servicenow"
        return db.start_run(label, selection, trigger, environment, creds, kind="sn",
                            plan=plan, schedule_id=schedule_id, started_by=started_by)
    creds = connections.resolve(connection_id)
    ids = worker.plan_nodeids(tests, selection["modules"], selection["nodeids"], selection["marker"])
    if not ids:
        raise ValueError("No tests match this selection")
    plan = worker.new_plan(ids, db.test_durations(ids))
    selection["connection_id"] = org_ref(creds)
    environment = (creds or {}).get("environment") or settings.environment
    return db.start_run(label, selection, trigger, environment, creds, kind="pytest",
                        plan=plan, schedule_id=schedule_id, started_by=started_by)


def start_apex_run(connection_id=None, tests=None, run_local_tests=False, run_all=False,
                   suite_ids=None, trigger="Portal", started_by=None, schedule_id=None):
    return apex.start(connection_id, tests=tests, run_local_tests=run_local_tests, run_all=run_all,
                      suite_ids=suite_ids, trigger=trigger, started_by=started_by,
                      schedule_id=schedule_id)


def start_deploy_check(connection_id=None, trigger="Portal", started_by=None, schedule_id=None,
                       test_level="RunLocalTests"):
    from backend import deploycheck
    return deploycheck.start(connection_id, trigger=trigger, started_by=started_by,
                             schedule_id=schedule_id, test_level=test_level)


def start_from_selection(kind, selection, connection_id, trigger, started_by=None, schedule_id=None):
    """Start a run described the way schedules store it."""
    selection = selection or {}
    if kind in ("pytest", "sn"):
        return start_api_run(selection.get("modules"), selection.get("nodeids"), selection.get("marker"),
                             connection_id, trigger, started_by, schedule_id,
                             platform="servicenow" if kind == "sn" else "salesforce")
    if kind == "apex":
        return start_apex_run(connection_id, selection.get("tests"), bool(selection.get("run_local_tests")),
                              bool(selection.get("run_all")), selection.get("suite_ids"),
                              trigger, started_by, schedule_id)
    if kind == "deploy":
        return start_deploy_check(connection_id, trigger, started_by, schedule_id,
                                  selection.get("test_level") or "RunLocalTests")
    raise ValueError(f"Unknown run type: {kind}")
