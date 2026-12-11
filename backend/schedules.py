"""Scheduled runs (nightly regression, hourly smoke, weekly Apex...).

A schedule stores what to run (API tests, Apex tests or a deploy check),
on which org, and when:
  {"type": "hourly", "every": 1-12, "minute": 0-59}
  {"type": "daily", "time": "HH:MM", "days": [0..6]}   0 = Monday; all days if omitted
in the schedule's time zone. The background tick starts due schedules. Only
one run happens at a time, so a schedule that comes due while another run
is going waits for it and then starts.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend import db
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

KINDS = ("pytest", "apex", "deploy", "sn")
CLAIM_S = 120


def _zone(name):
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Unknown time zone: {name}") from exc


def validate_frequency(freq):
    if not isinstance(freq, dict):
        raise ValueError("Frequency is missing")
    kind = freq.get("type")
    if kind == "hourly":
        every = int(freq.get("every") or 1)
        minute = int(freq.get("minute") or 0)
        if not 1 <= every <= 12 or not 0 <= minute <= 59:
            raise ValueError("Hourly schedules run every 1-12 hours at minute 0-59")
        return {"type": "hourly", "every": every, "minute": minute}
    if kind == "daily":
        try:
            hh, mm = (int(x) for x in str(freq.get("time") or "").split(":"))
        except ValueError:
            raise ValueError("Time must look like 02:30") from None
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise ValueError("Time must look like 02:30")
        days = sorted({int(d) for d in (freq.get("days") or range(7))})
        if not days or any(d < 0 or d > 6 for d in days):
            raise ValueError("Choose at least one day")
        return {"type": "daily", "time": f"{hh:02d}:{mm:02d}", "days": days}
    raise ValueError("Frequency type must be 'hourly' or 'daily'")


def next_run(freq, tz_name, after=None):
    """The first time strictly after `after` (UTC) the schedule is due."""
    zone = _zone(tz_name)
    after = (after or datetime.now(timezone.utc)).astimezone(zone)
    if freq["type"] == "hourly":
        candidate = after.replace(minute=freq["minute"], second=0, microsecond=0)
        if candidate <= after:
            candidate += timedelta(hours=1)
        while candidate.hour % freq["every"]:
            candidate += timedelta(hours=1)
        return candidate.astimezone(timezone.utc)
    hh, mm = (int(x) for x in freq["time"].split(":"))
    day = after.date()
    for offset in range(0, 8):
        d = day + timedelta(days=offset)
        candidate = datetime(d.year, d.month, d.day, hh, mm, tzinfo=zone)
        if candidate > after and candidate.weekday() in freq["days"]:
            return candidate.astimezone(timezone.utc)
    raise ValueError("Could not work out the next run time")


def describe(freq):
    if freq["type"] == "hourly":
        every = "every hour" if freq["every"] == 1 else f"every {freq['every']} hours"
        return f"{every} at :{freq['minute']:02d}"
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    days = freq["days"]
    when = ("every day" if len(days) == 7 else "weekdays" if days == [0, 1, 2, 3, 4]
            else ", ".join(names[d] for d in days))
    return f"{when} at {freq['time']}"


def _clean(body):
    name = (body.get("name") or "").strip()
    if not name or len(name) > 80:
        raise ValueError("Give the schedule a name of 1-80 characters")
    kind = body.get("kind")
    if kind not in KINDS:
        raise ValueError("Choose what to run: API tests, Apex tests or a deploy check")
    freq = validate_frequency(body.get("frequency"))
    tz_name = body.get("timezone") or "UTC"
    _zone(tz_name)
    selection = body.get("selection") or {}
    if not isinstance(selection, dict):
        raise ValueError("Selection is invalid")
    _check_selection(kind, selection, body.get("connection_id"))
    return {"name": name, "kind": kind, "frequency": freq, "timezone": tz_name,
            "selection": selection, "connection_id": body.get("connection_id") or None,
            "enabled": bool(body.get("enabled", True))}


def _check_selection(kind, selection, connection_id):
    """Reject a selection that could never start (unknown tests or org)."""
    from backend import catalog, connections, sn_instances

    if kind == "sn":
        sn_instances.resolve(connection_id)  # raises for an unknown instance
        catalog.build_selection(modules=selection.get("modules"), marker=selection.get("marker"),
                                nodeids=selection.get("nodeids"), platform="servicenow")
        return
    connections.resolve(connection_id)  # raises for an unknown org
    if kind == "pytest":
        catalog.build_selection(modules=selection.get("modules"), marker=selection.get("marker"),
                                nodeids=selection.get("nodeids"))
    elif kind == "apex":
        if not (selection.get("run_local_tests") or selection.get("run_all")
                or selection.get("tests") or selection.get("suite_ids")):
            raise ValueError("Choose Apex classes, a suite, all local tests or all tests")


def _public(row):
    row = dict(row)
    row["description"] = describe(row["frequency"])
    return row


def list_all():
    if not db.is_enabled():
        return []
    db.ensure_schema()
    with db._connect() as conn:
        rows = conn.execute(
            """
            SELECT s.*, r.status AS last_status
            FROM schedules s LEFT JOIN test_runs r ON r.id = s.last_run_id
            ORDER BY s.enabled DESC, s.next_run_at NULLS LAST, s.id
            """
        ).fetchall()
    return [_public(r) for r in rows]


def get(schedule_id):
    with db._connect() as conn:
        row = conn.execute("SELECT * FROM schedules WHERE id = %s", (schedule_id,)).fetchone()
    if not row:
        raise ValueError("Schedule not found")
    return _public(row)


def create(body, created_by=None):
    import json
    s = _clean(body)
    nxt = next_run(s["frequency"], s["timezone"]) if s["enabled"] else None
    db.ensure_schema()
    with db._connect() as conn:
        row = conn.execute(
            """
            INSERT INTO schedules (name, kind, selection, connection_id, frequency, timezone, enabled,
                                   next_run_at, created_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *
            """,
            (s["name"], s["kind"], json.dumps(s["selection"]), s["connection_id"], json.dumps(s["frequency"]),
             s["timezone"], s["enabled"], nxt, created_by),
        ).fetchone()
    return _public(row)


def update(schedule_id, body):
    import json
    current = get(schedule_id)
    merged = {k: current[k] for k in ("name", "kind", "selection", "connection_id", "frequency", "timezone", "enabled")}
    merged.update({k: v for k, v in body.items() if v is not None})
    s = _clean(merged)
    nxt = next_run(s["frequency"], s["timezone"]) if s["enabled"] else None
    with db._connect() as conn:
        row = conn.execute(
            """
            UPDATE schedules SET name = %s, kind = %s, selection = %s, connection_id = %s, frequency = %s,
                   timezone = %s, enabled = %s, next_run_at = %s, updated_at = now()
            WHERE id = %s RETURNING *
            """,
            (s["name"], s["kind"], json.dumps(s["selection"]), s["connection_id"], json.dumps(s["frequency"]),
             s["timezone"], s["enabled"], nxt, schedule_id),
        ).fetchone()
    return _public(row)


def delete(schedule_id):
    with db._connect() as conn:
        row = conn.execute("DELETE FROM schedules WHERE id = %s RETURNING name", (schedule_id,)).fetchone()
    if not row:
        raise ValueError("Schedule not found")
    return row["name"]


# ------------------------------------------------------------- starting

def _claim_due():
    """One due schedule, claimed for CLAIM_S so no other tick starts it."""
    with db._connect() as conn:
        return conn.execute(
            """
            UPDATE schedules SET next_run_at = now() + make_interval(secs => %s)
            WHERE id = (
                SELECT id FROM schedules WHERE enabled AND next_run_at <= now()
                ORDER BY next_run_at LIMIT 1 FOR UPDATE SKIP LOCKED
            ) RETURNING *
            """,
            (CLAIM_S,),
        ).fetchone()


def _set_next(schedule_id, nxt, run_id=None, started=False):
    with db._connect() as conn:
        conn.execute(
            """
            UPDATE schedules SET next_run_at = %s,
                last_run_at = CASE WHEN %s THEN now() ELSE last_run_at END,
                last_run_id = COALESCE(%s, last_run_id)
            WHERE id = %s
            """,
            (nxt, started, run_id, schedule_id),
        )


def record_manual_run(schedule_id, run_id):
    """'Run now': shown as the schedule's last run; its next time is unchanged."""
    with db._connect() as conn:
        conn.execute("UPDATE schedules SET last_run_at = now(), last_run_id = %s WHERE id = %s",
                     (run_id, schedule_id))


def start_due(base_url=None):
    """Start the schedules that are due, one at a time. Returns what happened."""
    from backend import activity, runs, worker

    if not db.is_enabled():
        return []
    db.ensure_schema()
    started = []
    while True:
        if db.running_runs():
            return started or "waiting for the current run"
        s = _claim_due()
        if not s:
            return started
        trigger = f"Schedule: {s['name']}"
        try:
            run_id = runs.start_from_selection(s["kind"], s["selection"], s["connection_id"], trigger,
                                               started_by="schedule", schedule_id=s["id"])
        except db.RunInProgress:
            _set_next(s["id"], datetime.now(timezone.utc))   # still due: retry next tick
            return started or "waiting for the current run"
        except Exception as exc:
            logger.exception("Schedule %s could not start", s["id"])
            run_id = _record_failed_start(s, trigger, exc)
            _set_next(s["id"], next_run(s["frequency"], s["timezone"]), run_id, started=True)
            activity.record_system("schedule.start_failed", s["name"], {"error": str(exc)[:300]})
            continue
        _set_next(s["id"], next_run(s["frequency"], s["timezone"]), run_id, started=True)
        activity.record_system("run.started", f"run #{run_id}", {"schedule": s["name"], "kind": s["kind"]},
                               actor=trigger)
        started.append(run_id)
        if s["kind"] in ("pytest", "sn") and base_url:
            worker.kick(run_id, base_url)


def _record_failed_start(s, trigger, exc):
    """A visible, alerted run row for a schedule that could not start."""
    try:
        run_id = db.start_run(s["name"], {"schedule_id": s["id"]}, trigger, None, None,
                              kind=s["kind"], schedule_id=s["id"], started_by="schedule")
        db.fail_run(run_id, f"The scheduled run could not start: {exc}")
        from backend import alerts
        alerts.run_finished(run_id)
        return run_id
    except Exception:
        logger.exception("Could not record the failed start of schedule %s", s["id"])
        return None
