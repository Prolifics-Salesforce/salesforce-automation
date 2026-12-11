"""ServiceNow settings for the tests.

The portal passes the chosen instance in SN_* environment variables. Run on
your own computer, the values come from servicenow/.env (never committed):

    SN_INSTANCE=https://dev12345.service-now.com
    SN_USER=...            API (integration) user
    SN_PASSWORD=...
    SN_UI_USER=...         a normal user for browser tests (optional)
    SN_UI_PASSWORD=...
    SN_ATF_SUITE_SYS_ID=...  native ATF suite to run (optional)

Nothing here fails on import, so the test list can be read without an
instance; the first test that talks to ServiceNow says what is missing.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

# A value the portal (or your shell) already set always wins over the file.
load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)


def _get(name, default=""):
    return (os.getenv(name) or "").strip() or default


INSTANCE = _get("SN_INSTANCE").rstrip("/")
USER = _get("SN_USER")
PASSWORD = _get("SN_PASSWORD")

# Normal (human) user for browser tests: integration users cannot sign in to the UI.
UI_USER = _get("SN_UI_USER") or USER
UI_PASSWORD = _get("SN_UI_PASSWORD") or PASSWORD

ATF_SUITE_SYS_ID = _get("SN_ATF_SUITE_SYS_ID")
HEADLESS = _get("HEADLESS", "true").lower() == "true"
# Pause (ms) between browser actions when the browser is visible, so you can follow along
SLOW_MO = int(_get("SLOW_MO", "200"))

# Catalog item the portal test orders (exact name). Pick one with no mandatory variables.
CATALOG_ITEM = _get("SN_CATALOG_ITEM", "Standard Laptop")

# Every record our tests create starts with this, so leftovers are easy to find.
TEST_PREFIX = "ATF-PY:"

# "1" on a production instance whose tests may not create or change records
# (set by the portal from the instance's "Allow tests that create records").
WRITES_BLOCKED = _get("SN_BLOCK_WRITES") == "1"


def require():
    """Raise a clear error when the instance or API user is not set."""
    missing = [name for name, value in (("SN_INSTANCE", INSTANCE), ("SN_USER", USER),
                                        ("SN_PASSWORD", PASSWORD)) if not value]
    if missing:
        raise RuntimeError(
            "No ServiceNow instance is configured (missing " + ", ".join(missing) + "). "
            "Add one in the portal under Settings > ServiceNow instances, or put the "
            "values in servicenow/.env when running the tests yourself."
        )
