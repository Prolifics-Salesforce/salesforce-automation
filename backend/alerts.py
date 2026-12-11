"""Alerts to Microsoft Teams or Slack when runs fail (and recover).

The webhook address is set by an admin in Settings (stored encrypted) or
with ALERT_WEBHOOK_URL. Slack addresses (hooks.slack.com) get a Slack
message; anything else allowed (Teams Workflows / Power Automate,
Office 365 connector) gets a Teams card.

Each finished run is considered once (test_runs.alerted_at is claimed
first), whether it finished in a request or in the background tick.
Failures already marked as known issues do not trigger an alert.
"""

import os
from urllib.parse import urlparse

import requests

from backend import appsettings, db
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

DEFAULTS = {
    # "automated": scheduled runs and runs started with an API token (CI);
    # "all": every run, including ones started by hand in the portal.
    "scope": "automated",
    "on_failure": True,
    "on_recovery": True,
    "on_success": False,     # also report runs that passed
}

_ALLOWED_HOSTS = ("hooks.slack.com", ".webhook.office.com", ".logic.azure.com",
                  ".api.powerplatform.com", ".powerautomate.com")

_BAD = ("failed", "error", "timeout")


def validate_webhook(url):
    url = (url or "").strip()
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not any(host == h.lstrip(".") or host.endswith(h) for h in _ALLOWED_HOSTS):
        raise ValueError(
            "Use a Slack incoming-webhook address (https://hooks.slack.com/...) or a Microsoft Teams "
            "workflow / incoming-webhook address (https://...webhook.office.com/... or "
            "https://...logic.azure.com/...)"
        )
    return url


def channel(url):
    return "slack" if "hooks.slack.com" in (url or "") else "teams"


def webhook_url():
    return appsettings.get_secret("alert_webhook") or os.getenv("ALERT_WEBHOOK_URL") or None


def config():
    return {**DEFAULTS, **(appsettings.get("alerts", {}) or {})}


def public_config():
    url = webhook_url()
    return {
        **config(),
        "configured": bool(url),
        "channel": channel(url) if url else None,
        "from_env": bool(url) and not appsettings.get_secret("alert_webhook"),
        "address_hint": (urlparse(url).hostname if url else None),
    }


def save_config(values, webhook=None, clear_webhook=False):
    current = config()
    for key in DEFAULTS:
        if key in values and values[key] is not None:
            current[key] = values[key]
    if current["scope"] not in ("automated", "all"):
        raise ValueError("scope must be 'automated' or 'all'")
    appsettings.put("alerts", current)
    if clear_webhook:
        appsettings.put_secret("alert_webhook", None)
    elif webhook:
        appsettings.put_secret("alert_webhook", validate_webhook(webhook))
    return public_config()


# ------------------------------------------------------------- deciding

def _portal_url():
    base = os.getenv("PORTAL_URL") or (
        f"https://{os.environ['VERCEL_PROJECT_PRODUCTION_URL']}"
        if os.getenv("VERCEL_PROJECT_PRODUCTION_URL") else appsettings.get("portal_url"))
    return (base or "").rstrip("/")


def _is_automated(run):
    trigger = run.get("trigger") or ""
    return trigger.startswith("Schedule") or trigger.startswith("API token")


def _claim(run_id):
    with db._connect() as conn:
        return conn.execute(
            """
            UPDATE test_runs SET alerted_at = now()
            WHERE id = %s AND alerted_at IS NULL AND status <> 'running'
            RETURNING id, status, scope_label, trigger, kind, connection_name, schedule_id,
                      total, passed, failed, skipped, errors_count, errors, started_by
            """,
            (run_id,),
        ).fetchone()


def _failures(run_id):
    with db._connect() as conn:
        return conn.execute(
            """
            SELECT r.nodeid, r.name, r.message, k.nodeid IS NOT NULL AS known
            FROM test_results r LEFT JOIN known_issues k ON k.nodeid = r.nodeid
            WHERE r.run_id = %s AND r.outcome IN ('failed', 'error') ORDER BY r.id
            """,
            (run_id,),
        ).fetchall()


def _previous_status(run):
    """Status of the previous comparable run (same schedule, else same scope)."""
    with db._connect() as conn:
        if run.get("schedule_id"):
            row = conn.execute(
                "SELECT status FROM test_runs WHERE schedule_id = %s AND id < %s AND status <> 'running' "
                "ORDER BY id DESC LIMIT 1", (run["schedule_id"], run["id"])).fetchone()
        else:
            row = conn.execute(
                "SELECT status FROM test_runs WHERE scope_label = %s AND kind = %s AND id < %s "
                "AND status <> 'running' ORDER BY id DESC LIMIT 1",
                (run["scope_label"], run["kind"], run["id"])).fetchone()
    return row["status"] if row else None


def decide(run, failures, previous, cfg):
    """('failure' | 'recovery' | 'success' | None, unknown failures)."""
    if cfg["scope"] == "automated" and not _is_automated(run):
        return None, []
    unknown = [f for f in failures if not f["known"]]
    bad = run["status"] in _BAD or (run["status"] == "aborted" and _is_automated(run))
    if bad:
        if run["status"] == "failed" and failures and not unknown:
            return None, []   # every failure is a known issue
        return ("failure" if cfg["on_failure"] else None), unknown
    if run["status"] == "passed":
        if previous in _BAD and cfg["on_recovery"]:
            return "recovery", []
        if cfg["on_success"]:
            return "success", []
    return None, []


def run_finished(run_id):
    """Consider one finished run for an alert (at most once)."""
    if not db.is_enabled():
        return None
    run = _claim(run_id)
    if not run:
        return None
    url = webhook_url()
    if not url:
        return None
    failures = _failures(run_id)
    kind, unknown = decide(run, failures, _previous_status(run), config())
    if not kind:
        return None
    send(url, message(run, kind, unknown, len(failures) - len(unknown)))
    return kind


def flush():
    """Alerts for runs that finished in the background (last two hours)."""
    if not db.is_enabled():
        return 0
    with db._connect() as conn:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM test_runs WHERE alerted_at IS NULL AND status <> 'running' "
            "AND COALESCE(finished_at, started_at) > now() - interval '2 hours' ORDER BY id"
        ).fetchall()]
    sent = 0
    for run_id in ids:
        try:
            if run_finished(run_id):
                sent += 1
        except Exception:
            logger.exception("Alert for run %s failed", run_id)
    return sent


# ------------------------------------------------------------- sending

_TITLES = {
    "failure": "failed",
    "recovery": "passed again",
    "success": "passed",
}


def message(run, kind, unknown, known_count):
    status = run["status"]
    word = _TITLES[kind] if kind != "failure" else {
        "failed": "failed", "error": "could not run", "timeout": "timed out", "aborted": "was stopped",
    }.get(status, status)
    kind_label = {"apex": "Apex tests", "deploy": "Deploy check", "ui": "Screen tests",
                  "sn": "ServiceNow tests", "sn_ui": "ServiceNow screen tests"}.get(run["kind"], "API tests")
    title = f"Run #{run['id']} {word}: {run['scope_label']}"
    facts = [
        ("Type", kind_label),
        ("Instance" if run["kind"] in ("sn", "sn_ui") else "Org", run.get("connection_name") or "default"),
        ("Started by", run.get("trigger") or "-"),
        ("Results", f"{run['passed']} passed, {run['failed'] + run['errors_count']} failed, {run['skipped']} skipped"),
    ]
    if known_count:
        facts.append(("Known issues", f"{known_count} failure(s) already marked as known"))
    lines = [f"{f['name']}: {(f['message'] or '').splitlines()[0][:160] if f['message'] else ''}"
             for f in unknown[:8]]
    if len(unknown) > 8:
        lines.append(f"... and {len(unknown) - 8} more")
    if not unknown and run.get("errors") and kind == "failure":
        lines.append((run["errors"] or "").strip().splitlines()[-1][:300])
    base = _portal_url()
    link = f"{base}/runs/{run['id']}" if base else None
    return {"title": title, "facts": facts, "lines": lines, "link": link, "good": kind != "failure"}


def _slack(msg):
    text = f"*{msg['title']}*\n" + "\n".join(f"{k}: {v}" for k, v in msg["facts"])
    if msg["lines"]:
        text += "\n" + "\n".join(f"• {line}" for line in msg["lines"])
    if msg["link"]:
        text += f"\n<{msg['link']}|Open the run>"
    return {"text": text}


def _teams(msg):
    body = [
        {"type": "TextBlock", "text": msg["title"], "weight": "Bolder", "size": "Medium", "wrap": True,
         "color": "Good" if msg["good"] else "Attention"},
        {"type": "FactSet", "facts": [{"title": k, "value": str(v)} for k, v in msg["facts"]]},
    ]
    for line in msg["lines"]:
        body.append({"type": "TextBlock", "text": f"- {line}", "wrap": True, "spacing": "Small"})
    card = {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard",
            "version": "1.4", "body": body}
    if msg["link"]:
        card["actions"] = [{"type": "Action.OpenUrl", "title": "Open the run", "url": msg["link"]}]
    return {"type": "message", "attachments": [
        {"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": card}]}


def send(url, msg):
    payload = _slack(msg) if channel(url) == "slack" else _teams(msg)
    response = requests.post(url, json=payload, timeout=15)
    if response.status_code >= 300:
        raise RuntimeError(f"The alert address answered {response.status_code}: {response.text[:200]}")
    return True


def send_test():
    url = webhook_url()
    if not url:
        raise ValueError("Set an alert address first")
    base = _portal_url()
    send(url, {"title": "SF TestHub test alert", "facts": [("Sent from", base or "the portal")],
               "lines": ["Alerts are working. Failed runs will be reported here."],
               "link": base or None, "good": True})
    return True
