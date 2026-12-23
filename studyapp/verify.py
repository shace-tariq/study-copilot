"""Deterministic checks on generated cards and questions. No model involved.

The generator must return a verbatim quote for every item. An item survives only if that quote is
really in the notes, so a made-up fact with a made-up page can't reach the student.
"""
from __future__ import annotations

import re
import unicodedata

MIN_QUOTE_WORDS = 4
_PUNCT = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
                        "\u2212": "-", "\u00ad": ""})

Passage = dict  # {"source": str, "page": int, "text": str}


def norm(s: str) -> str:
    """Fold case, spacing, quote marks and dashes, which models change without meaning to."""
    s = unicodedata.normalize("NFKC", s).translate(_PUNCT).casefold()
    return re.sub(r"\s+", " ", s).strip(" .\"'")


def locate_quote(quote: str, source: str, page: int, passages: list[Passage]) -> tuple[str, int] | None:
    """Where the quote really is: the claimed page if possible, else any page shown to the model."""
    q = norm(quote)
    if len(q.split()) < MIN_QUOTE_WORDS:
        return None
    found = [(p["source"], p["page"]) for p in passages if q in norm(p["text"])]
    if (source, page) in found:
        return source, page
    return found[0] if found else None


def item_problems(item: dict, passages: list[Passage], seen: set[str]) -> list[str]:
    """Problems with one card ({front, back, ...}) or question ({type, question, options, answer, ...})."""
    problems = []
    prompt = item.get("question") or item.get("front") or ""
    answer = item.get("answer") or item.get("back") or ""
    if not prompt.strip() or not answer.strip():
        problems.append("empty question or answer")
    if norm(prompt) in seen:
        problems.append("duplicate question")
    if locate_quote(item["quote"], item["source"], item["page"], passages) is None:
        problems.append("quote not found in the notes")
    if item.get("type") == "mcq":
        opts = [norm(o) for o in item["options"]]
        if len(opts) != 4 or len(set(opts)) != 4 or not all(opts):
            problems.append("needs 4 different options")
        if opts.count(norm(answer)) != 1:
            problems.append("answer is not one of the options")
    return problems
