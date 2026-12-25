"""Pure logic: scheduling, source checks, generation, tagging, providers."""
import random
from datetime import date
from types import SimpleNamespace as NS

import httpx
import pytest
from pydantic import BaseModel

from studyapp import rag, sample_course, tagging
from studyapp.generate import CardItem, QuizItem, generate_cards, generate_quiz, pick_passages
from studyapp.providers import AnthropicProvider, LLMError, OpenAICompatibleProvider
from studyapp.srs import Schedule, review, sm2
from studyapp.verify import item_problems, locate_quote

P = [{"source": "a.pdf", "page": 1, "text": "The mitochondria is the powerhouse of the cell. It makes ATP."},
     {"source": "a.pdf", "page": 2, "text": "Ribosomes build proteins from amino acids inside the cell."}]


def test_sm2_intervals_and_ease():
    s = Schedule()
    seen = []
    for _ in range(4):
        s = sm2(s, 4)
        seen.append(s.interval_days)
    assert seen == [1, 6, 15, 38] and s.ease == 2.5
    assert sm2(Schedule(2.5, 6, 2), 5).ease == 2.6
    assert sm2(Schedule(2.5, 6, 2), 3).ease == 2.36
    assert sm2(s, 1) == Schedule(2.5, 1, 0)  # forgotten: restart, ease kept
    assert sm2(Schedule(1.3, 6, 2), 3).ease == 1.3
    with pytest.raises(ValueError):
        sm2(s, 6)


def test_early_review_does_not_move_the_schedule_unless_forgotten():
    s, today, due = Schedule(2.5, 6, 2), date(2026, 1, 10), date(2026, 1, 14)
    assert review(s, due, today, 5) == (s, due)
    assert review(s, due, today, 1) == (Schedule(2.5, 1, 0), date(2026, 1, 11))
    assert review(s, today, today, 4) == (Schedule(2.5, 15, 3), date(2026, 1, 25))


def test_quotes_are_located_not_trusted():
    assert locate_quote("The Mitochondria is  the powerhouse", "a.pdf", 1, P) == ("a.pdf", 1)
    assert locate_quote("Ribosomes build proteins from amino acids", "a.pdf", 1, P) == ("a.pdf", 2)  # page corrected
    assert locate_quote("Ribosomes make most of the ATP", "a.pdf", 2, P) is None
    assert locate_quote("the cell", "a.pdf", 1, P) is None  # too short to prove anything


def _q(**kw):
    base = dict(type="mcq", question="What makes ATP?", options=["Mitochondria", "Ribosomes", "Nucleus", "Wall"],
                answer="Mitochondria", explanation="", source="a.pdf", page=1,
                quote="The mitochondria is the powerhouse of the cell")
    return QuizItem(**{**base, **kw})


def test_item_problems():
    assert item_problems(_q().model_dump(), P, set()) == []
    assert item_problems(_q(answer="Golgi").model_dump(), P, set()) == ["answer is not one of the options"]
    twins = _q(options=["A", "a", "b", "c"], answer="b").model_dump()
    assert item_problems(twins, P, set()) == ["needs 4 different options"]
    assert item_problems(_q().model_dump(), P, {"what makes atp?"}) == ["duplicate question"]


class FakeLLM:
    def __init__(self, *rounds):
        self.rounds, self.prompts = list(rounds), []

    def parse(self, purpose, **kw):
        self.prompts.append(kw["user"])
        r = self.rounds.pop(0)
        if isinstance(r, Exception):
            raise r
        return NS(items=r)


def test_generation_drops_ungrounded_items_and_refills():
    bad = _q(question="Invented?", quote="this sentence is not in the notes")
    good2 = _q(question="What do ribosomes do?", quote="Ribosomes build proteins from amino acids", page=2)
    fake = FakeLLM([_q(), bad], [_q(), good2])
    out = generate_quiz(fake, P, n=2, difficulty="easy", rng=random.Random(1))
    assert [i["question"] for i in out.items] == ["What makes ATP?", "What do ribosomes do?"]
    assert [d["problems"][0] for d in out.dropped] == ["quote not found in the notes", "duplicate question"]
    assert "Write 1 questions" in fake.prompts[1] and "- What makes ATP?" in fake.prompts[1]
    assert all(i["answer"] in i["options"] for i in out.items)


def test_generation_keeps_round_one_when_round_two_fails_and_errors_when_nothing_survives():
    out = generate_quiz(FakeLLM([_q()], LLMError("busy")), P, n=3, difficulty="hard")
    assert len(out.items) == 1
    card = CardItem(front="f", back="b", source="a.pdf", page=1, quote="nothing like the real text")
    with pytest.raises(LLMError, match="source check"):
        generate_cards(FakeLLM([card], [card]), P, n=1)


def test_long_notes_are_sampled_across_the_whole_document():
    pages = [NS(number=i, text="word " * 500) for i in range(1, 41)]
    course = NS(documents=[NS(id=1, filename="long.pdf", pages=pages)])
    got = [p["page"] for p in pick_passages(course)]
    assert got[0] == 1 and got[-1] > 30 and len(got) <= 12


def test_sample_course_passes_its_own_source_check(notes_pdf):
    passages = [{"source": sample_course.FILENAME, "page": n, "text": t} for n, t in rag.read_pages(notes_pdf)]
    assert len(passages) == 8
    for item in [*sample_course.CARDS, *sample_course.QUIZ]:
        assert item_problems(item, passages, set()) == [], item
        assert locate_quote(item["quote"], item["source"], item["page"], passages)[1] == item["page"]


def test_filenames_cannot_break_citations_or_escape_the_folder():
    assert rag.safe_filename("../../etc/week [1], intro.pdf") == "week 1 intro.pdf"
    assert rag.safe_filename("C:\\notes\\a.PDF") == "a.PDF"


def test_text_notes_get_pages(tmp_path):
    f = tmp_path / "n.md"
    f.write_text("\n\n".join("word " * 200 for _ in range(4)), encoding="utf-8")
    assert [n for n, _ in rag.read_pages(f)] == [1, 2, 3, 4]


# ---------- tagging ----------

URDU = "پاکستان کرکٹ ٹیم نے آج سری لنکا کو ہرا کر سیریز اپنے نام کر لی"


def _classifier(monkeypatch, handler):
    monkeypatch.setattr(tagging, "config", NS(classifier_url="http://clf", fast_model="m"))
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Client(transport=httpx.MockTransport(handler)).post(
        url, json=kw["json"]))


def test_urdu_notes_use_the_classifier(monkeypatch):
    body = {"label": "science_tech", "confidence": 0.97, "in_scope": True}
    _classifier(monkeypatch, lambda r: httpx.Response(200, json=body) if r.url.path == "/predict" else None)
    t = tagging.tag_note(URDU, llm=None)
    assert (t.subject, t.source, t.score) == ("science tech", "classifier", 0.97)
    body["in_scope"] = False
    assert tagging.tag_note(URDU, llm=None) is None


def test_login_wakes_a_sleeping_classifier(monkeypatch, client):
    import threading
    woken = threading.Event()
    client.post("/auth/demo", json={})  # no classifier configured: nothing to wake
    monkeypatch.setattr(tagging, "config", NS(classifier_url="http://clf"))
    monkeypatch.setattr(httpx, "get", lambda url, **kw: woken.set() if url == "http://clf/health" else None)
    client.post("/auth/demo", json={})
    assert woken.wait(5)


def test_classifier_trouble_never_raises(monkeypatch):
    for resp in (httpx.Response(503), httpx.Response(200, text="oops"), httpx.Response(200, json=[1])):
        _classifier(monkeypatch, lambda r, resp=resp: resp)
        assert tagging.tag_note(URDU, llm=None) is None


# ---------- providers ----------

class Out(BaseModel):
    x: int


def _anthropic(text, stop="end_turn"):
    sent = {}

    def create(**kw):
        sent.update(kw)
        return NS(content=[NS(type="thinking"), NS(type="text", text=text)], stop_reason=stop,
                  usage=NS(input_tokens=5, output_tokens=7))
    return AnthropicProvider(NS(messages=NS(create=create))), sent


def _openai(text, finish="stop"):
    sent = {}

    def create(**kw):
        sent.update(kw)
        return NS(choices=[NS(message=NS(content=text), finish_reason=finish)],
                  usage=NS(prompt_tokens=5, completion_tokens=7))
    client = NS(chat=NS(completions=NS(create=create)))
    return OpenAICompatibleProvider("http://x", "k", "GEMINI_API_KEY", client), sent


ARGS = dict(model="m", effort="low", system="s", messages=[{"role": "user", "content": "hi"}], max_tokens=100)


@pytest.mark.parametrize("make", [_anthropic, _openai])
def test_providers_agree(make):
    p, _ = make('{"x": 3}')
    r = p.complete(**ARGS, schema=Out)
    assert r.parsed.x == 3 and (r.input_tokens, r.output_tokens) == (5, 7)
    assert make(" hello ")[0].complete(**ARGS).text == "hello"
    assert make('{"x": "no"}')[0].complete(**ARGS, schema=Out).problem.status == 502


def test_provider_request_shapes_and_cut_offs():
    p, sent = _anthropic('{"x": 1}')
    p.complete(**ARGS, schema=Out)
    assert sent["output_config"]["effort"] == "low"
    assert sent["output_config"]["format"]["schema"]["additionalProperties"] is False
    p, sent = _openai('{"x": 1}')
    p.complete(**ARGS, schema=Out)
    assert sent["response_format"]["json_schema"]["strict"] and sent["messages"][0]["role"] == "system"
    assert "cut off" in str(_anthropic("x", "max_tokens")[0].complete(**ARGS).problem)
    assert "cut off" in str(_openai("x", "length")[0].complete(**ARGS).problem)
    assert _anthropic("x", "refusal")[0].complete(**ARGS).problem.status == 422


def test_sdk_errors_become_readable():
    import anthropic
    req = httpx.Request("POST", "http://x")

    def boom(**_):
        raise anthropic.APIConnectionError(request=req)
    with pytest.raises(LLMError, match="Could not reach"):
        AnthropicProvider(NS(messages=NS(create=boom))).complete(**ARGS)


def test_our_defaults_reach_ragdocs_whatever_is_imported_first():
    import os
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if not k.startswith("RAG_")}
    code = "from studyapp import rag; print(rag.rag_settings.rerank_model)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True)
    assert "MiniLM" in out.stdout


def test_provider_follows_the_key(monkeypatch):
    from studyapp.providers import default_provider
    for name in ("LLM_PROVIDER", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert default_provider() == "anthropic"
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert default_provider() == "gemini"
    monkeypatch.setenv("LLM_PROVIDER", "Anthropic")
    assert default_provider() == "anthropic"
