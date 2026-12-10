
import subprocess
import sys
from pathlib import Path

from framework.utilities.logger import get_logger


logger = get_logger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def run_all_tests():

    logger.info("Starting complete Pytest execution")

    command = [
        sys.executable,
        "-m",
        "pytest",
        "tests/",
        "-v",
        "--tb=short"
    ]

    try:

        result = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=1800
        )

        logger.info(
            "Pytest execution completed with exit code: %s",
            result.returncode
        )

        return {
            "return_code": result.returncode,
            "status": (
                "passed" if result.returncode == 0
                else "no_tests" if result.returncode == 5
                else "failed"
            ),
            "output": result.stdout,
            "errors": result.stderr
        }

    except subprocess.TimeoutExpired:

        logger.exception("Pytest execution timed out")

        return {
            "return_code": -1,
            "status": "timeout",
            "output": "",
            "errors": "Test execution exceeded the 30-minute limit."
        }
