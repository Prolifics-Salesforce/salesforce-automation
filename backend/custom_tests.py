"""Tests written or uploaded in the browser.

They are stored in the database and materialised, together with the
repository's tests, into a writable workspace (the deployed code is
read-only on Vercel). pytest runs from that workspace, so custom tests use
the same conftest fixtures and appear as tests/api/<module>/<file>.py.

Custom tests are arbitrary Python executed on the server, so only admins
can create or change them.
"""

import ast
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

from backend import db
from framework.utilities.logger import get_logger


logger = get_logger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPO_TESTS = PROJECT_ROOT / "tests"
WORKSPACE_ROOT = Path(os.getenv("PORTAL_WORKSPACE") or Path(tempfile.gettempdir()) / "sf_testhub_ws")

FILENAME_RE = re.compile(r"^test_[a-z0-9_]{1,60}\.py$")
MODULE_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
MAX_BYTES = 100_000

_lock = threading.Lock()
_state = {"signature": None, "path": None, "files": {}}


class CustomTestError(ValueError):
    """User-facing validation error."""


def enabled():
    """Writing tests in the browser runs user code on the server, so it is
    off unless ALLOW_BROWSER_TESTS=1 (and then best combined with
    ADMIN_PASSWORD). When off, only repository tests are collected and run."""
    return os.getenv("ALLOW_BROWSER_TESTS", "").strip().lower() in ("1", "true", "yes")


def require_enabled():
    if not enabled():
        raise PermissionError(
            "Writing tests in the browser is turned off. Add test files to the "
            "repository (tests/api/<module>/test_*.py) instead."
        )


# ------------------------------------------------------------ validation

def analyse(content, filename="test_custom.py"):
    """Syntax-check the code and list the test functions it defines."""
    if len(content.encode("utf-8")) > MAX_BYTES:
        raise CustomTestError("File is larger than 100 KB")
    try:
        tree = ast.parse(content, filename=filename)
    except SyntaxError as exc:
        raise CustomTestError(f"Syntax error on line {exc.lineno}: {exc.msg}") from exc

    tests = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            tests.append(node.name)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"):
                    tests.append(f"{node.name}::{item.name}")
    return {"tests": tests}


def _validate(module, filename, content):
    module = (module or "").strip().lower()
    filename = (filename or "").strip().lower()
    if filename and not filename.endswith(".py"):
        filename += ".py"
    if not MODULE_RE.match(module):
        raise CustomTestError("Module: lowercase letters, numbers and _ (e.g. lead, opportunity)")
    if not FILENAME_RE.match(filename):
        raise CustomTestError("File name must look like test_something.py (lowercase, numbers, _)")
    if (REPO_TESTS / "api" / module / filename).exists():
        raise CustomTestError(f"tests/api/{module}/{filename} already exists in the repository")
    info = analyse(content or "", filename)
    if not info["tests"]:
        raise CustomTestError("No tests found: define at least one function named test_…")
    return module, filename, info


# ----------------------------------------------------------------- CRUD

def _require_db():
    if not db.is_enabled():
        raise CustomTestError("A database is required to save tests")
    db.ensure_schema()


def _public(row, with_content=False):
    out = {
        "id": row["id"],
        "module": row["module"],
        "filename": row["filename"],
        "path": f"tests/api/{row['module']}/{row['filename']}",
        "description": row["description"],
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
    }
    if with_content:
        out["content"] = row["content"]
    return out


def list_all():
    if not db.is_enabled():
        return []
    db.ensure_schema()
    with db._connect() as conn:
        rows = conn.execute(
            "SELECT id, module, filename, description, created_at, updated_at "
            "FROM custom_tests ORDER BY module, filename"
        ).fetchall()
    return [_public(r) for r in rows]


def get(test_id):
    _require_db()
    with db._connect() as conn:
        row = conn.execute("SELECT * FROM custom_tests WHERE id = %s", (test_id,)).fetchone()
    if not row:
        raise CustomTestError("Test file not found")
    return _public(row, with_content=True)


def create(module, filename, content, description=None):
    _require_db()
    module, filename, _ = _validate(module, filename, content)
    with db._connect() as conn:
        if conn.execute(
            "SELECT 1 FROM custom_tests WHERE module = %s AND filename = %s", (module, filename)
        ).fetchone():
            raise CustomTestError(f"tests/api/{module}/{filename} already exists")
        row = conn.execute(
            "INSERT INTO custom_tests (module, filename, content, description) "
            "VALUES (%s, %s, %s, %s) RETURNING *",
            (module, filename, content, (description or "").strip()[:200] or None),
        ).fetchone()
    return _public(row, with_content=True)


def update(test_id, module, filename, content, description=None):
    _require_db()
    module, filename, _ = _validate(module, filename, content)
    with db._connect() as conn:
        if conn.execute(
            "SELECT 1 FROM custom_tests WHERE module = %s AND filename = %s AND id <> %s",
            (module, filename, test_id),
        ).fetchone():
            raise CustomTestError(f"tests/api/{module}/{filename} already exists")
        row = conn.execute(
            "UPDATE custom_tests SET module = %s, filename = %s, content = %s, "
            "description = %s, updated_at = now() WHERE id = %s RETURNING *",
            (module, filename, content, (description or "").strip()[:200] or None, test_id),
        ).fetchone()
    if not row:
        raise CustomTestError("Test file not found")
    return _public(row, with_content=True)


def delete(test_id):
    _require_db()
    with db._connect() as conn:
        row = conn.execute("DELETE FROM custom_tests WHERE id = %s RETURNING id", (test_id,)).fetchone()
    if not row:
        raise CustomTestError("Test file not found")


# ------------------------------------------------------------- workspace

def _signature():
    if not db.is_enabled():
        return "no-db"
    db.ensure_schema()
    with db._connect() as conn:
        row = conn.execute(
            "SELECT count(*) AS n, max(updated_at) AS t, coalesce(sum(id), 0) AS s FROM custom_tests"
        ).fetchone()
    return f"{row['n']}:{row['t']}:{row['s']}"


def _ignore(_dir, names):
    return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]


def workspace():
    """Directory to run pytest from: repo tests + custom tests.

    Returns (path, {relative_file: custom_id}). Rebuilt when custom tests
    change; without a database the project directory is used directly.
    """
    if not enabled():
        return PROJECT_ROOT, {}
    try:
        signature = _signature()
    except Exception:
        logger.exception("Could not read custom tests; using repository tests only")
        signature = "no-db"

    if signature == "no-db":
        return PROJECT_ROOT, {}

    with _lock:
        if _state["signature"] == signature and _state["path"] and Path(_state["path"]).is_dir():
            return Path(_state["path"]), _state["files"]

        WORKSPACE_ROOT.mkdir(parents=True, exist_ok=True)
        target = WORKSPACE_ROOT / f"ws_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        target.mkdir()
        shutil.copytree(REPO_TESTS, target / "tests", ignore=_ignore)
        for name in ("conftest.py", "pytest.ini"):
            if (PROJECT_ROOT / name).exists():
                shutil.copy2(PROJECT_ROOT / name, target / name)
        # Test settings the suites read (e.g. config/access.yaml).
        if (PROJECT_ROOT / "config").is_dir():
            shutil.copytree(PROJECT_ROOT / "config", target / "config", ignore=_ignore)

        files = {}
        with db._connect() as conn:
            rows = conn.execute("SELECT id, module, filename, content FROM custom_tests").fetchall()
        for row in rows:
            folder = target / "tests" / "api" / row["module"]
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "__init__.py").touch(exist_ok=True)
            path = folder / row["filename"]
            if path.exists():
                logger.warning("Custom test %s clashes with a repository file; skipped", path)
                continue
            path.write_text(row["content"], encoding="utf-8")
            files[f"tests/api/{row['module']}/{row['filename']}"] = row["id"]

        previous = _state["path"]
        _state.update(signature=signature, path=str(target), files=files)

    # Remove older workspaces (keep the previous one: a run may still use it).
    for old in WORKSPACE_ROOT.glob("ws_*"):
        if str(old) not in (str(target), previous):
            shutil.rmtree(old, ignore_errors=True)
    return target, files
