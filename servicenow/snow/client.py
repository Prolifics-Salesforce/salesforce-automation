"""Small wrapper around the ServiceNow Table API."""
import time

import requests

from snow import settings


class WritesBlocked(RuntimeError):
    """A request that would change data on a production instance was refused."""


class InstanceAsleep(RuntimeError):
    """The (developer) instance is hibernating and answered with its wake-up page."""


ASLEEP_MESSAGE = (
    "The ServiceNow instance is asleep (developer instances hibernate when unused). "
    "Wake it at https://developer.servicenow.com (sign in, then 'Wake up instance'), "
    "wait until it opens in a browser, and run the tests again."
)
WRITES_BLOCKED_MESSAGE = (
    "Production instance: tests that create or change records are off. To run them, turn on "
    "'Allow tests that create records' for this instance in Settings."
)


def looks_asleep(response):
    """True for the HTML page a hibernating developer instance serves instead of JSON."""
    ctype = response.headers.get("Content-Type", "")
    if "json" in ctype:
        return False
    body = response.text[:4000].lower()
    return "hibernat" in body or "instance is waking" in body or "developer.servicenow.com" in body


class SNClient:
    def __init__(self, timeout: int = 30):
        settings.require()
        self.base = settings.INSTANCE
        self.timeout = timeout
        self.s = requests.Session()
        self.s.auth = (settings.USER, settings.PASSWORD)
        self.s.headers.update(
            {"Accept": "application/json", "Content-Type": "application/json"}
        )

    # ---------- helpers ----------
    def _url(self, table: str, sys_id: str | None = None) -> str:
        url = f"{self.base}/api/now/table/{table}"
        return f"{url}/{sys_id}" if sys_id else url

    @staticmethod
    def _check(r: requests.Response) -> requests.Response:
        if looks_asleep(r):
            raise InstanceAsleep(ASLEEP_MESSAGE)
        if not r.ok:
            raise RuntimeError(f"{r.request.method} {r.url} -> {r.status_code}: {r.text[:500]}")
        return r

    @staticmethod
    def _guard_write():
        if settings.WRITES_BLOCKED:
            raise WritesBlocked(WRITES_BLOCKED_MESSAGE)

    # ---------- CRUD ----------
    def create(self, table: str, data: dict) -> dict:
        self._guard_write()
        r = self._check(self.s.post(self._url(table), json=data, timeout=self.timeout))
        return r.json()["result"]

    def get(self, table: str, sys_id: str, display_value: bool = False) -> dict:
        params = {"sysparm_display_value": str(display_value).lower()}
        r = self._check(self.s.get(self._url(table, sys_id), params=params, timeout=self.timeout))
        return r.json()["result"]

    def query(self, table: str, query: str = "", limit: int = 10, fields: str = "") -> list:
        params = {"sysparm_query": query, "sysparm_limit": limit}
        if fields:
            params["sysparm_fields"] = fields
        r = self._check(self.s.get(self._url(table), params=params, timeout=self.timeout))
        return r.json()["result"]

    def update(self, table: str, sys_id: str, data: dict) -> dict:
        self._guard_write()
        r = self._check(self.s.patch(self._url(table, sys_id), json=data, timeout=self.timeout))
        return r.json()["result"]

    def delete(self, table: str, sys_id: str) -> None:
        self._guard_write()
        r = self.s.delete(self._url(table, sys_id), timeout=self.timeout)
        if r.status_code not in (200, 204, 404):  # 404 = already gone, that's fine
            self._check(r)


def wait_for(fn, timeout: int = 60, interval: int = 3, message: str = "Condition not met"):
    """Call fn() until it returns something truthy, or fail after `timeout` seconds.
    Use it for async business rules, flows and SLAs."""
    end = time.time() + timeout
    while time.time() < end:
        result = fn()
        if result:
            return result
        time.sleep(interval)
    raise TimeoutError(f"{message} (waited {timeout}s)")
