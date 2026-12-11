"""Runs a native ServiceNow ATF suite and reports the result inside pytest."""
import pytest

from snow.settings import ATF_SUITE_SYS_ID
from snow.atf_runner import run_suite

pytestmark = [pytest.mark.atf, pytest.mark.writes]


@pytest.mark.skipif(not ATF_SUITE_SYS_ID, reason="Set SN_ATF_SUITE_SYS_ID in .env to run")
def test_native_atf_suite():
    result = run_suite(ATF_SUITE_SYS_ID)
    print(result)
    assert result.get("test_suite_status") == "success", (
        f"ATF suite failed: {result.get('rolledup_test_failure_count', '?')} failures. "
        f"Open the suite result in ServiceNow for details."
    )