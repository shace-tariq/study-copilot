import os
import tempfile
from pathlib import Path

# Must be set before studyapp is imported.
os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{os.environ['DATA_DIR']}/test.db"
os.environ.update(LLM_PROVIDER="anthropic", ANTHROPIC_API_KEY="", CLASSIFIER_URL="", FAST_MODEL="", SMART_MODEL="")

import hashlib  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from studyapp import api, db, llm, rag  # noqa: E402
from studyapp.providers import Reply  # noqa: E402


class FakeEmbedder:
    """Bag of hashed words: overlapping words give nearby vectors."""

    def _v(self, text):
        v = [0.0] * 256
        for w in text.lower().split():
            v[int(hashlib.md5(w.strip(".,?").encode()).hexdigest(), 16) % 256] += 1
        n = sum(x * x for x in v) ** 0.5 or 1
        return [x / n for x in v]

    def embed_documents(self, texts):
        return [self._v(t) for t in texts]

    embed_query = _v


class FakeReranker:
    def score(self, query, texts):
        q = set(query.lower().split())
        return [len(q & set(t.lower().split())) / (len(q) or 1) for t in texts]


class FakeProvider:
    """Replies come from `queue`: a str for text, a pydantic model for structured output, or an exception."""

    def __init__(self):
        self.queue, self.calls = [], []

    def complete(self, *, schema=None, **kw):
        self.calls.append({"schema": schema, **kw})
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return Reply(text=item if schema is None else "", parsed=None if schema is None else item,
                     input_tokens=1000, output_tokens=100)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(rag, "embedder", FakeEmbedder)
    monkeypatch.setattr(rag, "reranker", FakeReranker)
    db.Base.metadata.drop_all(db.engine)
    db.Base.metadata.create_all(db.engine)
    api.throttle._hits.clear()
    rag._embed_once.cache_clear()


@pytest.fixture
def ai(monkeypatch):
    p = FakeProvider()
    monkeypatch.setattr(llm, "_provider", p)
    return p


@pytest.fixture
def client():
    with TestClient(api.app) as c:
        yield c


@pytest.fixture
def signup(client):
    def _signup(email="a@example.com", timezone="Asia/Karachi"):
        r = client.post("/auth/register", json={"email": email, "password": "correct horse", "timezone": timezone})
        assert r.status_code == 201, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}
    return _signup


@pytest.fixture
def demo(client):
    r = client.post("/auth/demo", json={"timezone": "UTC"})
    assert r.status_code == 201, r.text
    client.headers["Authorization"] = f"Bearer {r.json()['token']}"
    client.course_id = client.get("/courses").json()[0]["id"]
    return client


@pytest.fixture
def notes_pdf(tmp_path) -> Path:
    from studyapp.sample_course import build_pdf
    return build_pdf(tmp_path / "ml.pdf")
