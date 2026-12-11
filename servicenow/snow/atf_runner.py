"""Starts a native ServiceNow ATF test suite via the CI/CD API and waits for the result.
The integration user needs the role: sn_cicd.sys_ci_automation
"""
import time

from snow.client import SNClient

PENDING, RUNNING, SUCCESS, FAILED, CANCELED = "0", "1", "2", "3", "4"


def run_suite(suite_sys_id: str, timeout: int = 1800, poll_every: int = 10) -> dict:
    sn = SNClient()

    r = sn.s.post(
        f"{sn.base}/api/sn_cicd/testsuite/run",
        params={"test_suite_sys_id": suite_sys_id},
        timeout=sn.timeout,
    )
    SNClient._check(r)
    progress_url = r.json()["result"]["links"]["progress"]["url"]
    print(f"ATF suite started, tracking: {progress_url}")

    end = time.time() + timeout
    while time.time() < end:
        p = SNClient._check(sn.s.get(progress_url, timeout=sn.timeout)).json()["result"]
        status = str(p.get("status"))
        print(f"  status={p.get('status_label')} {p.get('percent_complete', 0)}%")

        if status in (SUCCESS, FAILED, CANCELED):
            results_link = p.get("links", {}).get("results", {}).get("url")
            if not results_link:
                return {"test_suite_status": p.get("status_label"), "raw": p}
            return SNClient._check(sn.s.get(results_link, timeout=sn.timeout)).json()["result"]

        time.sleep(poll_every)

    raise TimeoutError(f"ATF suite {suite_sys_id} did not finish within {timeout}s")
