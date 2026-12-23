"""Hooks for project 3's eval dashboard: the real app code, run on the sample course."""
from __future__ import annotations

import threading

from sqlalchemy import select

from . import rag, seed
from .config import config
from .db import Course, SessionLocal, User, init_db, utcnow
from .llm import LLM, cost_usd

EMAIL = "eval@local.invalid"
_lock = threading.Lock()


def eval_course(db) -> Course:
    """The sample course under a fixed account, created once."""
    init_db()
    user = db.scalar(select(User).where(User.email == EMAIL))
    if user is None:
        user = seed.create_guest(db, "UTC", today=utcnow().date(),
                                 upload_dir=lambda uid: config.data_dir / "uploads" / str(uid))
        user.email, user.is_guest = EMAIL, False  # not a guest: must not be purged or hit the guest cap
        db.commit()
    return user.courses[0]


def answer(question, params: dict) -> dict:
    """Target for `python -m evals run`: see eval/suite.yaml."""
    with SessionLocal() as db:
        with _lock:
            course = eval_course(db)
            hits = rag.search(course, question.question)  # retrieval models are shared, so one at a time
        a = rag.answer(course, question.question, LLM(db, course.user).as_client("ask", "low"), [], hits=hits)
        return {"answer": a.text, "refused": a.refused, "citations": a.citations, "model": a.model,
                "invalid_citations": a.invalid_citations,
                "contexts": [{"source": h["source"], "page": h["page"], "text": h["text"]} for h in a.sources],
                "input_tokens": a.input_tokens, "output_tokens": a.output_tokens,
                "cost_usd": cost_usd(a.model, a.input_tokens, a.output_tokens)}
