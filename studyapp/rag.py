"""Bridge to project 1's `ragdocs` package. Nothing else in the app imports retrieval code.

Each course gets its own Chroma collection, so a search can never return another user's notes.
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import replace
from pathlib import Path

from ragdocs.answer import Answer, answer_question
from ragdocs.config import settings as rag_settings
from ragdocs.embed import get_embedder
from ragdocs.ingest import Chunk, _chunk_id, extract_pages, split_words
from ragdocs.rerank import get_reranker
from ragdocs.retrieve import retrieve
from ragdocs.store import VectorStore

from .config import config
from .db import Course, Document

log = logging.getLogger(__name__)
TEXT_PAGE_WORDS = 350
_lock = threading.Lock()  # one index write at a time; Chroma's on-disk store is single-writer


_load_lock = threading.Lock()  # or a request during warm_up() would load a second copy


# Tests replace these two with tiny fakes.
def embedder():
    with _load_lock:
        return get_embedder(rag_settings.embed_model)


def reranker():
    with _load_lock:
        return get_reranker(rag_settings.rerank_model)


def warm_up(sample: Document) -> None:
    """Load both models and embed the sample course at start-up, so no visitor waits for that."""
    try:
        texts = [c.text for c in _chunks(sample)]
        _sample_vectors[tuple(texts)] = embedder().embed_documents(texts)
        reranker().score("warm up", ["warm up"])
    except Exception:  # e.g. no network for the download: the first real request will report it
        log.exception("Could not load the search models")


def _cfg(course_id: int):
    # Thinking counts towards max_tokens, so leave room for it on top of a short answer.
    return replace(rag_settings, chroma_dir=config.data_dir / "chroma", collection=f"course_{course_id}",
                   answer_model=config.fast_model, answer_max_tokens=4000)


def _store(course_id: int) -> VectorStore:
    cfg = _cfg(course_id)
    return VectorStore(cfg.chroma_dir, cfg.collection)


def safe_filename(name: str) -> str:
    """Drop directories and the characters that would break a [file, p. N] citation."""
    name = re.sub(r"[\[\],\x00-\x1f<>:\"|?*]+", " ", re.split(r"[\\/]", name)[-1])
    stem, dot, ext = re.sub(r"\s+", " ", name).strip(" .").rpartition(".")
    return f"{stem.strip()[:150]}{dot}{ext}"


def _text_pages(text: str) -> list[tuple[int, str]]:
    """Text files have no pages, so cut them into ~350-word ones at paragraph breaks."""
    pages, cur = [], []
    for para in re.split(r"\n\s*\n", text):
        words = para.split()
        if cur and len(cur) + len(words) > TEXT_PAGE_WORDS:
            pages.append(" ".join(cur))
            cur = []
        cur += words
    if cur:
        pages.append(" ".join(cur))
    return list(enumerate(pages, 1))


def read_pages(path: Path) -> list[tuple[int, str]]:
    if path.suffix.lower() == ".pdf":
        return extract_pages(path)
    return _text_pages(path.read_text(encoding="utf-8-sig", errors="replace"))


def _chunks(doc: Document) -> list[Chunk]:
    return [
        Chunk(_chunk_id(doc.filename, p.number, i, piece), piece, doc.filename, p.number, i)
        for p in doc.pages
        for i, piece in enumerate(split_words(p.text, rag_settings.chunk_words, rag_settings.chunk_overlap))
    ]


def count_chunks(doc: Document) -> int:
    return len(_chunks(doc))


_sample_vectors: dict[tuple[str, ...], list[list[float]]] = {}  # every guest gets the same sample course


def _index(store: VectorStore, doc: Document) -> int:
    chunks = _chunks(doc)
    store.delete_source(doc.filename)
    if chunks:
        texts = [c.text for c in chunks]
        store.add(chunks, _sample_vectors.get(tuple(texts)) or embedder().embed_documents(texts))
    return len(chunks)


def index_document(doc: Document) -> int:
    with _lock:
        store = _store(doc.course_id)
        if store.count() == 0:  # or ensure_index() would take this one document for a complete index
            for other in doc.course.documents:
                if other is not doc:
                    _index(store, other)
        return _index(store, doc)


def ensure_index(course: Course) -> None:
    """Rebuild a missing index from the page text in the database (e.g. after a host wiped its disk)."""
    with _lock:
        store = _store(course.id)
        if store.count() == 0:
            for doc in course.documents:
                _index(store, doc)


def remove_document(course_id: int, filename: str) -> None:
    with _lock:
        _store(course_id).delete_source(filename)


def drop_course(course_id: int) -> None:
    with _lock:
        store = _store(course_id)
        store.client.delete_collection(store.col.name)


def search(course: Course, query: str, k: int | None = None) -> list[dict]:
    ensure_index(course)
    return retrieve(query, k, cfg=_cfg(course.id), embedder=embedder(), reranker=reranker(), store=_store(course.id))


def page_image(path: Path, page: int, quote: str = "") -> bytes:
    """The page as PNG, with `quote` marked if it can be found."""
    import pymupdf
    with pymupdf.open(path) as doc:
        p = doc[page - 1]
        if quote:
            for quad in p.search_for(quote, quads=True):
                p.add_highlight_annot(quad)
        return p.get_pixmap(matrix=pymupdf.Matrix(1.8, 1.8)).tobytes("png")


def supporting_sentence(a: Answer, source: str, page: int) -> str:
    """The sentence on a cited page that shares most words with the claim citing it.

    A reading aid for the page view, not a check: citations are validated in ragdocs.
    """
    def words(s: str) -> set[str]:
        return {w for w in re.findall(r"\w+", s.lower()) if len(w) > 3}

    before = re.split(rf"\[{re.escape(source)},\s*p\.\s*{page}\]", a.text)[0]
    claim = words(re.split(r"\]|\n|(?<=[.!?])\s", before.strip())[-1]) or words(before)
    sentences = [s for h in a.sources if (h["source"], h["page"]) == (source, page)
                 for s in re.split(r"(?<=[.!?])\s+", h["text"])]
    best = max(sentences, key=lambda s: len(claim & words(s)), default="")
    return best if len(claim & words(best)) >= 2 else ""


def answer(course: Course, question: str, client, history: list[dict], hits: list[dict] | None = None) -> Answer:
    hits = search(course, question) if hits is None else hits
    return answer_question(question, cfg=_cfg(course.id), hits=hits, client=client, history=history)
