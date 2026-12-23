"""Settings from environment variables (or .env), with defaults that work on a laptop."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from . import ROOT
from ragdocs.env import load_env

from .providers import DEFAULT_MODELS

load_env(ROOT / ".env")
# As accurate as project 1's default (bge-reranker-base) on eval/questions.jsonl, 5x faster and 12x smaller.
os.environ.setdefault("RAG_RERANK_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")

_PROVIDER = (os.getenv("LLM_PROVIDER") or "anthropic").lower()
if _PROVIDER not in DEFAULT_MODELS:
    raise SystemExit(f"LLM_PROVIDER must be one of {', '.join(DEFAULT_MODELS)}, not {_PROVIDER!r}")


def _int(name: str, default: int) -> int:
    return int(os.getenv(name) or default)


def _database_url() -> str:
    url = os.getenv("DATABASE_URL") or f"sqlite:///{ROOT / 'data' / 'study.db'}"
    # Supabase, Render and Heroku hand out postgres:// or postgresql:// URLs; we use the psycopg 3 driver.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@dataclass(frozen=True)
class Config:
    database_url: str = field(default_factory=_database_url)
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR") or ROOT / "data"))

    # The fast model does cheap, high-volume work; the smart one does quizzes and grading.
    llm_provider: str = _PROVIDER
    fast_model: str = os.getenv("FAST_MODEL") or DEFAULT_MODELS[_PROVIDER][0]
    smart_model: str = os.getenv("SMART_MODEL") or DEFAULT_MODELS[_PROVIDER][1]
    # Notes sent per generation request. Lower it for providers with a small tokens-per-minute quota.
    max_context_words: int = _int("MAX_CONTEXT_WORDS", 6000)

    # Project 4's API, e.g. http://localhost:8000. Empty = Urdu notes stay untagged.
    classifier_url: str = os.getenv("CLASSIFIER_URL", "").rstrip("/")

    session_days: int = _int("SESSION_DAYS", 30)
    guest_hours: int = _int("GUEST_HOURS", 24)
    max_upload_mb: int = _int("MAX_UPLOAD_MB", 20)
    max_pages: int = _int("MAX_PAGES", 300)
    # Model calls per day. The site-wide cap is the real protection for a public demo's bill.
    user_daily_calls: int = _int("USER_DAILY_CALLS", 100)
    guest_daily_calls: int = _int("GUEST_DAILY_CALLS", 15)
    site_daily_calls: int = _int("SITE_DAILY_CALLS", 500)


config = Config()
