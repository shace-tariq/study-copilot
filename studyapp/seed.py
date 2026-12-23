"""Guest accounts filled with the sample course, so a visitor can try everything without signing up."""
from __future__ import annotations

import secrets
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from sqlalchemy.orm import Session

from . import rag, sample_course
from .db import Card, Course, Deck, Document, Page, Question, Quiz, Review, User
from .srs import Schedule, review

# (days ago, quality) reviews per card, so the progress page isn't empty. The rest are new cards.
HISTORY = [[(8, 4), (7, 4), (1, 4)], [(7, 4), (6, 5)], [(3, 3), (2, 4)], [(2, 4), (1, 1)], [(1, 4)], [(1, 5)]]


def create_guest(db: Session, timezone: str, *, today: date, upload_dir: Callable[[int], Path]) -> User:
    user = User(email=f"guest-{secrets.token_hex(8)}@demo.invalid", password_hash="", timezone=timezone, is_guest=True)
    course = Course(name=sample_course.COURSE)
    user.courses.append(course)
    db.add(user)
    db.flush()

    path = sample_course.build_pdf(upload_dir(user.id) / str(course.id) / sample_course.FILENAME)
    doc = Document(filename=path.name, subject="computer science", subject_source="ai",
                   pages=[Page(number=n, text=t) for n, t in rag.read_pages(path)])
    course.documents.append(doc)
    db.flush()
    doc.chunks = rag.index_document(doc)

    deck = Deck(title="Key ideas", cards=[Card(**c, due=today) for c in sample_course.CARDS])
    course.decks.append(deck)
    for card, history in zip(deck.cards, HISTORY):
        _replay(card, history, today)
    course.quizzes.append(Quiz(title=sample_course.QUIZ_TITLE, difficulty="medium",
                               questions=[Question(**q) for q in sample_course.QUIZ]))
    db.commit()
    return user


def _replay(card: Card, history: list[tuple[int, int]], today: date) -> None:
    s, due = Schedule(), today - timedelta(days=history[0][0])
    for days_ago, quality in history:
        day = today - timedelta(days=days_ago)
        s, due = review(s, due, day, quality)
        card.reviews.append(Review(day=day, quality=quality, interval_days=s.interval_days))
    card.ease, card.interval_days, card.repetitions, card.due = s.ease, s.interval_days, s.repetitions, due
