import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from backend.catalog import child_env
from backend.pytest_portal_plugin import module_of
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

# One pytest process must finish within one serverless invocation (Vercel
# maxDuration is 300s in vercel.json). Longer runs are split into batches by
# backend/worker.py, so this only limits a single batch.
DEFAULT_TIMEOUT = int(os.getenv("TEST_RUN_TIMEOUT", "270"))

# How often live progress is read and reported while pytest runs.
PROGRESS_INTERVAL_S = 1.0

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


class _Progress:
    """Reads the plugin's progress lines (JSON per line) incrementally."""

    def __init__(self, path):
        self.path = path
        self.offset = 0
        self.total = None
        self.current = None
        self.results = []          # [nodeid, outcome, duration_s]
        self.counts = {"passed": 0, "failed": 0, "skipped": 0, "error": 0}

    def read(self):
        """Consume new complete lines; returns True when anything changed."""
        try:
            with open(self.path, "rb") as fh:
                fh.seek(self.offset)
                chunk = fh.read()
        except OSError:
            return False
        end = chunk.rfind(b"\n")
        if end < 0:
            return False
        self.offset += end + 1
        for line in chunk[:end].splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get("e")
            if kind == "collected":
                self.total = event.get("total")
            elif kind == "start":
                self.current = event.get("id")
            elif kind == "done":
                outcome = event.get("o") or "error"
                self.results.append([event.get("id"), outcome, event.get("d")])
                self.counts[outcome if outcome in self.counts else "error"] += 1
                if self.current == event.get("id"):
                    self.current = None
        return True

    def snapshot(self):
        return {
            "total": self.total,
            "done": len(self.results),
            "counts": dict(self.counts),
            "current": self.current,
            "results": list(self.results),
        }


def run_tests(pytest_args=None, timeout=DEFAULT_TIMEOUT, extra_env=None, on_progress=None,
              should_stop=None, platform="salesforce"):
    """Run pytest with the given (already validated) arguments.

    extra_env:   credentials of the selected Salesforce org or ServiceNow instance.
    platform:    "salesforce" (tests/ with the browser-written tests) or
                 "servicenow" (servicenow/, a pytest project of its own).
    on_progress: called with a progress snapshot (about once a second)
                 while the tests run, for live views.
    should_stop: called about once a second; returning True stops pytest
                 (the run was aborted). Finished results are kept.
    """
    from backend import catalog, custom_tests

    pytest_args = pytest_args or ["tests/"]
    if platform == catalog.SERVICENOW:
        root = catalog.SERVICENOW_ROOT
    else:
        root, _ = custom_tests.workspace()

    logger.info("Starting Pytest execution: %s", " ".join(pytest_args))

    started_at = datetime.now(timezone.utc)
    t0 = time.monotonic()

    # ignore_cleanup_errors: on Windows a just-killed pytest can still hold
    # its log files for a moment; the results must be kept regardless.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:

        results_path = Path(tmp) / "results.json"
        progress_path = Path(tmp) / "progress.jsonl"
        progress = _Progress(progress_path)

        command = [
            sys.executable, "-m", "pytest",
            *pytest_args,
            "-v",
            "--tb=short",
            "--color=no",
            "-p", "no:cacheprovider",
            "-p", "backend.pytest_portal_plugin",
        ]

        env = child_env({
            **(extra_env or {}),
            "PORTAL_RESULTS_OUT": str(results_path),
            "PORTAL_PROGRESS_OUT": str(progress_path),
        })

        # Output goes to files, not pipes, so a chatty run can never block.
        with open(Path(tmp) / "stdout.txt", "w+", encoding="utf-8", errors="replace") as out_fh, \
             open(Path(tmp) / "stderr.txt", "w+", encoding="utf-8", errors="replace") as err_fh:

            proc = subprocess.Popen(command, cwd=root, stdout=out_fh, stderr=err_fh, env=env)
            timed_out = stopped = False
            while True:
                try:
                    return_code = proc.wait(timeout=PROGRESS_INTERVAL_S)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if time.monotonic() - t0 > timeout:
                    proc.kill()
                    proc.wait()
                    return_code = -1
                    timed_out = True
                    break
                try:
                    stop_now = bool(should_stop and should_stop())
                except Exception:
                    logger.exception("Could not check whether the run was stopped")
                    stop_now = False
                if stop_now:
                    proc.kill()
                    proc.wait()
                    return_code = -2
                    stopped = True
                    break
                if on_progress and progress.read():
                    try:
                        on_progress(progress.snapshot())
                    except Exception:
                        logger.exception("Could not report live progress")

            out_fh.seek(0)
            output = out_fh.read()
            err_fh.seek(0)
            errors = err_fh.read()

        if timed_out:
            logger.error("Pytest execution timed out after %ss", timeout)
            errors = (errors + "\n" if errors else "") + f"Test execution exceeded the {timeout}-second limit."
            status = "timeout"
        elif stopped:
            status = "aborted"
        else:
            status = _STATUS_BY_EXIT_CODE.get(return_code, "error")

        tests = []
        if results_path.exists():
            try:
                tests = json.loads(results_path.read_text("utf-8"))
            except ValueError:
                logger.exception("Could not read pytest results file")
        elif timed_out or stopped:
            # Keep what finished before the limit.
            progress.read()
            tests = [
                {"nodeid": nodeid, "module": module_of(nodeid), "file": nodeid.split("::", 1)[0],
                 "name": nodeid.split("::")[-1], "class_name": None, "markers": [],
                 "doc": "", "line": None, "outcome": outcome, "duration_s": d,
                 "message": None, "details": None}
                for nodeid, outcome, d in progress.results
            ]

    duration_ms = int((time.monotonic() - t0) * 1000)

    logger.info(
        "Pytest execution finished: %s (exit %s) in %sms",
        status, return_code, duration_ms,
    )

    return {
        "current": progress.current if (timed_out or stopped) else None,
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
