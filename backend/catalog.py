"""Test catalog (pytest --collect-only) and validation of run selections."""

import configparser
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from framework.utilities.logger import get_logger


logger = get_logger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TESTS_DIR = PROJECT_ROOT / "tests"
# The ServiceNow tests are a project of their own (pytest.ini, conftest.py).
SERVICENOW_ROOT = PROJECT_ROOT / "servicenow"

SALESFORCE, SERVICENOW = "salesforce", "servicenow"
PLATFORMS = (SALESFORCE, SERVICENOW)

CACHE_TTL_SECONDS = 300
_caches = {p: {"at": 0.0, "data": None, "key": None} for p in PLATFORMS}

# Never hand server secrets to test code (browser-written tests run here).
_SECRET_ENV = re.compile(
    r"^(DATABASE_URL.*|POSTGRES_.*|PG[A-Z]*|NEON_.*|PORTAL_.*|ADMIN_PASSWORD|"
    r"SETTINGS_KEY|VERCEL_.*|AWS_.*|SF_.*|SN_.*|CLERK_.*|"
    r".*(SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL|PRIVATE|API_KEY|ACCESS_KEY).*)$",
    re.IGNORECASE,
)

MODULE_LABELS = {
    "lead": "Lead Management",
    "account": "Account Management",
    "contact": "Contact Management",
    "opportunity": "Opportunity Management",
    "case": "Case Management",
    "apex": "Apex Testing",
    "metadata": "Metadata Validation",
    "authentication": "Authentication",
    "integration": "End-to-end flows",
    "security": "Access & Sharing",
    "bulk": "Bulk & Volume",
    "catalog": "Products, Price Books & Quotes",
    "campaign": "Campaigns",
    "reports": "Reports & Dashboards",
    "org": "Org Health & Limits",
}

SERVICENOW_LABELS = {
    "incident": "Incident Management",
    "change_problem": "Change & Problem",
    "navigation": "Sign-in & Navigation",
    "service_portal": "Service Portal & Catalog",
    "atf": "Native ATF Suites",
}


def platform_of(value):
    """'servicenow' or 'salesforce' (the default); anything else is refused."""
    value = (value or SALESFORCE).strip().lower()
    if value not in PLATFORMS:
        raise ValueError(f"Unknown platform: {value}")
    return value


def child_env(extra=None):
    """Environment for pytest subprocesses (server secrets removed; the
    Salesforce credentials of the chosen connection come in via `extra`)."""
    env = {k: v for k, v in os.environ.items() if not _SECRET_ENV.match(k)}
    # Same import paths as this process (on Vercel, packages live outside
    # the default path); no bytecode writes on a read-only filesystem.
    env["PYTHONPATH"] = os.pathsep.join(
        [str(PROJECT_ROOT)] + [p for p in sys.path if p]
    )
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # Tests run from a copy of tests/ may still need project files (config/).
    env["PORTAL_PROJECT_ROOT"] = str(PROJECT_ROOT)
    if extra:
        env.update(extra)
    return env


def module_label(key, platform=SALESFORCE):
    labels = SERVICENOW_LABELS if platform == SERVICENOW else MODULE_LABELS
    return labels.get(key, key.replace("_", " ").title())


def _module_folders(tests_dir=TESTS_DIR):
    """Test folders (tests/api/<x>, tests/<x>) even when they hold no tests."""
    names = []
    api_dir = tests_dir / "api"
    for base in (api_dir, tests_dir):
        if not base.is_dir():
            continue
        for d in sorted(base.iterdir()):
            if (
                d.is_dir()
                and not d.name.startswith((".", "_"))
                and d != api_dir
                and d.name not in names
            ):
                names.append(d.name)
    return names


def available_markers(platform=SALESFORCE):
    """Markers declared in pytest.ini -> [{name, description}]."""
    ini = (SERVICENOW_ROOT if platform == SERVICENOW else PROJECT_ROOT) / "pytest.ini"
    parser = configparser.ConfigParser()
    try:
        parser.read(ini, encoding="utf-8")
        raw = parser.get("pytest", "markers", fallback="")
    except configparser.Error:
        return []
    markers = []
    for line in raw.strip().splitlines():
        name, _, desc = line.strip().partition(":")
        name = name.strip()
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            markers.append({"name": name, "description": desc.strip()})
    return markers


def repository_source(file):
    """Code of a repository test file listed in the catalog (to copy it into
    the browser editor). Only files under tests/ that the catalog knows."""
    known = {t["file"] for t in collect()["tests"] if t.get("file") and not t.get("custom_id")}
    if file not in known:
        raise ValueError("Not a repository test file")
    base = (PROJECT_ROOT / "tests").resolve()
    path = (PROJECT_ROOT / file).resolve()
    if base not in path.parents or path.suffix != ".py" or not path.is_file():
        raise ValueError("Not a repository test file")
    parts = Path(file).parts          # tests/api/<module>/<name>.py or tests/<module>/<name>.py
    module = parts[2] if len(parts) > 3 and parts[1] == "api" else parts[1]
    return {"file": file, "module": module, "filename": path.name,
            "content": path.read_text(encoding="utf-8")}


def collection_problem(stdout, stderr, limit=4000):
    """The part of pytest's output that explains why files did not load (its
    ERRORS section), not the list of tests that did load."""
    text = stdout or ""
    match = re.search(r"^=+ ERRORS =+$", text, re.M)
    if match:
        text = text[match.start():]
    else:
        text = "\n".join(line for line in text.splitlines() if "::" not in line or "ERROR" in line)
    text = (text + "\n" + (stderr or "")).strip()
    return text[:limit] + ("\n…" if len(text) > limit else "")


def collect(force=False, platform=SALESFORCE):
    from backend import custom_tests

    platform = platform_of(platform)
    if platform == SERVICENOW:
        root, custom_files = SERVICENOW_ROOT, {}
    else:
        root, custom_files = custom_tests.workspace()
    _cache = _caches[platform]
    now = time.monotonic()
    if (
        not force
        and _cache["data"] is not None
        and _cache["key"] == str(root)
        and now - _cache["at"] < CACHE_TTL_SECONDS
    ):
        return _cache["data"]

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "catalog.json"
        proc = subprocess.run(
            [
                sys.executable, "-m", "pytest", "tests/",
                "--collect-only", "-q",
                "-p", "no:cacheprovider",
                "-p", "backend.pytest_portal_plugin",
            ],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=120,
            env=child_env({"PORTAL_COLLECT_OUT": str(out)}),
        )
        tests = json.loads(out.read_text("utf-8")) if out.exists() else []

    for t in tests:
        t["custom_id"] = custom_files.get(t["file"])
        t["platform"] = platform

    collection_error = None
    if proc.returncode not in (0, 5):
        collection_error = collection_problem(proc.stdout, proc.stderr)
        logger.error("Test collection reported problems")

    counts = {}
    for t in tests:
        counts[t["module"]] = counts.get(t["module"], 0) + 1

    module_keys = _module_folders(Path(root) / "tests")
    for key in counts:
        if key not in module_keys:
            module_keys.append(key)

    modules = [
        {"key": k, "label": module_label(k, platform), "test_count": counts.get(k, 0)}
        for k in module_keys
    ]
    # Modules with tests first, then empty folders (coverage gaps).
    modules.sort(key=lambda m: (m["test_count"] == 0, m["label"]))

    data = {
        "tests": tests,
        "modules": modules,
        "markers": available_markers(platform),
        "platform": platform,
        "collection_error": collection_error,
    }

    _cache.update(at=now, data=data, key=str(root))
    return data


def build_selection(modules=None, marker=None, nodeids=None, platform=SALESFORCE):
    """Validate a run request against the catalog.

    Returns (pytest_args, label, selection_dict). Raises ValueError with a
    user-facing message on invalid input. Only known test ids, modules and
    declared markers are accepted, so nothing user-supplied reaches pytest
    as a raw option.
    """
    modules = [m for m in (modules or []) if m]
    nodeids = [n for n in (nodeids or []) if n]
    marker = (marker or "").strip() or None

    catalog = collect(platform=platform)
    tests = catalog["tests"]

    if marker and marker not in {m["name"] for m in catalog["markers"]}:
        raise ValueError(f"Unknown marker: {marker}")

    if nodeids:
        known = {t["nodeid"] for t in tests}
        unknown = [n for n in nodeids if n not in known]
        if unknown:
            raise ValueError(f"Unknown test(s): {', '.join(unknown[:3])}")
        args = list(dict.fromkeys(nodeids))
        if len(args) == 1:
            label = next(t["name"] for t in tests if t["nodeid"] == args[0])
        else:
            label = f"{len(args)} selected tests"

    elif modules:
        files = []
        for m in modules:
            module_files = sorted({t["file"] for t in tests if t["module"] == m})
            if not module_files:
                raise ValueError(f"Module '{module_label(m, platform)}' has no tests yet")
            files.extend(module_files)
        args = list(dict.fromkeys(files))
        label = ", ".join(module_label(m, platform) for m in modules)

    else:
        if not tests:
            raise ValueError("No tests found in the suite")
        args = ["tests/"]
        label = "Full suite" if platform == SALESFORCE else "ServiceNow full suite"

    if marker:
        args += ["-m", marker]
        label += f" · @{marker}"

    selection = {"modules": modules, "marker": marker, "nodeids": nodeids}
    return args, label, selection
