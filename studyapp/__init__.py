"""studyapp: backend of the AI study assistant."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Project 1's package is vendored, not pip-installed (see scripts/sync_vendor.py).
sys.path.insert(0, str(ROOT / "vendor"))

# Load .env and set defaults now: ragdocs reads its RAG_* settings once, when it is first imported.
from . import config  # noqa: E402, F401
