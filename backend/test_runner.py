import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from framework.utilities.logger import get_logger


logger = get_logger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Serverless functions must answer before their time limit, so keep the
# pytest run below it (Vercel maxDuration is set to 300s in vercel.json).
DEFAULT_TIMEOUT = int(os.getenv("TEST_RUN_TIMEOUT", "270"))


def _parse_junit(xml_path):
    """Turn a pytest JUnit XML report into per-test results."""
    tests = []

    if not xml_path.exists() or xml_path.stat().st_size == 0:
        return tests

    root = ET.parse(xml_path).getroot()

    for case in root.iter("testcase"):
        classname = case.get("classname", "")
        name = case.get("name", "")
        module = classname.split(".")[-2] if "." in classname else classname

        outcome = "passed"
        message = None

        for tag in ("failure", "error", "skipped"):
            node = case.find(tag)
            if node is not None:
                outcome = {
                    "failure": "failed",
                    "error": "error",
                    "skipped": "skipped",
                }[tag]
                message = (node.get("message") or node.text or "")[:4000]
                break

        tests.append({
            "nodeid": f"{classname}::{name}",
            "module": module,
            "name": name,
            "outcome": outcome,
            "duration_s": float(case.get("time") or 0),
            "message": message,
        })

    return tests


def _summarise(tests):
    summary = {"total": len(tests), "passed": 0, "failed": 0,
               "skipped": 0, "errors": 0}
    for t in tests:
        key = {"passed": "passed", "failed": "failed",
               "skipped": "skipped", "error": "errors"}[t["outcome"]]
        summary[key] += 1
    return summary


def run_all_tests(timeout=DEFAULT_TIMEOUT):

    logger.info("Starting complete Pytest execution")

    started_at = datetime.now(timezone.utc)
    t0 = time.monotonic()

    with tempfile.TemporaryDirectory() as tmp:

        junit_path = Path(tmp) / "results.xml"

        command = [
            sys.executable,
            "-m",
            "pytest",
            "tests/",
            "-v",
            "--tb=short",
            "-p", "no:cacheprovider",
            f"--junitxml={junit_path}",
        ]

        # The child process needs the same import paths as this one
        # (on Vercel, installed packages live outside the default path),
        # and must not write bytecode to the read-only filesystem.
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        try:

            result = subprocess.run(
                command,
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
            )

            return_code = result.returncode
            output = result.stdout
            errors = result.stderr

        except subprocess.TimeoutExpired as exc:

            logger.exception("Pytest execution timed out")

            return_code = -1
            output = exc.stdout or ""
            if isinstance(output, bytes):
                output = output.decode("utf-8", "replace")
            errors = (
                f"Test execution exceeded the {timeout}-second limit."
            )

        tests = _parse_junit(junit_path)

    duration_ms = int((time.monotonic() - t0) * 1000)

    if return_code == -1:
        status = "timeout"
    elif return_code == 0:
        status = "passed"
    elif return_code == 5:
        status = "no_tests"
    else:
        status = "failed"

    logger.info(
        "Pytest execution completed with exit code %s in %sms",
        return_code,
        duration_ms,
    )

    return {
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc),
        "duration_ms": duration_ms,
        "return_code": return_code,
        "status": status,
        "summary": _summarise(tests),
        "tests": tests,
        "output": output,
        "errors": errors,
    }
