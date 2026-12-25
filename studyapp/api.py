"""FastAPI back end.

    uvicorn studyapp.api:app --port 8100      # interactive docs at /docs
"""
from __future__ import annotations

import re
import shutil
import threading
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response as RawResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import rag, security, seed, srs
from .config import config
from .db import (Attempt, Card, Course, Deck, Document, LLMCall, LoginSession, Page, Question, Quiz, Response, Review,
                 SessionLocal, User, get_db, init_db, utcnow)
from .generate import generate_cards, generate_quiz, pick_passages
from .grading import grade
from .llm import LLM, LLMError, cost_usd
from .tagging import tag_note, wake_classifier

EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
throttle = security.Throttle()
bearer = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    threading.Thread(target=seed.warm_up, daemon=True).start()
    yield


app = FastAPI(title="AI study assistant", version="1.0", lifespan=lifespan)


@app.exception_handler(LLMError)
def _llm_error(_: Request, e: LLMError):
    return JSONResponse({"detail": str(e)}, status_code=e.status)


# ---------- dependencies ----------

def current_user(cred: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User:
    user = security.user_for_token(db, cred.credentials) if cred else None
    if user is None:
        raise HTTPException(401, "Please log in.")
    return user


def get_llm(db: Session = Depends(get_db), user: User = Depends(current_user)) -> LLM:
    return LLM(db, user)


# How each kind of row reaches its course, and so its owner.
_PATHS = {Course: [], Document: [Document.course], Deck: [Deck.course], Quiz: [Quiz.course],
          Card: [Card.deck, Deck.course], Attempt: [Attempt.quiz, Quiz.course]}


def own(db: Session, model, row_id: int, user: User):
    """Load a row only if it belongs to `user`; anything else is a 404, so ids can't be probed."""
    q = select(model).where(model.id == row_id)
    for rel in _PATHS[model]:
        q = q.join(rel)
    row = db.scalar(q.where(Course.user_id == user.id))
    if row is None:
        raise HTTPException(404, f"{model.__name__} not found.")
    return row


def today_for(user: User) -> date:
    return datetime.now(ZoneInfo(user.timezone)).date()


def user_dir(user_id: int) -> Path:
    return config.data_dir / "uploads" / str(user_id)


def doc_path(doc: Document) -> Path:
    return user_dir(doc.course.user_id) / str(doc.course_id) / doc.filename


# ---------- accounts ----------

class Tz(BaseModel):
    timezone: str = "UTC"

    @field_validator("timezone")
    @classmethod
    def _known(cls, v: str) -> str:
        try:
            ZoneInfo(v)
            return v
        except (KeyError, ValueError, OSError):
            return "UTC"


class Credentials(Tz):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=200)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not EMAIL_RE.fullmatch(v):
            raise ValueError("not a valid email address")
        return v


def _me(user: User) -> dict:
    return {"id": user.id, "email": user.email, "is_guest": user.is_guest, "timezone": user.timezone}


@app.post("/auth/register", status_code=201)
def register(body: Credentials, db: Session = Depends(get_db)):
    user = User(email=body.email, password_hash=security.hash_password(body.password), timezone=body.timezone)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "That email already has an account.")
    return {"token": security.start_session(db, user, config.session_days * 24), "user": _me(user)}


@app.post("/auth/login")
def login(body: Credentials, db: Session = Depends(get_db)):
    if throttle.blocked(body.email):
        raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")
    user = db.scalar(select(User).where(User.email == body.email))
    if not security.verify_password(body.password, user.password_hash if user else security.DUMMY_HASH) or not user:
        throttle.fail(body.email)
        raise HTTPException(401, "Wrong email or password.")
    throttle.clear(body.email)
    wake_classifier()
    if body.timezone != "UTC" and body.timezone != user.timezone:
        user.timezone = body.timezone
        db.commit()
    return {"token": security.start_session(db, user, config.session_days * 24), "user": _me(user)}


@app.post("/auth/demo", status_code=201)
def demo(body: Tz, tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """A private guest account filled with a sample course. No sign-up, removed after a day."""
    tasks.add_task(_purge_guests)  # after the reply, so the visitor does not wait for it
    wake_classifier()
    user = seed.create_guest(db, body.timezone, today=datetime.now(ZoneInfo(body.timezone)).date(),
                             upload_dir=user_dir)
    return {"token": security.start_session(db, user, config.guest_hours), "user": _me(user)}


def _purge_guests() -> None:
    cutoff = utcnow() - timedelta(hours=config.guest_hours)
    with SessionLocal() as db:
        for guest in db.scalars(select(User).where(User.is_guest, User.created_at < cutoff)).all():
            _delete_user(db, guest)
        for s in db.scalars(select(LoginSession).where(LoginSession.expires_at < utcnow())).all():
            db.delete(s)
        db.commit()


def _delete_user(db: Session, user: User) -> None:
    for c in user.courses:
        rag.drop_course(c.id)
    shutil.rmtree(user_dir(user.id), ignore_errors=True)
    db.delete(user)
    db.commit()


@app.post("/auth/logout", status_code=204)
def logout(cred: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)):
    if cred:
        security.end_session(db, cred.credentials)


@app.get("/me")
def me(user: User = Depends(current_user)):
    return _me(user)


@app.delete("/me", status_code=204)
def delete_me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Delete the account with all notes, decks, quizzes and history."""
    _delete_user(db, user)


# ---------- courses and notes ----------

class CourseIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


def _doc(d: Document) -> dict:
    return {"id": d.id, "filename": d.filename, "pages": len(d.pages), "chunks": d.chunks, "subject": d.subject,
            "subject_score": d.subject_score, "subject_source": d.subject_source}


@app.get("/courses")
def list_courses(user: User = Depends(current_user), db: Session = Depends(get_db)):
    def count(model):
        return select(func.count()).select_from(model).where(model.course_id == Course.id).scalar_subquery()

    due = (select(func.count()).select_from(Card).join(Card.deck)
           .where(Deck.course_id == Course.id, Card.due <= today_for(user)).scalar_subquery())
    rows = db.execute(select(Course.id, Course.name, count(Document).label("documents"), count(Deck).label("decks"),
                             count(Quiz).label("quizzes"), due.label("due"))
                      .where(Course.user_id == user.id).order_by(Course.id))
    return [dict(r) for r in rows.mappings()]


@app.post("/courses", status_code=201)
def create_course(body: CourseIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = Course(user_id=user.id, name=body.name.strip() or "Untitled")
    db.add(c)
    db.flush()
    rag.drop_course(c.id)  # after a switch to a new database, an old index can carry the same id
    db.commit()
    return {"id": c.id, "name": c.name}


@app.delete("/courses/{course_id}", status_code=204)
def delete_course(course_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = own(db, Course, course_id, user)
    rag.drop_course(c.id)
    shutil.rmtree(user_dir(user.id) / str(c.id), ignore_errors=True)
    db.delete(c)
    db.commit()


@app.get("/courses/{course_id}/documents")
def list_documents(course_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [_doc(d) for d in own(db, Course, course_id, user).documents]


@app.post("/courses/{course_id}/documents", status_code=201)
def upload(course_id: int, file: UploadFile, user: User = Depends(current_user), db: Session = Depends(get_db),
           llm: LLM = Depends(get_llm)):
    """Add a PDF, .txt or .md file. Uploading the same file name again replaces the old version."""
    course = own(db, Course, course_id, user)
    name = rag.safe_filename(file.filename or "")
    if not re.fullmatch(r".+\.(pdf|txt|md)", name, re.I):
        raise HTTPException(415, "Upload a PDF, .txt or .md file.")
    data = file.file.read(config.max_upload_mb * 2**20 + 1)
    if len(data) > config.max_upload_mb * 2**20:
        raise HTTPException(413, f"Files can be up to {config.max_upload_mb} MB.")
    folder = user_dir(user.id) / str(course.id)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".incoming-{security.secrets.token_hex(6)}{Path(name).suffix}"
    tmp.write_bytes(data)
    try:
        try:
            pages = rag.read_pages(tmp)
        except Exception as e:  # PyMuPDF raises several types on broken or locked files
            raise HTTPException(422, "Could not read this file. Is it damaged or password protected?") from e
        if not pages:
            raise HTTPException(422, "No text found. Scanned PDFs need OCR first.")
        if len(pages) > config.max_pages:
            raise HTTPException(413, f"Files can have up to {config.max_pages} pages.")
        tag = tag_note(" ".join(t for _, t in pages[:3]), llm)
        for old in [d for d in course.documents if d.filename == name]:
            course.documents.remove(old)
        db.flush()
        doc = Document(filename=name, pages=[Page(number=n, text=t.replace("\x00", "")) for n, t in pages])
        if tag:
            doc.subject, doc.subject_source, doc.subject_score = tag.subject, tag.source, tag.score
        course.documents.append(doc)
        db.flush()
        doc.chunks = rag.index_document(doc)
        tmp.replace(folder / name)
        db.commit()
    finally:
        tmp.unlink(missing_ok=True)
    return _doc(doc)


class SubjectIn(BaseModel):
    subject: str = Field(min_length=1, max_length=60)


@app.patch("/documents/{doc_id}")
def set_subject(doc_id: int, body: SubjectIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = own(db, Document, doc_id, user)
    d.subject, d.subject_source, d.subject_score = body.subject.strip().lower(), "user", None
    db.commit()
    return _doc(d)


@app.delete("/documents/{doc_id}", status_code=204)
def delete_document(doc_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Cards and quizzes made from the file stay; they carry their own quote."""
    d = own(db, Document, doc_id, user)
    rag.remove_document(d.course_id, d.filename)
    doc_path(d).unlink(missing_ok=True)
    db.delete(d)
    db.commit()


@app.get("/courses/{course_id}/page")
def show_page(course_id: int, source: str, page: int, quote: str = "", user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    """A cited page: a PNG with `quote` highlighted, or its text if there is no PDF on disk."""
    course = own(db, Course, course_id, user)
    doc = next((d for d in course.documents if d.filename == source), None)
    row = next((p for p in doc.pages if p.number == page), None) if doc else None
    if row is None:
        raise HTTPException(404, "That page is no longer in this course.")
    path = doc_path(doc)
    if path.suffix.lower() == ".pdf" and path.exists():
        return RawResponse(rag.page_image(path, page, quote[:1000]), media_type="image/png")
    return {"text": row.text}


# ---------- questions with citations ----------

class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    history: list[Turn] = Field(default_factory=list, max_length=6)


@app.post("/courses/{course_id}/ask")
def ask(course_id: int, body: AskIn, user: User = Depends(current_user), db: Session = Depends(get_db),
        llm: LLM = Depends(get_llm)):
    course = own(db, Course, course_id, user)
    if not course.documents:
        raise HTTPException(409, "Add some notes to this course first.")
    a = rag.answer(course, body.question, llm.as_client("ask", "low"), [t.model_dump() for t in body.history])
    return {"answer": a.text, "refused": a.refused, "model": a.model,
            "citations": [{"source": s, "page": p, "quote": rag.supporting_sentence(a, s, p)} for s, p in a.citations],
            "passages": [{"source": h["source"], "page": h["page"], "text": h["text"],
                          "score": h.get("rerank_score")} for h in a.sources]}


# ---------- flashcards ----------

class GenerateIn(BaseModel):
    topic: str = Field(default="", max_length=200)
    document_ids: list[int] = Field(default_factory=list)


class CardsIn(GenerateIn):
    count: int = Field(default=10, ge=1, le=20)


class ManualCard(BaseModel):
    front: str = Field(min_length=1, max_length=2000)
    back: str = Field(min_length=1, max_length=2000)


class ReviewIn(BaseModel):
    quality: int = Field(ge=0, le=5)


def _next_days(c: Card, today: date) -> dict[int, int]:
    """Days until the card comes back, for each answer button."""
    s = srs.Schedule(c.ease, c.interval_days, c.repetitions)
    return {q: (srs.review(s, c.due, today, q)[1] - today).days for q in (1, 3, 4, 5)}


def _card(c: Card) -> dict:
    return {"id": c.id, "deck_id": c.deck_id, "front": c.front, "back": c.back, "source": c.source, "page": c.page,
            "quote": c.quote, "due": c.due.isoformat(), "interval_days": c.interval_days, "ease": c.ease,
            "repetitions": c.repetitions}


def _passages(course: Course, body: GenerateIn):
    passages = pick_passages(course, topic=body.topic, document_ids=body.document_ids, search=rag.search)
    if not passages:
        raise HTTPException(409, "Add some notes to this course first.")
    return passages


@app.post("/courses/{course_id}/decks", status_code=201)
def create_deck(course_id: int, body: CardsIn, user: User = Depends(current_user), db: Session = Depends(get_db),
                llm: LLM = Depends(get_llm)):
    """Generate a deck of flashcards from the notes."""
    course = own(db, Course, course_id, user)
    out = generate_cards(llm, _passages(course, body), n=body.count, topic=body.topic)
    deck = Deck(title=body.topic.strip()[:160] or f"{course.name}: key ideas", course_id=course.id,
                cards=[Card(**i, due=today_for(user)) for i in out.items])
    db.add(deck)
    db.commit()
    return {"id": deck.id, "title": deck.title, "cards": len(deck.cards), "dropped": len(out.dropped)}


@app.get("/courses/{course_id}/decks")
def list_decks(course_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    today = today_for(user)
    return [{"id": d.id, "title": d.title, "cards": len(d.cards), "due": sum(c.due <= today for c in d.cards)}
            for d in own(db, Course, course_id, user).decks]


@app.get("/decks/{deck_id}")
def get_deck(deck_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = own(db, Deck, deck_id, user)
    return {"id": d.id, "title": d.title, "cards": [_card(c) for c in d.cards]}


@app.delete("/decks/{deck_id}", status_code=204)
def delete_deck(deck_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(own(db, Deck, deck_id, user))
    db.commit()


@app.post("/decks/{deck_id}/cards", status_code=201)
def add_card(deck_id: int, body: ManualCard, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = Card(deck_id=own(db, Deck, deck_id, user).id, front=body.front, back=body.back, due=today_for(user))
    db.add(c)
    db.commit()
    return _card(c)


@app.delete("/cards/{card_id}", status_code=204)
def delete_card(card_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(own(db, Card, card_id, user))
    db.commit()


@app.get("/review")
def due_cards(course_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Cards due today, longest overdue first."""
    q = select(Card, Course.id).join(Card.deck).join(Deck.course).where(Course.user_id == user.id,
                                                                        Card.due <= today_for(user))
    if course_id is not None:
        q = q.where(Course.id == course_id)
    today = today_for(user)
    return [{**_card(c), "course_id": cid, "next_days": _next_days(c, today)}
            for c, cid in db.execute(q.order_by(Card.due, Card.id))]


@app.post("/cards/{card_id}/review")
def review_card(card_id: int, body: ReviewIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c, today = own(db, Card, card_id, user), today_for(user)
    s, c.due = srs.review(srs.Schedule(c.ease, c.interval_days, c.repetitions), c.due, today, body.quality)
    c.ease, c.interval_days, c.repetitions = s.ease, s.interval_days, s.repetitions
    db.add(Review(card_id=c.id, day=today, quality=body.quality, interval_days=s.interval_days))
    db.commit()
    return _card(c)


# ---------- quizzes ----------

class QuizIn(GenerateIn):
    count: int = Field(default=6, ge=1, le=15)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    types: Literal["mixed", "mcq", "short"] = "mixed"


class AttemptIn(BaseModel):
    answers: dict[int, str]  # question id -> answer text; for multiple choice, the option's text


@app.post("/courses/{course_id}/quizzes", status_code=201)
def create_quiz(course_id: int, body: QuizIn, user: User = Depends(current_user), db: Session = Depends(get_db),
                llm: LLM = Depends(get_llm)):
    course = own(db, Course, course_id, user)
    out = generate_quiz(llm, _passages(course, body), n=body.count, difficulty=body.difficulty, types=body.types,
                        topic=body.topic)
    quiz = Quiz(course_id=course.id, title=body.topic.strip()[:160] or f"{course.name} quiz",
                difficulty=body.difficulty, questions=[Question(**i) for i in out.items])
    db.add(quiz)
    db.commit()
    return {"id": quiz.id, "title": quiz.title, "questions": len(quiz.questions), "dropped": len(out.dropped)}


@app.get("/courses/{course_id}/quizzes")
def list_quizzes(course_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [{"id": q.id, "title": q.title, "difficulty": q.difficulty, "questions": len(q.questions),
             "attempts": len(q.attempts),
             "best": max((a.score for a in q.attempts if a.score is not None), default=None)}
            for q in own(db, Course, course_id, user).quizzes]


@app.get("/quizzes/{quiz_id}")
def get_quiz(quiz_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The questions without their answers, which only come back with a graded attempt."""
    q = own(db, Quiz, quiz_id, user)
    return {"id": q.id, "title": q.title, "difficulty": q.difficulty, "course_id": q.course_id,
            "questions": [{"id": x.id, "type": x.type, "question": x.question, "options": x.options}
                          for x in q.questions]}


@app.delete("/quizzes/{quiz_id}", status_code=204)
def delete_quiz(quiz_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(own(db, Quiz, quiz_id, user))
    db.commit()


@app.post("/quizzes/{quiz_id}/attempts", status_code=201)
def attempt(quiz_id: int, body: AttemptIn, user: User = Depends(current_user), db: Session = Depends(get_db),
            llm: LLM = Depends(get_llm)):
    quiz = own(db, Quiz, quiz_id, user)
    graded = [(q, body.answers.get(q.id, "")) for q in quiz.questions]
    graded = [(q, text, grade(q, text, llm)) for q, text in graded]
    scores = [r.score for *_, r in graded if r.score is not None]
    a = Attempt(quiz_id=quiz.id, score=sum(scores) / len(scores) if scores else None,
                responses=[Response(question_id=q.id, text=t, score=r.score, feedback=r.feedback)
                           for q, t, r in graded])
    db.add(a)
    db.commit()
    return {"id": a.id, "score": a.score, "ungraded": len(graded) - len(scores),
            "results": [{"question_id": q.id, "type": q.type, "question": q.question, "your_answer": t,
                         "score": r.score, "feedback": r.feedback, "answer": q.answer, "explanation": q.explanation,
                         "source": q.source, "page": q.page, "quote": q.quote} for q, t, r in graded]}


@app.post("/attempts/{attempt_id}/cards", status_code=201)
def missed_to_cards(attempt_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Turn the questions you got wrong into flashcards due today. Safe to call twice."""
    a = own(db, Attempt, attempt_id, user)
    course, title = a.quiz.course, "Missed quiz questions"
    deck = next((d for d in course.decks if d.title == title), None)
    if deck is None:
        deck = Deck(title=title)
        course.decks.append(deck)
    have, added = {c.front for c in deck.cards}, 0
    for r in a.responses:
        q = r.question
        if r.score is not None and r.score < 1 and q.question not in have:
            deck.cards.append(Card(front=q.question, back=q.answer, source=q.source, page=q.page, quote=q.quote,
                                   due=today_for(user)))
            added += 1
    if added:
        db.commit()
    else:
        db.rollback()  # don't leave an empty deck behind
    return {"added": added}


# ---------- progress ----------

@app.get("/stats")
def stats(user: User = Depends(current_user), db: Session = Depends(get_db)):
    today = today_for(user)
    mine = select(Card).join(Card.deck).join(Deck.course).where(Course.user_id == user.id)
    cards = db.scalars(mine).all()
    reviews = db.scalars(select(Review).join(Card, Review.card_id == Card.id).join(Card.deck).join(Deck.course)
                         .where(Course.user_id == user.id)).all()
    days = {r.day for r in reviews}
    streak, d = 0, today if today in days else today - timedelta(days=1)
    while d in days:
        streak, d = streak + 1, d - timedelta(days=1)
    recent = [r for r in reviews if r.day > today - timedelta(days=30)]
    attempts = db.execute(select(Attempt.created_at, Attempt.score, Quiz.title, Course.name).join(Attempt.quiz)
                          .join(Quiz.course).where(Course.user_id == user.id, Attempt.score.is_not(None))
                          .order_by(Attempt.id)).all()
    calls = db.execute(select(LLMCall.model, func.count(), func.sum(LLMCall.input_tokens),
                              func.sum(LLMCall.output_tokens)).where(LLMCall.user_id == user.id)
                       .group_by(LLMCall.model)).all()
    tz = ZoneInfo(user.timezone)
    return {
        "today": today.isoformat(), "cards": len(cards), "due": sum(c.due <= today for c in cards),
        "learned": sum(c.interval_days >= 21 for c in cards), "streak": streak,
        "retention": sum(r.quality >= 3 for r in recent) / len(recent) if recent else None,
        "reviews": [{"day": (x := today - timedelta(days=i)).isoformat(), "count": sum(r.day == x for r in reviews)}
                    for i in range(13, -1, -1)],
        "forecast": [{"day": (x := today + timedelta(days=i)).isoformat(),
                      "count": sum(c.due == x or (i == 0 and c.due < x) for c in cards)} for i in range(14)],
        "quizzes": [{"day": t.replace(tzinfo=timezone.utc).astimezone(tz).date().isoformat(), "score": s,
                     "title": title, "course": name} for t, s, title, name in attempts],
        "ai": {"calls": sum(n for _, n, _, _ in calls), "cost_usd": sum(cost_usd(m, i, o) for m, _, i, o in calls)},
    }


@app.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"status": "ok"}
