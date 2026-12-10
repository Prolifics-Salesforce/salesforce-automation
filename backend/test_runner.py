import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from backend.catalog import child_env
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

# Serverless functions must answer before their time limit, so keep the
# pytest run below it (Vercel maxDuration is set to 300s in vercel.json).
DEFAULT_TIMEOUT = int(os.getenv("TEST_RUN_TIMEOUT", "270"))

_STATUS_BY_EXIT_CODE = {
    0: "passed",
    1: "failed",
    2: "error",      # interrupted
    3: "error",      # internal error
    4: "error",      # usage error
    5: "no_tests",
}


def summarise(tests):
    summary = {"total": len(tests), "passed": 0, "failed": 0,
               "skipped": 0, "errors": 0}
    key = {"passed": "passed", "failed": "failed",
           "skipped": "skipped", "error": "errors"}
    for t in tests:
        summary[key.get(t["outcome"], "errors")] += 1
    return summary


def run_tests(pytest_args=None, timeout=DEFAULT_TIMEOUT, extra_env=None):
    """Run pytest with the given (already validated) arguments.

    extra_env: Salesforce credentials of the selected connection.
    """
    from backend import custom_tests

    pytest_args = pytest_args or ["tests/"]
    root, _ = custom_tests.workspace()

    logger.info("Starting Pytest execution: %s", " ".join(pytest_args))

    started_at = datetime.now(timezone.utc)
    t0 = time.monotonic()

    with tempfile.TemporaryDirectory() as tmp:

        results_path = Path(tmp) / "results.json"

        command = [
            sys.executable, "-m", "pytest",
            *pytest_args,
            "-v",
            "--tb=short",
            "-p", "no:cacheprovider",
            "-p", "backend.pytest_portal_plugin",
        ]

        try:
            result = subprocess.run(
                command,
                cwd=root,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=child_env({**(extra_env or {}), "PORTAL_RESULTS_OUT": str(results_path)}),
            )
            return_code = result.returncode
            output = result.stdout
            errors = result.stderr
            status = _STATUS_BY_EXIT_CODE.get(return_code, "error")

        except subprocess.TimeoutExpired as exc:
            logger.exception("Pytest execution timed out")
            return_code = -1
            output = exc.stdout or ""
            if isinstance(output, bytes):
                output = output.decode("utf-8", "replace")
            errors = f"Test execution exceeded the {timeout}-second limit."
            status = "timeout"

        tests = []
        if results_path.exists():
            try:
                tests = json.loads(results_path.read_text("utf-8"))
            except ValueError:
                logger.exception("Could not read pytest results file")

    duration_ms = int((time.monotonic() - t0) * 1000)

    logger.info(
        "Pytest execution finished: %s (exit %s) in %sms",
        status, return_code, duration_ms,
    )

    return {
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc),
        "duration_ms": duration_ms,
        "return_code": return_code,
        "status": status,
        "summary": summarise(tests),
        "tests": tests,
        "output": output,
        "errors": errors,
    }


def run_all_tests(timeout=DEFAULT_TIMEOUT):
    """Backward-compatible helper: run the whole suite."""
    return run_tests(["tests/"], timeout=timeout)
