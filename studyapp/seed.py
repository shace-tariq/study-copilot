"""Guest accounts filled with the sample course, so a visitor can try everything without signing up."""
from __future__ import annotations

import secrets
import tempfile
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Callable

from sqlalchemy.orm import Session

from . import rag, sample_course
from .db import Card, Course, Deck, Document, Page, Question, Quiz, Review, User
from .srs import Schedule, review

# (days ago, quality) reviews per card, so the progress page isn't empty. The rest are new cards.
HISTORY = [[(8, 4), (7, 4), (1, 4)], [(7, 4), (6, 5)], [(3, 3), (2, 4)], [(2, 4), (1, 1)], [(1, 4)], [(1, 5)]]


@lru_cache(maxsize=1)
def _sample() -> tuple[bytes, list[tuple[int, str]]]:
    """The sample PDF and its page texts."""
    with tempfile.TemporaryDirectory() as folder:
        path = sample_course.build_pdf(Path(folder) / sample_course.FILENAME)
        return path.read_bytes(), rag.read_pages(path)


def _document() -> Document:
    doc = Document(filename=sample_course.FILENAME, subject="computer science", subject_source="ai",
                   pages=[Page(number=n, text=t) for n, t in _sample()[1]])
    doc.chunks = rag.count_chunks(doc)
    return doc


def warm_up() -> None:
    rag.warm_up(_document())


def create_guest(db: Session, timezone: str, *, today: date, upload_dir: Callable[[int], Path]) -> User:
    """Written in one flush, because each round trip to a hosted database is time the visitor waits.
    The search index is built on the first question (see rag.ensure_index)."""
    deck = Deck(title="Key ideas", cards=[Card(**c, due=today) for c in sample_course.CARDS])
    for card, history in zip(deck.cards, HISTORY):
        _replay(card, history, today)
    quiz = Quiz(title=sample_course.QUIZ_TITLE, difficulty="medium",
                questions=[Question(**q) for q in sample_course.QUIZ])
    course = Course(name=sample_course.COURSE, documents=[_document()], decks=[deck], quizzes=[quiz])
    user = User(email=f"guest-{secrets.token_hex(8)}@demo.invalid", password_hash="", timezone=timezone,
                is_guest=True, courses=[course])
    db.add(user)
    db.flush()
    rag.drop_course(course.id)  # after a switch to a new database, an old index can carry the same id
    folder = upload_dir(user.id) / str(course.id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / sample_course.FILENAME).write_bytes(_sample()[0])
    db.commit()
    return user


def _replay(card: Card, history: list[tuple[int, int]], today: date) -> None:
    s, due = Schedule(), today - timedelta(days=history[0][0])
    for days_ago, quality in history:
        day = today - timedelta(days=days_ago)
        s, due = review(s, due, day, quality)
        card.reviews.append(Review(day=day, quality=quality, interval_days=s.interval_days))
    card.ease, card.interval_days, card.repetitions, card.due = s.ease, s.interval_days, s.repetitions, due
