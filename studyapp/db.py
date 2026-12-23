"""Tables and database session. Works on SQLite (local) and Postgres (hosted)."""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from .config import config


def utcnow() -> datetime:
    """Naive UTC, so SQLite and Postgres compare the same way."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


def _fk(target: str) -> Mapped[int]:
    return mapped_column(ForeignKey(target, ondelete="CASCADE"), index=True)


_CHILDREN = {"cascade": "all, delete-orphan", "passive_deletes": True}


class User(Base):
    __tablename__ = "users"
    __table_args__ = {"sqlite_autoincrement": True}  # never reuse a deleted row's id
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    is_guest: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    courses: Mapped[list["Course"]] = relationship(back_populates="user", **_CHILDREN)


class LoginSession(Base):
    __tablename__ = "login_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = _fk("users.id")
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class LLMCall(Base):
    """One row per model call: the daily cap and the cost figures both read this."""
    __tablename__ = "llm_calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    # No foreign key: deleting a guest must not refund the site-wide daily cap.
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    purpose: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Course(Base):
    __tablename__ = "courses"
    __table_args__ = {"sqlite_autoincrement": True}  # never reuse a deleted row's id
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _fk("users.id")
    name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    user: Mapped[User] = relationship(back_populates="courses")
    documents: Mapped[list["Document"]] = relationship(back_populates="course", order_by="Document.id", **_CHILDREN)
    decks: Mapped[list["Deck"]] = relationship(back_populates="course", order_by="Deck.id", **_CHILDREN)
    quizzes: Mapped[list["Quiz"]] = relationship(back_populates="course", order_by="Quiz.id", **_CHILDREN)


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = _fk("courses.id")
    filename: Mapped[str] = mapped_column(String(200))
    chunks: Mapped[int] = mapped_column(Integer, default=0)
    subject: Mapped[str | None] = mapped_column(String(60))
    subject_score: Mapped[float | None] = mapped_column(Float)
    subject_source: Mapped[str | None] = mapped_column(String(20))  # classifier | ai | user
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    course: Mapped[Course] = relationship(back_populates="documents")
    pages: Mapped[list["Page"]] = relationship(back_populates="document", order_by="Page.number", **_CHILDREN)


class Page(Base):
    """Text of one page. The source of truth for quotes, and what a lost vector index is rebuilt from."""
    __tablename__ = "pages"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = _fk("documents.id")
    number: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    document: Mapped[Document] = relationship(back_populates="pages")


class Deck(Base):
    __tablename__ = "decks"
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = _fk("courses.id")
    title: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    course: Mapped[Course] = relationship(back_populates="decks")
    cards: Mapped[list["Card"]] = relationship(back_populates="deck", order_by="Card.id", **_CHILDREN)


class Card(Base):
    __tablename__ = "cards"
    id: Mapped[int] = mapped_column(primary_key=True)
    deck_id: Mapped[int] = _fk("decks.id")
    front: Mapped[str] = mapped_column(Text)
    back: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(200), default="")
    page: Mapped[int] = mapped_column(Integer, default=0)
    quote: Mapped[str] = mapped_column(Text, default="")
    # SM-2 state
    ease: Mapped[float] = mapped_column(Float, default=2.5)
    interval_days: Mapped[int] = mapped_column(Integer, default=0)
    repetitions: Mapped[int] = mapped_column(Integer, default=0)
    due: Mapped[date] = mapped_column(Date, index=True)
    deck: Mapped[Deck] = relationship(back_populates="cards")
    reviews: Mapped[list["Review"]] = relationship(**_CHILDREN)


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    card_id: Mapped[int] = _fk("cards.id")
    day: Mapped[date] = mapped_column(Date, index=True)  # in the user's time zone
    quality: Mapped[int] = mapped_column(Integer)
    interval_days: Mapped[int] = mapped_column(Integer)  # interval after this review


class Quiz(Base):
    __tablename__ = "quizzes"
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = _fk("courses.id")
    title: Mapped[str] = mapped_column(String(160))
    difficulty: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    course: Mapped[Course] = relationship(back_populates="quizzes")
    questions: Mapped[list["Question"]] = relationship(back_populates="quiz", order_by="Question.id", **_CHILDREN)
    attempts: Mapped[list["Attempt"]] = relationship(back_populates="quiz", order_by="Attempt.id", **_CHILDREN)


class Question(Base):
    __tablename__ = "questions"
    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = _fk("quizzes.id")
    type: Mapped[str] = mapped_column(String(10))  # mcq | short
    question: Mapped[str] = mapped_column(Text)
    options: Mapped[list] = mapped_column(JSON, default=list)
    answer: Mapped[str] = mapped_column(Text)
    explanation: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(200))
    page: Mapped[int] = mapped_column(Integer)
    quote: Mapped[str] = mapped_column(Text)
    quiz: Mapped[Quiz] = relationship(back_populates="questions")


class Attempt(Base):
    __tablename__ = "attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = _fk("quizzes.id")
    score: Mapped[float | None] = mapped_column(Float)  # 0..1 over graded answers; None if none were graded
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    quiz: Mapped[Quiz] = relationship(back_populates="attempts")
    responses: Mapped[list["Response"]] = relationship(order_by="Response.id", **_CHILDREN)


class Response(Base):
    __tablename__ = "responses"
    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = _fk("attempts.id")
    question_id: Mapped[int] = _fk("questions.id")
    text: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[float | None] = mapped_column(Float)  # 0, 0.5, 1; None = could not be graded
    feedback: Mapped[str] = mapped_column(Text, default="")
    question: Mapped[Question] = relationship()


def make_engine(url: str):
    if url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

        @event.listens_for(engine, "connect")
        def _pragmas(conn, _):  # SQLite ignores foreign keys unless asked
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA journal_mode=WAL")
        return engine
    return create_engine(url, pool_pre_ping=True)  # free Postgres tiers drop idle connections


if config.database_url.startswith("sqlite"):
    config.data_dir.mkdir(parents=True, exist_ok=True)
engine = make_engine(config.database_url)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)


def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
