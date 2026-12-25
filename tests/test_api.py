"""The HTTP API end to end, with fake models."""
from datetime import timedelta

import pytest

from studyapp import api, config as cfg, db, rag, sample_course
from studyapp.generate import CardItem, CardItems, QuizItem, QuizItems
from studyapp.grading import Grade
from studyapp.providers import LLMError
from studyapp.tagging import SubjectTag


def _upload(client, course_id, path, headers=None):
    with path.open("rb") as f:
        return client.post(f"/courses/{course_id}/documents", files={"file": (path.name, f)}, headers=headers)


def test_accounts(client, signup):
    h = signup()
    assert client.get("/me", headers=h).json()["timezone"] == "Asia/Karachi"
    assert client.get("/me").status_code == 401
    assert client.post("/auth/register", json={"email": "A@example.com", "password": "12345678"}).status_code == 409
    assert client.post("/auth/register", json={"email": "nope", "password": "12345678"}).status_code == 422
    assert client.post("/auth/login", json={"email": "a@example.com", "password": "correct horse"}).status_code == 200
    client.post("/auth/logout", headers=h)
    assert client.get("/me", headers=h).status_code == 401


def test_login_is_throttled(client, signup):
    signup()
    bad = {"email": "a@example.com", "password": "wrong wrong"}
    assert [client.post("/auth/login", json=bad).status_code for _ in range(6)] == [401] * 5 + [429]


def test_upload_ask_and_view_page(client, signup, ai, notes_pdf):
    h = signup()
    cid = client.post("/courses", json={"name": "ML"}, headers=h).json()["id"]
    assert client.post(f"/courses/{cid}/ask", json={"question": "hi"}, headers=h).status_code == 409

    ai.queue = [SubjectTag(subject="computer science")]
    d = _upload(client, cid, notes_pdf, h).json()
    assert (d["pages"], d["subject"], d["subject_source"]) == (8, "computer science", "ai") and d["chunks"] >= 8

    ai.queue = ["One full pass is an epoch [ml.pdf, p. 4]. Bonus [ml.pdf, p. 99]."]
    a = client.post(f"/courses/{cid}/ask", json={"question": "What is an epoch of training data?"}, headers=h).json()
    assert a["citations"] == [{"source": "ml.pdf", "page": 4, "quote": a["citations"][0]["quote"]}] and not a["refused"]
    assert ai.calls[-1]["effort"] == "low" and ai.calls[-1]["max_tokens"] >= 4000

    quote = a["citations"][0]["quote"]
    assert quote == "One full pass over the training data is called an epoch."

    ai.queue = ["An epoch is one pass."]  # no citation: must become a refusal
    assert client.post(f"/courses/{cid}/ask", json={"question": "epoch?"}, headers=h).json()["refused"]

    r = client.get(f"/courses/{cid}/page", params={"source": "ml.pdf", "page": 4}, headers=h)
    marked = client.get(f"/courses/{cid}/page", params={"source": "ml.pdf", "page": 4, "quote": quote}, headers=h)
    assert marked.content != r.content  # the sentence is highlighted
    assert r.headers["content-type"] == "image/png"
    assert client.get(f"/courses/{cid}/page", params={"source": "../x", "page": 1}, headers=h).status_code == 404

    ai.queue = [SubjectTag(subject="mathematics")]
    _upload(client, cid, notes_pdf, h)  # same name replaces
    docs = client.get(f"/courses/{cid}/documents", headers=h).json()
    assert len(docs) == 1 and docs[0]["subject"] == "mathematics"
    assert client.delete(f"/documents/{docs[0]['id']}", headers=h).status_code == 204
    assert client.get(f"/courses/{cid}/documents", headers=h).json() == []


def test_bad_uploads(client, signup, tmp_path):
    h = signup()
    cid = client.post("/courses", json={"name": "x"}, headers=h).json()["id"]
    for name, data, status in [("a.exe", b"x", 415), ("a.pdf", b"not a pdf", 422), ("a.txt", b"  ", 422)]:
        p = tmp_path / name
        p.write_bytes(data)
        assert _upload(client, cid, p, h).status_code == status
    folder = api.user_dir(client.get("/me", headers=h).json()["id"]) / str(cid)
    assert list(folder.iterdir()) == []  # nothing left behind


def test_untagged_when_ai_is_down(client, signup, ai, notes_pdf):
    h = signup()
    cid = client.post("/courses", json={"name": "x"}, headers=h).json()["id"]
    ai.queue = [LLMError("down")]
    r = _upload(client, cid, notes_pdf, h)
    assert r.status_code == 201 and r.json()["subject"] is None


def test_other_users_get_404(demo, signup):
    h = signup("b@example.com")
    deck = demo.get(f"/courses/{demo.course_id}/decks").json()[0]["id"]
    card = demo.get("/review").json()[0]["id"]
    quiz = demo.get(f"/courses/{demo.course_id}/quizzes").json()[0]["id"]
    c = demo.course_id
    for method, url, body in [
        ("GET", f"/courses/{c}/documents", None), ("DELETE", f"/courses/{c}", None), ("GET", f"/decks/{deck}", None),
        ("DELETE", f"/cards/{card}", None), ("POST", f"/cards/{card}/review", {"quality": 5}),
        ("GET", f"/quizzes/{quiz}", None), ("POST", f"/quizzes/{quiz}/attempts", {"answers": {}}),
        ("GET", f"/courses/{c}/page?source={sample_course.FILENAME}&page=1", None),
        ("POST", f"/courses/{c}/ask", {"question": "x"}),
    ]:
        assert demo.request(method, url, json=body, headers=h).status_code == 404, url
    assert demo.get("/review", headers=h).json() == []


def test_demo_works_without_any_ai_key(demo):
    s = demo.get("/stats").json()
    assert s["cards"] == 12 and s["due"] > 0 and s["streak"] >= 1 and s["ai"]["calls"] == 0
    quiz = demo.get(f"/courses/{demo.course_id}/quizzes").json()[0]
    q = demo.get(f"/quizzes/{quiz['id']}").json()
    assert "answer" not in q["questions"][0]
    right = {x["question"]: x["answer"] for x in sample_course.QUIZ}
    answers = {x["id"]: right[x["question"]] if x["type"] == "mcq" else "because it is faster" for x in q["questions"]}
    answers[q["questions"][0]["id"]] = "The learning rate is now too high"
    r = demo.post(f"/quizzes/{quiz['id']}/attempts", json={"answers": answers}).json()
    assert r["score"] == 0.75 and r["ungraded"] == 1  # free text can't be graded without a key, and isn't marked wrong
    assert demo.post(f"/attempts/{r['id']}/cards").json() == {"added": 1}
    assert demo.post(f"/attempts/{r['id']}/cards").json() == {"added": 0}
    r = demo.post(f"/courses/{demo.course_id}/ask", json={"question": "What is an epoch?"})
    assert r.status_code == 503 and "ANTHROPIC_API_KEY" in r.json()["detail"]


def test_come_back_tomorrow(demo, monkeypatch):
    before = demo.get("/review").json()
    assert next(c for c in before if c["repetitions"] == 0)["next_days"] == {"1": 1, "3": 1, "4": 1, "5": 1}
    for c in before:
        demo.post(f"/cards/{c['id']}/review", json={"quality": 4})
    assert demo.get("/review").json() == []
    real = api.today_for
    monkeypatch.setattr(api, "today_for", lambda u: real(u) + timedelta(days=1))
    due = {c["id"] for c in demo.get("/review").json()}
    assert {c["id"] for c in before if c["repetitions"] == 0} <= due  # first-timers come back after one day
    assert demo.get("/stats").json()["streak"] >= 1


def test_generate_quiz_and_grade(demo, ai):
    src = dict(source=sample_course.FILENAME, page=4, quote="One full pass over the training data is called an epoch.")
    ai.queue = [QuizItems(items=[QuizItem(type="short", question="Define epoch.", options=[], answer="One full pass over the data.",
                                          explanation="", **src)])]
    q = demo.post(f"/courses/{demo.course_id}/quizzes", json={"count": 1, "types": "short"}).json()
    assert q["questions"] == 1 and ai.calls[-1]["model"] == "claude-sonnet-5-5"
    qid = demo.get(f"/quizzes/{q['id']}").json()["questions"][0]["id"]

    def attempt(text):
        return demo.post(f"/quizzes/{q['id']}/attempts", json={"answers": {qid: text}}).json()
    n = len(ai.calls)
    assert attempt("one full pass over the data")["score"] == 1.0 and attempt("")["score"] == 0.0
    assert len(ai.calls) == n  # exact and empty answers cost nothing
    ai.queue = [Grade(verdict="partial", feedback="Nearly.")]
    r = attempt("a pass")
    assert r["score"] == 0.5 and r["results"][0]["feedback"] == "Nearly."


def test_generate_cards_and_manage_deck(demo, ai):
    ai.queue = [CardItems(items=[CardItem(front="Epoch?", back="One pass.", source=sample_course.FILENAME, page=1,
                                          quote="One full pass over the training data is called an epoch")])]
    d = demo.post(f"/courses/{demo.course_id}/decks", json={"count": 1, "topic": "gradient descent"}).json()
    card = demo.get(f"/decks/{d['id']}").json()["cards"][0]
    assert card["page"] == 4  # wrong page corrected
    assert demo.post(f"/decks/{d['id']}/cards", json={"front": "a", "back": "b"}).status_code == 201
    assert demo.delete(f"/cards/{card['id']}").status_code == 204
    assert demo.delete(f"/decks/{d['id']}").status_code == 204


def test_daily_caps(demo, ai, monkeypatch):
    ai.queue = ["x"] * 20
    ask = lambda: demo.post(f"/courses/{demo.course_id}/ask", json={"question": "epoch"}).status_code  # noqa: E731
    object.__setattr__(cfg.config, "guest_daily_calls", 2)
    try:
        assert [ask() for _ in range(3)] == [200, 200, 429]
        object.__setattr__(cfg.config, "guest_daily_calls", 15)
        monkeypatch.setitem(cfg.config.__dict__, "site_daily_calls", 2)
        assert ask() == 429
    finally:
        object.__setattr__(cfg.config, "guest_daily_calls", 15)


def test_index_is_rebuilt_after_the_disk_is_wiped(demo, ai):
    rag.drop_course(demo.course_id)
    ai.queue = ["An epoch [intro_to_ml.pdf, p. 4]."]
    r = demo.post(f"/courses/{demo.course_id}/ask", json={"question": "What is one full pass called an epoch?"}).json()
    assert [(c["source"], c["page"]) for c in r["citations"]] == [("intro_to_ml.pdf", 4)]


def test_old_guests_are_purged_and_accounts_can_be_deleted(demo, client):
    with db.SessionLocal() as s:
        g = s.query(db.User).one()
        g.created_at -= timedelta(days=3)
        folder = api.user_dir(g.id)
        s.commit()
    assert folder.exists()
    token = client.post("/auth/demo", json={}).json()["token"]
    with db.SessionLocal() as s:
        assert s.query(db.User).count() == 1 and s.query(db.Card).count() == 12
    assert not folder.exists()
    assert client.delete("/me", headers={"Authorization": f"Bearer {token}"}).status_code == 204
    with db.SessionLocal() as s:
        assert [s.query(m).count() for m in (db.User, db.Course, db.Page, db.Card, db.Review, db.Question)] == [0] * 6


@pytest.mark.parametrize("tz", ["Mars/Phobos", "../etc/passwd", ""])
def test_unknown_time_zone_falls_back(client, tz):
    assert client.post("/auth/demo", json={"timezone": tz}).json()["user"]["timezone"] == "UTC"


def test_new_course_ignores_a_leftover_index(client, signup, ai, notes_pdf):
    """Switching to an empty database starts ids at 1 again while the old search index is still on disk."""
    from studyapp import rag
    from studyapp.db import Course, Document, Page
    old = Document(filename="secret.txt", course_id=1, pages=[Page(number=1, text="An epoch is a secret.")])
    old.course = Course(id=1, documents=[old])
    rag.index_document(old)
    h = signup()
    cid = client.post("/courses", json={"name": "ML"}, headers=h).json()["id"]
    assert cid == 1 and rag._store(cid).count() == 0
