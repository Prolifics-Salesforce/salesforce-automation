"""Vercel Python function entry point: serves the FastAPI app at /api/*."""

import sys
from pathlib import Path

# Make the project root importable (backend/, framework/).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.main import app  # noqa: E402,F401
